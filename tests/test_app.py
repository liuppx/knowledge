from __future__ import annotations

from datetime import timedelta
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient

import pytest
from tests.helpers import APP_ROOT, sample_path, create_warehouse_grant, files_url

from knowledge.db.session import engine, session_scope
from knowledge.core.settings import get_settings
from knowledge.main import app
from knowledge.models import ImportTask
from knowledge.utils.time import utc_now
from knowledge.workers.runner import Worker


UPLOADS_ROOT = sample_path("uploads")


pytestmark = pytest.mark.usefixtures("directory_store")


def _app_path(relative_path: str) -> str:
    return sample_path(relative_path)


def _process_pending_tasks_once() -> int:
    return Worker().process_once()


def _login(client: TestClient, account) -> str:
    challenge = client.post("/api/v2/public/auth:challenge", json={"wallet_address": account.address}).json()
    message = encode_defunct(text=challenge["message"])
    signed = Account.sign_message(message, account.key)
    verify = client.post(
        "/api/v2/public/auth:verify",
        json={"wallet_address": account.address, "signature": signed.signature.hex()},
    )
    data = verify.json()
    return data["access_token"]


def test_backend_no_longer_serves_the_web_console():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/", headers={"Accept": "text/html"}).status_code == 404
        assert client.get("/assets/index.js").status_code == 404


def test_end_to_end_auth_upload_import_search(monkeypatch):
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}
        monkeypatch.setattr(get_settings(), "admin_wallet_addresses", [account.address.lower()])

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Personal KB", "description": "demo"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": UPLOADS_ROOT},
            files={"file": ("hello.txt", b"hello warehouse and knowledge search", "text/plain")},
        )
        assert upload.status_code == 201
        upload_data = upload.json()
        assert upload_data["warehouse_path"].startswith(f"{APP_ROOT}/")

        preview = client.get(files_url(grant).removesuffix("/files") + "/preview",
                             params={"path": upload_data["warehouse_path"]}, headers=headers)
        assert preview.status_code == 200
        assert "warehouse and knowledge search" in preview.json()["preview"]

        bind = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": upload_data["warehouse_path"], "scope_type": "file"},
        )
        assert bind.status_code == 200

        stats = client.get(f"/api/v2/public/knowledge/{kb_id}/stats", headers=headers)
        assert stats.status_code == 200
        assert stats.json()["bindings_count"] >= 1

        task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [upload_data["warehouse_path"]]},
        )
        assert task.status_code == 200

        processed = _process_pending_tasks_once()
        assert processed >= 1

        task_items = client.get(f"/api/v2/public/tasks/{task.json()['id']}/items", headers=headers)
        assert task_items.status_code == 200
        assert any(item["status"] == "indexed" for item in task_items.json())

        retry = client.post(f"/api/v2/public/tasks/{task.json()['id']}:retry", headers=headers)
        assert retry.status_code == 200
        assert retry.json()["task_type"] == "import"

        second_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [upload_data["warehouse_path"]]},
        )
        assert second_task.status_code == 200
        processed_second = _process_pending_tasks_once()
        second_items = client.get(f"/api/v2/public/tasks/{second_task.json()['id']}/items", headers=headers)
        assert second_items.status_code == 200
        assert any(item["status"] == "skipped" for item in second_items.json())

        ops_overview = client.get("/api/v2/admin/ops/overview", headers=headers)
        assert ops_overview.status_code == 200
        assert ops_overview.json()["knowledge_bases"] >= 1

        ops_workers = client.get("/api/v2/admin/ops/workers", headers=headers)
        assert ops_workers.status_code == 200
        assert len(ops_workers.json()) >= 1


def test_binding_auto_scope_resolves_directory_paths():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Auto Binding KB", "description": "auto"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("uploads/auto-binding")},
            files={"file": ("source.txt", b"auto scope binding", "text/plain")},
        )
        assert upload.status_code == 201

        bind = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": _app_path("uploads/auto-binding"), "scope_type": "auto"},
        )
        assert bind.status_code == 200
        assert bind.json()["scope_type"] == "directory"


