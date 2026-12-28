from __future__ import annotations

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from knowledge.api import routes_memory
from knowledge.core.settings import get_settings
from knowledge.main import app
from knowledge.services.embedding import MockEmbeddingProvider
from knowledge.services.project_memory import ProjectMemoryService


def _login(client: TestClient, account) -> dict[str, str]:
    challenge = client.post("/api/v2/public/auth:challenge", json={"wallet_address": account.address}).json()
    signed = Account.sign_message(encode_defunct(text=challenge["message"]), account.key)
    response = client.post(
        "/api/v2/public/auth:verify",
        json={"wallet_address": account.address, "signature": signed.signature.hex()},
    )
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_project_access(client: TestClient, owner_headers: dict[str, str]):
    kb_response = client.post("/api/v2/public/knowledge", headers=owner_headers, json={"name": "Coding Memory", "description": ""})
    kb_response.raise_for_status()
    kb_id = kb_response.json()["id"]
    principal_response = client.post(
        "/api/v2/public/service/principals",
        headers=owner_headers,
        json={"service_id": "coding-agent", "display_name": "Coding Memory Agent", "identity_type": "api_key"},
    )
    principal_response.raise_for_status()
    principal = principal_response.json()
    grant_response = client.post(
        f"/api/v2/public/knowledge/{kb_id}/grants",
        headers=owner_headers,
        json={"service_principal_id": principal["principal"]["id"]},
    )
    grant_response.raise_for_status()
    return kb_id, principal["api_key"], grant_response.json()["id"]


@pytest.mark.parametrize("hybrid_enabled", [True, False])
def test_project_memory_write_search_idempotency_and_forget(monkeypatch, hybrid_enabled):
    monkeypatch.setattr(get_settings(), "retrieval_hybrid_enabled", hybrid_enabled)
    if not hybrid_enabled:
        monkeypatch.setattr(ProjectMemoryService, "_embedding", lambda self: pytest.fail("unexpected embedding"))
    account = Account.create()
    with TestClient(app) as client:
        owner_headers = _login(client, account)
        kb_id, api_key, grant_id = _create_project_access(client, owner_headers)
        monkeypatch.setattr(
            routes_memory,
            "project_memory_service",
            ProjectMemoryService(embedding_provider=MockEmbeddingProvider(32)),
        )
        service_headers = {"X-Service-Api-Key": api_key}
        write = {
            "session_id": "codex-session-1",
            "event_id": "turn-1",
            "user_text": "How should worker import leases be handled?",
            "assistant_text": "Keep the lease heartbeat and owner token checks together. Do not process a task after its lease expires.",
            "source": "coding-agent",
            "memory_type": "procedural",
            "applicability": {"repository": "knowledge", "language": "python"},
        }
        first = client.post(f"/api/v2/internal/knowledge/{kb_id}/memories:writeback", headers=service_headers, json=write)
        assert first.status_code == 200, first.text
        first_payload = first.json()
        assert first_payload["status"] == "active"
        assert first_payload["deduplicated"] is False

        retry = client.post(f"/api/v2/internal/knowledge/{kb_id}/memories:writeback", headers=service_headers, json=write)
        assert retry.status_code == 200, retry.text
        assert retry.json()["id"] == first_payload["id"]
        assert retry.json()["deduplicated"] is True

        conflict = client.post(
            f"/api/v2/internal/knowledge/{kb_id}/memories:writeback",
            headers=service_headers,
            json={**write, "assistant_text": "Different content cannot reuse an event id."},
        )
        assert conflict.status_code == 400

        found = client.post(
            f"/api/v2/internal/knowledge/{kb_id}/memories:search",
            headers=service_headers,
            json={"query": "worker lease heartbeat", "top_k": 5, "applicability": {"repository": "knowledge"}},
        )
        assert found.status_code == 200, found.text
        assert found.json()["strategy"] == "lexical"
        assert found.json()["hits"][0]["id"] == first_payload["id"]
        assert found.json()["hits"][0]["memory_type"] == "procedural"
        assert "api_key=secret-value" not in found.json()["hits"][0]["content"]

        not_applicable = client.post(
            f"/api/v2/internal/knowledge/{kb_id}/memories:search",
            headers=service_headers,
            json={"query": "worker lease heartbeat", "applicability": {"repository": "other-repo"}},
        )
        assert not_applicable.status_code == 200
        assert not_applicable.json()["hits"] == []

        deleted = client.delete(
            f"/api/v2/internal/knowledge/{kb_id}/memories/{first_payload['id']}",
            headers=service_headers,
        )
        assert deleted.status_code == 200
        after_forget = client.post(
            f"/api/v2/internal/knowledge/{kb_id}/memories:search",
            headers=service_headers,
            json={"query": "worker lease heartbeat"},
        )
        assert after_forget.status_code == 200
        assert after_forget.json()["hits"] == []

        revoke = client.patch(
            f"/api/v2/public/knowledge/{kb_id}/grants/{grant_id}",
            headers=owner_headers,
            json={"grant_status": "revoked"},
        )
        assert revoke.status_code == 200
        denied = client.post(
            f"/api/v2/internal/knowledge/{kb_id}/memories:search",
            headers=service_headers,
            json={"query": "anything"},
        )
        assert denied.status_code == 404


