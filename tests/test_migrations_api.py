from __future__ import annotations

from uuid import uuid4

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

from knowledge.main import app
from knowledge.services.warehouse_scope import warehouse_app_path
from tests.helpers import configure_warehouse_credentials


def _login(client: TestClient, account) -> str:
    challenge = client.post("/api/v2/public/auth:challenge", json={"wallet_address": account.address})
    challenge.raise_for_status()
    signed = Account.sign_message(encode_defunct(text=challenge.json()["message"]), account.key)
    response = client.post(
        "/api/v2/public/auth:verify",
        json={"wallet_address": account.address, "signature": signed.signature.hex()},
    )
    response.raise_for_status()
    return response.json()["access_token"]


def _create_migration_key(client: TestClient, wallet_headers: dict[str, str]) -> str:
    response = client.post(
        "/api/v2/public/service/principals",
        headers=wallet_headers,
        json={
            "service_id": f"knowledge-session-migration-{uuid4().hex[:8]}",
            "display_name": "Knowledge Session Migration",
            "identity_type": "migration_key",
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

        whoami = client.get("/api/v2/internal/migrations/whoami", headers=headers)
        whoami.raise_for_status()
        assert whoami.json()["service_id"].startswith("knowledge-session-migration-")
        assert whoami.json()["owner_wallet_address"] == account.address.lower()

        kb = client.post(
            "/api/v2/internal/migrations/knowledge",
            headers=headers,
            json={"name": f"Session archive {uuid4().hex[:8]}", "description": "test"},
        )
        kb.raise_for_status()
        kb_id = kb.json()["id"]

        durable = client.post(
            "/api/v2/internal/migrations/memories/durable",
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
            "/api/v2/internal/migrations/memories/working",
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

        missing_task = client.get(
            "/api/v2/internal/migrations/api/v2/public/tasks/999999",
            headers=headers,
        )
        assert missing_task.status_code == 404

        blocked_path = client.post(
            f"/api/v2/internal/migrations/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"source_path": "/apps/knowledge.yeying.pub/uploads", "scope_type": "directory"},
        )
        assert blocked_path.status_code == 400
        traversal = client.post(
            f"/api/v2/internal/migrations/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"source_path": f"/apps/knowledge.yeying.pub/uploads/agent-sessions/{kb_id}/../other", "scope_type": "directory"},
        )
        assert traversal.status_code == 400
        empty_import = client.post(
            f"/api/v2/internal/migrations/knowledge/{kb_id}/tasks:importfrombindings",
            headers=headers,
            json={"binding_ids": []},
        )
        assert empty_import.status_code == 400


def test_general_service_api_key_cannot_use_migration_api():
    account = Account.create()
    with TestClient(app) as client:
        wallet_headers = {"Authorization": f"Bearer {_login(client, account)}"}
        response = client.post(
            "/api/v2/public/service/principals",
            headers=wallet_headers,
            json={
                "service_id": "knowledge-session-migration",
                "display_name": "General Service",
                "identity_type": "api_key",
            },
        )
        response.raise_for_status()
        migration = client.get(
            "/api/v2/internal/migrations/whoami",
            headers={"X-Service-Api-Key": response.json()["api_key"]},
        )
        assert migration.status_code == 404


def test_migration_key_cannot_authenticate_as_general_service_key():
    account = Account.create()
    with TestClient(app) as client:
        wallet_headers = {"Authorization": f"Bearer {_login(client, account)}"}
        migration_key = _create_migration_key(client, wallet_headers)
        response = client.post(
            "/api/v2/public/service/principals:verify",
            json={"api_key": migration_key},
        )
        assert response.status_code == 404


def test_migration_upload_binding_and_task_flow_is_scoped_to_one_kb():
    account = Account.create()
    with TestClient(app) as client:
        wallet_headers = {"Authorization": f"Bearer {_login(client, account)}"}
        configure_warehouse_credentials(client, wallet_headers)
        api_key = _create_migration_key(client, wallet_headers)
        migration_headers = {"X-Service-Api-Key": api_key}
        kb = client.post(
            "/api/v2/internal/migrations/knowledge",
            headers=migration_headers,
            json={"name": f"Archive {uuid4().hex[:8]}", "description": "migration test"},
        ).json()
        kb_id = kb["id"]
        target_dir = warehouse_app_path(f"uploads/agent-sessions/{kb_id}/codex")
        upload = client.post(
            f"/api/v2/internal/migrations/knowledge/{kb_id}/sessions:upload",
            headers=migration_headers,
            data={"target_dir": target_dir},
            files={"file": ("session-1.md", b"# Reviewed session\n", "text/markdown")},
        )
        assert upload.status_code == 200
        assert upload.json()["warehouse_path"] == f"{target_dir}/session-1.md"

        binding = client.post(
            f"/api/v2/internal/migrations/knowledge/{kb_id}/bindings",
            headers=migration_headers,
            json={"source_path": warehouse_app_path(f"uploads/agent-sessions/{kb_id}"), "scope_type": "directory"},
        )
        assert binding.status_code == 200
        task = client.post(
            f"/api/v2/internal/migrations/knowledge/{kb_id}/tasks:importfrombindings",
            headers=migration_headers,
            json={"binding_ids": [binding.json()["id"]]},
        )
        assert task.status_code == 200
        task_id = task.json()["id"]
        status_response = client.get(f"/api/v2/internal/migrations/tasks/{task_id}", headers=migration_headers)
        assert status_response.status_code == 200
        assert status_response.json()["kb_id"] == kb_id
        assert status_response.json()["source_paths"] == [warehouse_app_path(f"uploads/agent-sessions/{kb_id}")]