def test_warehouse_uses_directory_authorization_without_wallet_key_bootstrap():
    paths = app.openapi()["paths"]
    assert "/api/v2/public/knowledge/{kbid}/warehouse/authorizations" in paths
    assert not any("/warehouse/bootstrap" in path for path in paths)


def test_memory_crud():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        created = client.post(
            "/api/v2/public/memories/durable",
            headers=headers,
            json={"content": "user prefers concise answers", "category": "preference", "source": "bot", "score": 90},
        )
        assert created.status_code == 200
        memory_id = created.json()["id"]

        listed = client.get("/api/v2/public/memories/durable", headers=headers)
        assert listed.status_code == 200
        assert any(item["id"] == memory_id for item in listed.json())

        versioned_listed = client.get("/api/v2/public/memories/durable", headers=headers, params={"limit": 10, "offset": 0})
        assert versioned_listed.status_code == 200
        assert any(item["id"] == memory_id for item in versioned_listed.json())

        deleted = client.delete(f"/api/v2/public/memories/durable/{memory_id}", headers=headers)
        assert deleted.status_code == 200

        short_created = client.post(
            "/api/v2/public/memories/working",
            headers=headers,
            json={"session_id": "memory-crud", "memory_type": "summary", "content": "short lived summary"},
        )
        assert short_created.status_code == 200
        short_id = short_created.json()["id"]

        short_deleted = client.delete(f"/api/v2/public/memories/working/{short_id}", headers=headers)
        assert short_deleted.status_code == 200

        events = client.get("/api/v2/public/memories/ingestions", headers=headers)
        assert events.status_code == 200
        assert any(
            item["status"] == "deleted" and item["notes_json"].get("operation") == "delete_long_term"
            for item in events.json()
        )
        assert any(
            item["status"] == "deleted" and item["notes_json"].get("operation") == "delete_short_term"
            for item in events.json()
        )


def test_memory_ingestion_and_failure_ops(monkeypatch):
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}
        monkeypatch.setattr(get_settings(), "admin_wallet_addresses", [account.address.lower()])

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Ops KB", "description": "ops"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        ingestion = client.post(
            "/api/v2/public/memories:ingest",
            headers=headers,
            json={
                "session_id": "chat-s1",
                "kb_id": kb_id,
                "query": "用户希望以后回答更简洁",
                "answer": "好的，后续我会保持简洁回答。",
                "source": "bot",
                "trace_id": "trace-test",
                "source_refs": [_app_path("uploads/profile.txt")],
            },
        )
        assert ingestion.status_code == 200
        payload = ingestion.json()
        assert payload["event"]["short_term_created"] >= 1
        assert payload["event"]["long_term_created"] >= 1

        listed_events = client.get("/api/v2/public/memories/ingestions", headers=headers)
        assert listed_events.status_code == 200
        assert any(item["trace_id"] == "trace-test" for item in listed_events.json())

        short_memories = client.get("/api/v2/public/memories/working?session_id=chat-s1", headers=headers)
        assert short_memories.status_code == 200
        assert any(item["memory_type"] == "recent_turn" for item in short_memories.json())

        long_memories = client.get("/api/v2/public/memories/durable", headers=headers)
        assert long_memories.status_code == 200
        assert any(item["category"] == "preference" for item in long_memories.json())

        duplicate = client.post(
            "/api/v2/public/memories:ingest",
            headers=headers,
            json={
                "session_id": "chat-s1",
                "kb_id": kb_id,
                "query": "用户希望以后回答更简洁",
                "answer": "好的，后续我会保持简洁回答。",
                "source": "bot",
                "trace_id": "trace-test-2",
                "source_refs": [_app_path("uploads/profile.txt")],
            },
        )
        assert duplicate.status_code == 200
        duplicate_payload = duplicate.json()
        assert duplicate_payload["event"]["short_term_created"] == 0
        assert duplicate_payload["event"]["long_term_created"] == 0

        failed_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("missing/not-allowed.txt")]},
        )
        assert failed_task.status_code == 200
        with session_scope() as db:
            task = db.get(ImportTask, failed_task.json()["id"])
            assert task is not None
            task.source_paths = ["/../not-allowed.txt"]

        processed = _process_pending_tasks_once()

        failures = client.get("/api/v2/admin/ops/tasks/failures", headers=headers)
        assert failures.status_code == 200
        assert any(item["id"] == failed_task.json()["id"] for item in failures.json())


