from __future__ import annotations

import hashlib

import httpx

from knowledge.core.model_gateway import endpoint_url, provider_endpoint
from knowledge.core.settings import get_settings


class RerankProvider:
    """Cross-encoder rerank over (query, documents). Returns one relevance score per
    document, aligned to the input order. Higher is more relevant."""

    provider_name = "unknown"

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        raise NotImplementedError

    def diagnostics(self) -> dict:
        return {"provider_name": self.provider_name}


class MockRerankProvider(RerankProvider):
    """Deterministic, offline reranker. Gated off in the retrieval path (like the mock
    embedding provider) so it never perturbs the default/test ordering; exists so the
    factory always returns a provider and diagnostics stay uniform."""

    provider_name = "mock"

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        scores: list[float] = []
        for document in documents:
            digest = hashlib.sha256(f"{query}\x00{document}".encode("utf-8")).digest()
            scores.append(int.from_bytes(digest[:4], "big") / 0xFFFFFFFF)
        return scores


class CohereRerankProvider(RerankProvider):
    """Cohere v1 rerank contract. Only use gateways that expose this endpoint.

    Request:  {"model", "query", "documents": [...], "top_n"}
    Response: {"results": [{"index", "relevance_score"}, ...]}  (order not guaranteed)
    """

    provider_name = "cohere"

    def __init__(
        self, base_url: str, api_key: str, model: str, timeout_seconds: float, max_retries: int = 0
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.url = endpoint_url(self.base_url, provider_endpoint(self.provider_name, "rerank"))
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, int(max_retries))

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "query": query,
            "documents": documents,
            "top_n": len(documents),
        }
        # Retry transport errors and 5xx only; a 4xx means bad config/request and
        # would fail the same way again. The caller degrades to RRF on final failure.
        attempt = 0
        while True:
            try:
                response = httpx.post(self.url, headers=headers, json=body, timeout=self.timeout_seconds)
                response.raise_for_status()
                break
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code < 500 or attempt >= self.max_retries:
                    raise
            except httpx.TransportError:
                if attempt >= self.max_retries:
                    raise
            attempt += 1
        payload = response.json()
        # Map results back to input order; unranked documents default to 0.0.
        scores = [0.0] * len(documents)
        for item in payload.get("results", []):
            index = int(item.get("index", -1))
            if 0 <= index < len(scores):
                scores[index] = float(item.get("relevance_score", 0.0))
        return scores

    def diagnostics(self) -> dict:
        return {
            "provider_name": self.provider_name,
            "endpoint": provider_endpoint(self.provider_name, "rerank"),
            "base_url": self.base_url,
            "model": self.model,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
        }


def build_rerank_provider() -> RerankProvider:
    settings = get_settings()
    if settings.model_provider_mode == "mock" and settings.app_env == "development":
        return MockRerankProvider()
    provider = settings.rerank_provider or settings.model_provider_mode
    provider_endpoint(provider, "rerank")
    return CohereRerankProvider(
        base_url=settings.model_gateway_base_url,
        api_key=settings.model_gateway_api_key,
        model=settings.rerank_model,
        timeout_seconds=settings.rerank_timeout_seconds,
        max_retries=settings.rerank_max_retries,
    )
