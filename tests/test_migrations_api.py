from __future__ import annotations

from uuid import uuid4

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from knowledge.main import app


def _login(client: TestClient, account) -> str:
    challenge = client.post("/auth/challenge", json={"wallet_address": account.address})
    challenge.raise_for_status()
    signed = Account.sign_message(encode_defunct(text=challenge.json()["message"]), account.key)
    response = client.post(
        "/auth/verify",
        json={"wallet_address": account.address, "signature": signed.signature.hex()},
    )
    response.raise_for_status()
    return response.json()["access_token"]


def _create_migration_key(client: TestClient, wallet_headers: dict[str, str]) -> str:
    response = client.post(
        "/service-principals",
        headers=wallet_headers,
        json={
            "service_id": "knowledge-session-migration",
            "display_name": "Knowledge Session Migration",
            "identity_type": "api_key",
        },
    )
    response.raise_for_status()
    return response.json()["api_key"]


def test_migration_api_key_can_manage_migration_owned_data():
    account = Account.create()
    with TestClient(app) as client:
        wallet_headers = {"Authorization": f"Bearer {_login(client, account)}"}
        api_key = _create_migration_key(client, wallet_headers)
        headers = {"X-Service-Api-Key": api_key}

        whoami = client.get("/api/v1/internal/migrations/whoami", headers=headers)
        whoami.raise_for_status()
        assert whoami.json()["service_id"] == "knowledge-session-migration"
        assert whoami.json()["owner_wallet_address"] == account.address.lower()

        kb = client.post(
            "/api/v1/internal/migrations/kbs",
            headers=headers,
            json={"name": f"Session archive {uuid4().hex[:8]}", "description": "test"},
        )
        kb.raise_for_status()
        kb_id = kb.json()["id"]

        durable = client.post(
            "/api/v1/internal/migrations/memories/durable",
            headers=headers,
            json={
                "kb_id": kb_id,
                "category": "fact",
                "content": "Migration API keys are long-lived service credentials.",
                "source": "test",
                "memory_type": "semantic",
            },
        )
        durable.raise_for_status()
        assert durable.json()["kb_id"] == kb_id

        working = client.post(
            "/api/v1/internal/migrations/memories/working",
            headers=headers,
            json={
                "session_id": "test-session",
                "memory_namespace": "codex",
                "memory_type": "summary",
                "content": "Session migration test is running.",
            },
        )
        working.raise_for_status()
        assert working.json()["session_id"] == "test-session"
        assert working.json()["memory_namespace"] == "codex"

        blocked_path = client.post(
            f"/api/v1/internal/migrations/kbs/{kb_id}/bindings",
            headers=headers,
            json={"source_path": "/apps/knowledge.yeying.pub/uploads", "scope_type": "directory"},
        )
        assert blocked_path.status_code == 400


def test_general_service_api_key_cannot_use_migration_api():
    account = Account.create()
    with TestClient(app) as client:
        wallet_headers = {"Authorization": f"Bearer {_login(client, account)}"}
        response = client.post(
            "/service-principals",
            headers=wallet_headers,
            json={
                "service_id": f"general-{uuid4().hex[:8]}",
                "display_name": "General Service",
                "identity_type": "api_key",
            },
        )
        response.raise_for_status()
        migration = client.get(
            "/api/v1/internal/migrations/whoami",
            headers={"X-Service-Api-Key": response.json()["api_key"]},
        )
        assert migration.status_code == 403