def test_engine_uses_postgresql():
    with engine.connect() as conn:
        assert conn.dialect.name == "postgresql"


def test_worker_processes_pending_tasks_without_global_run_lease():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Queue KB", "description": "queue"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        created = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("missing/queued-not-allowed.txt")]},
        )
        assert created.status_code == 200
        task_id = created.json()["id"]
        assert created.json()["queue_state"] == "queued"
        assert created.json()["queue_position"] == 1

        resumed = _process_pending_tasks_once()
        assert resumed >= 1
        finished_task = client.get(f"/api/v2/public/tasks/{task_id}", headers=headers)
        assert finished_task.status_code == 200
        assert finished_task.json()["status"] in {"failed", "partial_success", "succeeded"}
        assert finished_task.json()["claimed_by"] is None


def test_worker_reclaims_stale_running_task_and_reprocesses_it():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Lease KB", "description": "lease"}).json()
        grant = create_warehouse_grant(kb_id=kb["id"])
        created = client.post(
            f"/api/v2/public/knowledge/{kb['id']}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("missing/stale-lease-not-allowed.txt")]},
        )
        assert created.status_code == 200

        worker = Worker()
        with session_scope() as db:
            task = db.get(ImportTask, created.json()["id"])
            assert task is not None
            task.status = "running"
            task.claimed_by = "stale-worker"
            task.claimed_at = utc_now() - timedelta(seconds=worker.settings.worker_run_lease_ttl_seconds + 5)
            task.started_at = utc_now() - timedelta(seconds=worker.settings.worker_run_lease_ttl_seconds + 5)
            task.heartbeat_at = utc_now() - timedelta(seconds=worker.settings.worker_run_lease_ttl_seconds + 5)
            task.last_stage = f"processing:{_app_path('missing/stale-lease-not-allowed.txt')}"

        processed = _process_pending_tasks_once()
        assert processed >= 1
        task_after = client.get(f"/api/v2/public/tasks/{created.json()['id']}", headers=headers)
        assert task_after.status_code == 200
        assert task_after.json()["status"] in {"failed", "partial_success", "succeeded"}
        assert task_after.json()["claimed_by"] is None


def test_worker_uses_configured_concurrency_and_background_heartbeat():
    worker = Worker()
    assert worker._task_concurrency() == worker.settings.worker_task_concurrency
    assert worker._use_background_heartbeat() is True


def test_cancel_pending_task_marks_canceled_without_processing():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Cancel KB", "description": "cancel"}).json()
        grant = create_warehouse_grant(kb_id=kb["id"])
        created = client.post(
            f"/api/v2/public/knowledge/{kb['id']}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("missing/cancel-not-allowed.txt")]},
        )
        assert created.status_code == 200
        task_id = created.json()["id"]

        canceled = client.post(f"/api/v2/public/tasks/{task_id}:cancel", headers=headers)
        assert canceled.status_code == 200
        payload = canceled.json()
        assert payload["status"] == "canceled"
        assert payload["cancelable"] is False
        assert payload["stats_json"]["rollback"]["applied"] is False

        processed = _process_pending_tasks_once()
        assert processed == 0


