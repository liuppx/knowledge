"""Model configuration shared by startup and the dependency-free upgrade check."""

from urllib.parse import urlsplit


def normalize_gateway_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.port == 0
            or parsed.username is not None or any(c in value for c in "?#\\")
            or any(c.isspace() for c in value)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("model_gateway_base_url must be an HTTP(S) API base without credentials, query or fragment") from None
    # Preserve explicit API prefixes, including tenant paths.
    return value if parsed.path else value + "/v1"


# The subset of Router contracts implemented by Knowledge. Availability for
# a particular model and account is published separately by GET /v1/models.
PROVIDER_ENDPOINTS = {
    "openai": {"chat": "/v1/chat/completions", "embedding": "/v1/embeddings"},
    "deepseek": {"chat": "/v1/chat/completions"},
    "cohere": {"rerank": "/v1/rerank"},
}


def provider_endpoint(provider: str, capability: str) -> str:
    field = "model_provider_mode" if capability == "chat" else f"{capability}_provider"
    if not isinstance(provider, str) or capability not in PROVIDER_ENDPOINTS.get(provider, {}):
        allowed = ", ".join(name for name, endpoints in PROVIDER_ENDPOINTS.items() if capability in endpoints)
        raise ValueError(f"{field} must select a provider supporting {capability} ({allowed})")
    return PROVIDER_ENDPOINTS[provider][capability]


def endpoint_url(base_url: str, endpoint: str) -> str:
    base = normalize_gateway_url(base_url)
    if not base:
        raise ValueError("model_gateway_base_url is required for model requests")
    # The base already includes /v1 or the deployment's explicit API prefix.
    return base + endpoint.removeprefix("/v1")


def enabled_models(values: dict) -> dict[str, str]:
    models = {"chat": values.get("analysis_planner_model", "gpt-4o-mini")}
    if values.get("retrieval_hybrid_enabled", True) or values.get("vector_store_mode", "db") != "db":
        models["embedding"] = values.get("embedding_model", "text-embedding-3-small")
    if values.get("retrieval_rerank_enabled", False):
        models["rerank"] = values.get("rerank_model", "rerank-english-v3.0")
    return models


def model_routes(values: dict) -> dict[str, dict[str, str]]:
    primary = values.get("model_provider_mode", "mock")
    if primary == "mock" and values.get("app_env", "development") == "development":
        return {}
    routes = {}
    for capability, model in enabled_models(values).items():
        provider = values.get(f"{capability}_provider") or primary
        endpoint = provider_endpoint(provider, capability)
        if not isinstance(model, str) or not model.strip():
            raise ValueError(f"Missing model for {capability}")
        routes[capability] = {"provider": provider, "model": model, "endpoint": endpoint}
    return routes


def validate_model_config(values: dict) -> None:
    base_url = values.get("model_gateway_base_url", "")
    if not isinstance(base_url, str):
        raise ValueError("model_gateway_base_url must be a string")
    base_url = normalize_gateway_url(base_url)
    for key in ("retrieval_hybrid_enabled", "retrieval_rerank_enabled"):
        if key in values and not isinstance(values[key], bool):
            raise ValueError(f"{key} must be a boolean")
    for capability in ("embedding", "rerank"):
        configured = values.get(f"{capability}_provider", "")
        if configured != "":
            provider_endpoint(configured, capability)
    if model_routes(values) and not base_url:
        raise ValueError("model_gateway_base_url is required for model requests")