def test_project_memory_is_owner_and_kb_scoped_and_redacts_credentials(monkeypatch):
    owner = Account.create()
    other = Account.create()
    with TestClient(app) as client:
        owner_headers = _login(client, owner)
        other_headers = _login(client, other)
        kb_id, api_key, _grant_id = _create_project_access(client, owner_headers)
        other_kb_response = client.post("/api/v2/public/knowledge", headers=other_headers, json={"name": "Other KB", "description": ""})
        other_kb_response.raise_for_status()
        other_kb_id = other_kb_response.json()["id"]
        monkeypatch.setattr(
            routes_memory,
            "project_memory_service",
            ProjectMemoryService(embedding_provider=MockEmbeddingProvider(32)),
        )

        write = client.post(
            f"/api/v2/internal/knowledge/{kb_id}/memories:writeback",
            headers={"X-Service-Api-Key": api_key},
            json={
                "session_id": "session",
                "event_id": "turn-secret",
                "user_text": "Remember this integration test.",
                "assistant_text": "Use the documented approach. api_key=secret-value Authorization: Bearer super-secret-token",
                "memory_type": "episodic",
            },
        )
        assert write.status_code == 200, write.text

        owner_memories = client.get(f"/api/v2/public/knowledge/{kb_id}/memories", headers=owner_headers)
        assert owner_memories.status_code == 200
        content = owner_memories.json()[0]["content"]
        assert "secret-value" not in content
        assert "super-secret-token" not in content

        other_kb = client.get(f"/api/v2/public/knowledge/{other_kb_id}/memories", headers=other_headers)
        assert other_kb.status_code == 200
        assert other_kb.json() == []
        owner_forget = client.delete(
            f"/api/v2/public/knowledge/{kb_id}/memories/{write.json()['id']}",
            headers=owner_headers,
        )
        assert owner_forget.status_code == 200


def test_memory_embedding_falls_back_to_lexical_when_provider_fails(monkeypatch):
    class BrokenEmbedding:
        def embed_texts(self, _texts):
            raise RuntimeError("provider unavailable")

        def embed_query(self, _text):
            raise RuntimeError("provider unavailable")

    account = Account.create()
    with TestClient(app) as client:
        headers = _login(client, account)
        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Fallback KB", "description": ""}).json()
        service = ProjectMemoryService(embedding_provider=BrokenEmbedding())
        with client:
            from knowledge.db.session import SessionLocal

            with SessionLocal() as db:
                memory, _dedup = service.write_turn(
                    db,
                    wallet_address=account.address.lower(),
                    kb_id=kb["id"],
                    session_id="session",
                    event_id="turn",
                    user_text="How does the worker heartbeat lease work?",
                    assistant_text="The worker refreshes its lease heartbeat before claiming more import tasks.",
                    source="test",
                    memory_type="procedural",
                    applicability={},
                )
                found, strategy = service.search(
                    db,
                    wallet_address=account.address.lower(),
                    kb_id=kb["id"],
                    query="worker heartbeat lease",
                    top_k=3,
                )
                assert memory.id == found[0][0].id
                assert strategy == "lexical"