def test_cancel_running_task_marks_cancel_requested_in_db():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Cancel Running KB", "description": "cancel-running"}).json()
        grant = create_warehouse_grant(kb_id=kb["id"])
        created = client.post(
            f"/api/v2/public/knowledge/{kb['id']}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("missing/cancel-running-not-allowed.txt")]},
        )
        assert created.status_code == 200
        task_id = created.json()["id"]

        with session_scope() as db:
            task = db.get(ImportTask, task_id)
            assert task is not None
            task.status = "running"

        canceled = client.post(f"/api/v2/public/tasks/{task_id}:cancel", headers=headers)
        assert canceled.status_code == 200
        payload = canceled.json()
        assert payload["status"] == "cancel_requested"
        assert payload["queue_state"] == "cancelling"
        assert payload["cancelable"] is True


def test_delete_kb_cleans_related_resources():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Delete KB", "description": "cleanup"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": UPLOADS_ROOT},
            files={"file": ("delete-kb.txt", b"delete kb cleanup content", "text/plain")},
        )
        assert upload.status_code == 201
        source_path = upload.json()["warehouse_path"]

        bind = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": source_path, "scope_type": "file"},
        )
        assert bind.status_code == 200

        import_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [source_path]},
        )
        assert import_task.status_code == 200
        processed = _process_pending_tasks_once()
        assert processed >= 1

        pending_reindex = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:reindex",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [source_path]},
        )
        assert pending_reindex.status_code == 200

        memory = client.post(
            "/api/v2/public/memories/durable",
            headers=headers,
            json={"kb_id": kb_id, "content": "kb scoped memory", "category": "note", "source": "console", "score": 100},
        )
        assert memory.status_code == 200

        ingestion = client.post(
            "/api/v2/public/memories:ingest",
            headers=headers,
            json={
                "session_id": "delete-kb-session",
                "kb_id": kb_id,
                "query": "cleanup?",
                "answer": "cleanup done",
                "source": "bot",
            },
        )
        assert ingestion.status_code == 200

        deleted = client.delete(f"/api/v2/public/knowledge/{kb_id}", headers=headers)
        assert deleted.status_code == 200

        kbs = client.get("/api/v2/public/knowledge", headers=headers)
        assert kbs.status_code == 200
        assert all(item["id"] != kb_id for item in kbs.json())

        tasks = client.get("/api/v2/public/tasks", headers=headers)
        assert tasks.status_code == 200
        assert all(item["kb_id"] != kb_id for item in tasks.json())

        memories = client.get("/api/v2/public/memories/durable", headers=headers)
        assert memories.status_code == 200
        assert all(item["kb_id"] != kb_id for item in memories.json())

        events = client.get("/api/v2/public/memories/ingestions", headers=headers)
        assert events.status_code == 200
        assert all(item["kb_id"] != kb_id for item in events.json())

        get_deleted_kb = client.get(f"/api/v2/public/knowledge/{kb_id}", headers=headers)
        assert get_deleted_kb.status_code == 404


def test_kb_config_update_reindexes_existing_documents_and_uses_latest_limits():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post(
            "/api/v2/public/knowledge",
            headers=headers,
            json={
                "name": "Config KB",
                "description": "config",
                "retrieval_config": {
                    "chunk_size": 180,
                    "chunk_overlap": 0,
                    "retrieval_top_k": 4,
                    "memory_top_k": 3,
                    "embedding_model": "text-embedding-3-small",
                },
            },
        )
        assert kb.status_code == 200
        kb_id = kb.json()["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        content = ("knowledge search chunk metadata verification " * 40).encode()
        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": UPLOADS_ROOT},
            files={"file": ("config.txt", content, "text/plain")},
        )
        assert upload.status_code == 201
        source_path = upload.json()["warehouse_path"]

        bind = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": source_path, "scope_type": "file"},
        )
        assert bind.status_code == 200

        task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [source_path]},
        )
        assert task.status_code == 200

        processed = _process_pending_tasks_once()
        assert processed >= 1

        documents = client.get(f"/api/v2/public/knowledge/{kb_id}/documents", headers=headers)
        assert documents.status_code == 200
        doc_id = documents.json()[0]["id"]

        before_detail = client.get(f"/api/v2/public/knowledge/{kb_id}/documents/{doc_id}", headers=headers)
        assert before_detail.status_code == 200
        before_payload = before_detail.json()
        assert before_payload["chunk_count"] >= 2

        for index in range(3):
            created_short = client.post(
                "/api/v2/public/memories/working",
                headers=headers,
                json={"session_id": "kb-config-session", "memory_type": "summary", "content": f"short memory {index}"},
            )
            assert created_short.status_code == 200
            created_long = client.post(
                "/api/v2/public/memories/durable",
                headers=headers,
                json={"content": f"long memory {index}", "category": "note", "source": "console", "score": 100},
            )
            assert created_long.status_code == 200

        updated = client.patch(
            f"/api/v2/public/knowledge/{kb_id}",
            headers=headers,
            json={
                "retrieval_config": {
                    "chunk_size": 60,
                    "chunk_overlap": 0,
                    "retrieval_top_k": 1,
                    "memory_top_k": 1,
                }
            },
        )
        assert updated.status_code == 200
        assert updated.json()["retrieval_config"]["embedding_model"] == "text-embedding-3-small"

        tasks = client.get("/api/v2/public/tasks", headers=headers)
        assert tasks.status_code == 200
        assert any(
            item["kb_id"] == kb_id and item["task_type"] == "reindex" and item["status"] == "pending"
            for item in tasks.json()
        )

        processed_reindex = _process_pending_tasks_once()
        assert processed_reindex >= 1

        after_detail = client.get(f"/api/v2/public/knowledge/{kb_id}/documents/{doc_id}", headers=headers)
        assert after_detail.status_code == 200
        after_payload = after_detail.json()
        assert after_payload["chunk_count"] > before_payload["chunk_count"]
        assert after_payload["chunks"][0]["metadata"]["chunk_strategy"]
        assert after_payload["chunks"][0]["embedding_model"] == "text-embedding-3-small"


def test_kb_config_update_rebuilds_existing_source_evidence_with_latest_chunking():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post(
            "/api/v2/public/knowledge",
            headers=headers,
            json={
                "name": "Evidence Config KB",
                "description": "evidence-config",
                "retrieval_config": {
                    "chunk_size": 200,
                    "chunk_overlap": 0,
                    "retrieval_top_k": 4,
                    "memory_top_k": 3,
                    "embedding_model": "text-embedding-3-small",
                },
            },
        )
        assert kb.status_code == 200
        kb_id = kb.json()["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        content = ("evidence rebuild after config update " * 60).encode()
        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("evidence-config")},
            files={"file": ("evidence.txt", content, "text/plain")},
        )
        assert upload.status_code == 201

        source = client.post(
            f"/api/v2/public/knowledge/{kb_id}/sources",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_type": "warehouse", "source_path": _app_path("evidence-config"), "scope_type": "directory"},
        )
        assert source.status_code == 200
        source_id = source.json()["id"]

        scan = client.post(f"/api/v2/public/knowledge/{kb_id}/sources/{source_id}:scan", headers=headers)
        assert scan.status_code == 200
        build = client.post(f"/api/v2/public/knowledge/{kb_id}/sources/{source_id}:buildevidence", headers=headers)
        assert build.status_code == 200

        before_evidence = client.get(f"/api/v2/public/knowledge/{kb_id}/evidence", headers=headers, params={"source_id": source_id})
        assert before_evidence.status_code == 200
        before_payload = before_evidence.json()
        assert before_payload

        updated = client.patch(
            f"/api/v2/public/knowledge/{kb_id}",
            headers=headers,
            json={"retrieval_config": {"chunk_size": 60, "chunk_overlap": 0}},
        )
        assert updated.status_code == 200

        after_evidence = client.get(f"/api/v2/public/knowledge/{kb_id}/evidence", headers=headers, params={"source_id": source_id})
        assert after_evidence.status_code == 200
        after_payload = after_evidence.json()
        assert len(after_payload) > len(before_payload)
        assert all(item["vector_status"] == "indexed" for item in after_payload)


def test_ops_endpoints_require_admin_wallet(monkeypatch):
    with TestClient(app) as client:
        overview = client.get("/api/v2/admin/ops/overview")
        assert overview.status_code == 401
        versioned_overview = client.get("/api/v2/admin/ops/overview")
        assert versioned_overview.status_code == 401
        assert versioned_overview.json()["code"] == "UNAUTHORIZED"

        account = Account.create()
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}
        denied = client.get("/api/v2/admin/ops/overview", headers=headers)
        assert denied.status_code == 403
        assert denied.json()["code"] == "FORBIDDEN"

        monkeypatch.setattr(get_settings(), "admin_wallet_addresses", [account.address.lower()])

        authed_overview = client.get("/api/v2/admin/ops/overview", headers=headers)
        assert authed_overview.status_code == 200
        assert "knowledge_bases" in authed_overview.json()
        versioned_authed_overview = client.get("/api/v2/admin/ops/overview", headers=headers)
        assert versioned_authed_overview.status_code == 200


def test_delete_document_route_cleans_vector_store(monkeypatch):
    from knowledge.api import routes_documents

    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Cleanup KB", "description": "cleanup"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("cleanup")},
            files={"file": ("cleanup.txt", b"cleanup vector store document", "text/plain")},
        )
        assert upload.status_code == 201
        source_path = upload.json()["warehouse_path"]

        bind = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": source_path, "scope_type": "file"},
        )
        assert bind.status_code == 200

        task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [source_path]},
        )
        assert task.status_code == 200
        process = _process_pending_tasks_once()

        documents = client.get(f"/api/v2/public/knowledge/{kb_id}/documents", headers=headers)
        assert documents.status_code == 200
        document_id = documents.json()[0]["id"]

        deleted_vector_ids: list[list[str]] = []
        original_delete_vectors = routes_documents.document_index_service.vector_store.delete_vectors

        def spy_delete_vectors(vector_ids: list[str]) -> None:
            deleted_vector_ids.append(list(vector_ids))
            original_delete_vectors(vector_ids)

        monkeypatch.setattr(routes_documents.document_index_service.vector_store, "delete_vectors", spy_delete_vectors)

        delete_response = client.delete(f"/api/v2/public/knowledge/{kb_id}/documents/{document_id}", headers=headers)
        assert delete_response.status_code == 200
        assert deleted_vector_ids
        assert deleted_vector_ids[0]

        documents_after_delete = client.get(f"/api/v2/public/knowledge/{kb_id}/documents", headers=headers)
        assert documents_after_delete.status_code == 200
        assert documents_after_delete.json() == []


def test_directory_scope_delete_task_removes_nested_documents_and_updates_binding():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Directory KB", "description": "directory scope"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        first_upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("dir-scope")},
            files={"file": ("a.txt", b"first nested document", "text/plain")},
        )
        assert first_upload.status_code == 201

        second_upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("dir-scope/nested")},
            files={"file": ("b.txt", b"second nested document", "text/plain")},
        )
        assert second_upload.status_code == 201

        binding = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": _app_path("dir-scope"), "scope_type": "directory"},
        )
        assert binding.status_code == 200
        assert binding.json()["last_imported_at"] is None

        import_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("dir-scope")]},
        )
        assert import_task.status_code == 200
        process_import = _process_pending_tasks_once()

        documents_after_import = client.get(f"/api/v2/public/knowledge/{kb_id}/documents", headers=headers)
        assert documents_after_import.status_code == 200
        assert len(documents_after_import.json()) == 2

        bindings_after_import = client.get(f"/api/v2/public/knowledge/{kb_id}/bindings", headers=headers)
        assert bindings_after_import.status_code == 200
        assert bindings_after_import.json()[0]["last_imported_at"] is not None

        delete_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:delete",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("dir-scope")]},
        )
        assert delete_task.status_code == 200
        process_delete = _process_pending_tasks_once()

        documents_after_delete = client.get(f"/api/v2/public/knowledge/{kb_id}/documents", headers=headers)
        assert documents_after_delete.status_code == 200
        assert documents_after_delete.json() == []


def test_binding_based_task_endpoints_create_tasks_from_enabled_bindings():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Binding Tasks KB", "description": "binding tasks"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        upload_a = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("binding-tasks")},
            files={"file": ("alpha.txt", b"alpha binding task content", "text/plain")},
        )
        assert upload_a.status_code == 201

        upload_b = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("binding-tasks")},
            files={"file": ("beta.txt", b"beta binding task content", "text/plain")},
        )
        assert upload_b.status_code == 201

        binding_a = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": upload_a.json()["warehouse_path"], "scope_type": "file"},
        )
        assert binding_a.status_code == 200

        binding_b = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": upload_b.json()["warehouse_path"], "scope_type": "file"},
        )
        assert binding_b.status_code == 200

        import_task = client.post(f"/api/v2/public/knowledge/{kb_id}/tasks:importfrombindings", headers=headers, json={})
        assert import_task.status_code == 200
        import_payload = import_task.json()
        assert import_payload["task_type"] == "import"
        assert import_payload["stats_json"]["created_from"] == "bindings"
        assert set(import_payload["stats_json"]["binding_ids"]) == {binding_a.json()["id"], binding_b.json()["id"]}
        assert len(import_payload["source_paths"]) == 2

        processed_import = _process_pending_tasks_once()

        documents_after_import = client.get(f"/api/v2/public/knowledge/{kb_id}/documents", headers=headers)
        assert documents_after_import.status_code == 200
        assert len(documents_after_import.json()) == 2

        reindex_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:reindexfrombindings",
            headers=headers,
            json={"binding_ids": [binding_a.json()["id"]]},
        )
        assert reindex_task.status_code == 200
        reindex_payload = reindex_task.json()
        assert reindex_payload["task_type"] == "reindex"
        assert reindex_payload["stats_json"]["binding_ids"] == [binding_a.json()["id"]]
        assert reindex_payload["source_paths"] == [upload_a.json()["warehouse_path"]]

        delete_task = client.post(f"/api/v2/public/knowledge/{kb_id}/tasks:deletefrombindings", headers=headers, json={})
        assert delete_task.status_code == 409

        processed_reindex = _process_pending_tasks_once()

        delete_task = client.post(f"/api/v2/public/knowledge/{kb_id}/tasks:deletefrombindings", headers=headers, json={})
        assert delete_task.status_code == 200
        assert delete_task.json()["task_type"] == "delete"

        processed_delete = _process_pending_tasks_once()

        documents_after_delete = client.get(f"/api/v2/public/knowledge/{kb_id}/documents", headers=headers)
        assert documents_after_delete.status_code == 200
        assert documents_after_delete.json() == []


def test_duplicate_active_task_reuses_existing_task():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Duplicate Task KB", "description": "duplicate"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        created = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("dup"), _app_path("dup/file.txt")]},
        )
        assert created.status_code == 200
        created_payload = created.json()
        assert created_payload["source_paths"] == [_app_path("dup")]

        duplicate = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:import",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_paths": [_app_path("dup")]},
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["id"] == created_payload["id"]


def test_binding_based_task_endpoints_validate_requested_binding_ids():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Binding Validation KB", "description": "binding validation"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        no_binding_task = client.post(f"/api/v2/public/knowledge/{kb_id}/tasks:importfrombindings", headers=headers, json={})
        assert no_binding_task.status_code == 400
        assert "no enabled bindings" in no_binding_task.json()["message"]

        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("binding-validation")},
            files={"file": ("gamma.txt", b"gamma binding validation", "text/plain")},
        )
        assert upload.status_code == 201

        binding = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": upload.json()["warehouse_path"], "scope_type": "file"},
        )
        assert binding.status_code == 200

        invalid_binding_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:importfrombindings",
            headers=headers,
            json={"binding_ids": [binding.json()["id"], binding.json()["id"] + 999]},
        )
        assert invalid_binding_task.status_code == 400
        assert "binding not found" in invalid_binding_task.json()["message"]


def test_binding_status_management_and_kb_workbench_summary():
    account = Account.create()
    with TestClient(app) as client:
        token = _login(client, account)
        headers = {"Authorization": f"Bearer {token}"}

        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Workbench KB", "description": "workbench"}).json()
        kb_id = kb["id"]
        grant = create_warehouse_grant(kb_id=kb_id)

        upload = client.post(
            files_url(grant),
            headers=headers,
            data={"target_dir": _app_path("workbench")},
            files={"file": ("workbench.txt", b"binding workbench content", "text/plain")},
        )
        assert upload.status_code == 201

        binding = client.post(
            f"/api/v2/public/knowledge/{kb_id}/bindings",
            headers=headers,
            json={"warehouse_authorization_id": grant["warehouse_authorization_id"], "source_path": upload.json()["warehouse_path"], "scope_type": "file"},
        )
        assert binding.status_code == 200
        binding_id = binding.json()["id"]

        initial_bindings = client.get(f"/api/v2/public/knowledge/{kb_id}/bindings", headers=headers)
        assert initial_bindings.status_code == 200
        assert initial_bindings.json()[0]["sync_status"] == "pending_sync"
        assert initial_bindings.json()[0]["document_count"] == 0

        queued_task = client.post(
            f"/api/v2/public/knowledge/{kb_id}/tasks:importfrombindings",
            headers=headers,
            json={"binding_ids": [binding_id]},
        )
        assert queued_task.status_code == 200

        syncing_bindings = client.get(f"/api/v2/public/knowledge/{kb_id}/bindings", headers=headers)
        assert syncing_bindings.status_code == 200
        assert syncing_bindings.json()[0]["sync_status"] == "syncing"
        assert syncing_bindings.json()[0]["active_task_count"] >= 1

        processed = _process_pending_tasks_once()

        indexed_bindings = client.get(f"/api/v2/public/knowledge/{kb_id}/bindings", headers=headers)
        assert indexed_bindings.status_code == 200
        indexed_binding = indexed_bindings.json()[0]
        assert indexed_binding["sync_status"] == "indexed"
        assert indexed_binding["document_count"] == 1
        assert indexed_binding["chunk_count"] >= 1
        assert indexed_binding["latest_task_status"] == "succeeded"

        disabled = client.patch(
            f"/api/v2/public/knowledge/{kb_id}/bindings/{binding_id}",
            headers=headers,
            json={"enabled": False},
        )
        assert disabled.status_code == 200
        assert disabled.json()["enabled"] is False
        assert disabled.json()["sync_status"] == "disabled"

        workbench = client.get(f"/api/v2/public/knowledge/{kb_id}/workbench", headers=headers)
        assert workbench.status_code == 200
        workbench_payload = workbench.json()
        assert workbench_payload["binding_status_counts"]["total"] == 1
        assert workbench_payload["binding_status_counts"]["disabled"] == 1
        assert workbench_payload["stats"]["documents_count"] == 1
        assert workbench_payload["recent_tasks"]

        no_enabled_binding_task = client.post(f"/api/v2/public/knowledge/{kb_id}/tasks:importfrombindings", headers=headers, json={})
        assert no_enabled_binding_task.status_code == 400
        assert "no enabled bindings" in no_enabled_binding_task.json()["message"]
