"""End-to-end checks for retiring the account-wide Warehouse storage APIs."""

from importlib import import_module
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from knowledge.db.session import engine, session_scope
from knowledge.main import app
from knowledge.models import ServiceGrant, WarehouseAuthorization
from knowledge.workers.runner import Worker
from tests.helpers import create_warehouse_grant, files_url, grant_service_storage
from tests.test_agent_runs import create_principal
from tests.test_analysis_runs_api import _login


@pytest.mark.parametrize("populated", [False, True])
def test_cutover_preserves_documents_bindings_and_existing_directory_grants(monkeypatch, populated):
    migration = import_module("migrations.versions.20261227_1900-retire_storage_credentials")
    schema = "cutover_" + uuid4().hex
    archive = schema + "_archive"
    monkeypatch.setattr(migration, "ARCHIVE", archive)
    with engine.connect() as db:
        # Roll back the isolated schemas at the end of the test.
        db.execute(text(f"CREATE SCHEMA {schema}"))
        db.execute(text(f"SET LOCAL search_path TO {schema}"))
        db.execute(text("CREATE TABLE source_bindings (id int, kb_id int, source_path text, credential_id int, warehouse_authorization_id text)"))
        db.execute(text("CREATE TABLE imported_documents (id int)"))
        db.execute(text("INSERT INTO imported_documents VALUES (1)"))
        db.execute(text("INSERT INTO source_bindings VALUES (1, 1, '/personal/demo', NULL, 'existing')"))
        for table in migration.TABLES:
            db.execute(text(f"CREATE TABLE {table} (id serial PRIMARY KEY, encrypted_secret text)"))
            if populated:
                db.execute(text(f"INSERT INTO {table} (encrypted_secret) VALUES ('test-only')"))
        if populated:
            db.execute(text("INSERT INTO source_bindings VALUES (2, 1, '/apps/demo', 1, NULL)"))
        with Operations.context(MigrationContext.configure(db)):
            migration.upgrade()
            migration.upgrade()
        assert db.scalar(text("SELECT count(*) FROM imported_documents")) == 1
        assert db.scalar(text("SELECT warehouse_authorization_id FROM source_bindings WHERE id = 1")) == "existing"
        assert "credential_id" not in {c["name"] for c in inspect(db).get_columns("source_bindings")}
        assert inspect(db).has_schema(archive) == populated
        for table in migration.TABLES:
            assert not inspect(db).has_table(table)
            if populated:
                assert db.scalar(text(f"SELECT count(*) FROM {archive}.{table}")) == 1
        if populated:
            assert db.scalar(text(f"SELECT credential_id FROM {archive}.binding_keys WHERE id = 2")) == 1
            assert db.scalar(text("SELECT count(*) FROM source_bindings WHERE id = 2 AND warehouse_authorization_id IS NULL")) == 1


@pytest.mark.usefixtures("directory_store")
def test_worker_imports_granted_tree_and_exact_file_without_siblings():
    with TestClient(app) as client:
        owner, headers = _login(client)
        first = create_warehouse_grant(owner, roots=["/personal/docs"])
        kb_id = first["kb_id"]
        second = create_warehouse_grant(kb_id=kb_id, roots=["/services/team"])
        base = f"/api/v2/public/knowledge/{kb_id}"
        for grant, directory, name in [
            (first, "/personal/docs/中文/nested", "nested.md"),
            (first, "/personal/docs", "top.md"),
            (second, "/services/team", "selected.md"),
            (second, "/services/team", "excluded.md"),
        ]:
            response = client.post(files_url(grant), headers=headers, data={"target_dir": directory},
                                   files={"file": (name, b"# Verified document", "text/markdown")})
            assert response.status_code == 201
        ids = []
        for grant, path in [(first, "/personal/docs"), (second, "/services/team/selected.md")]:
            binding = client.post(base + "/bindings", headers=headers, json={
                "source_path": path, "warehouse_authorization_id": grant["warehouse_authorization_id"],
            })
            assert binding.status_code == 200
            ids.append(binding.json()["id"])
        task = client.post(base + "/tasks:importfrombindings", headers=headers, json={"binding_ids": ids})
        assert task.status_code == 200
        Worker().process_once()
        result = client.get(f"/api/v2/public/tasks/{task.json()['id']}", headers=headers).json()
        assert result["status"] == "succeeded"
        assert {doc["source_file_name"] for doc in client.get(base + "/documents", headers=headers).json()} == {
            "top.md", "nested.md", "selected.md",
        }
        for endpoint, payload in [("/bindings", {"source_path": "/personal/docs"}),
                                  ("/tasks:import", {"source_paths": ["/personal/docs"]})]:
            denied = client.post(base + endpoint, headers=headers, json={**payload, "credential_id": 9})
            assert denied.status_code in (400, 422)


@pytest.mark.usefixtures("directory_store")
@pytest.mark.parametrize("change", ["revoke", "rebind"])
def test_queued_task_cannot_switch_to_another_grant(change):
    with TestClient(app) as client:
        owner, headers = _login(client)
        root = "/personal/docs"
        grant = create_warehouse_grant(owner, roots=[root])
        kb_id = grant["kb_id"]
        other = create_warehouse_grant(kb_id=kb_id, roots=[root])
        base = f"/api/v2/public/knowledge/{kb_id}"
        payload = {"source_path": root, "warehouse_authorization_id": grant["warehouse_authorization_id"]}
        binding = client.post(base + "/bindings", headers=headers, json=payload).json()
        task_url = base + "/tasks:importfrombindings"
        selection = {"binding_ids": [binding["id"]]}
        task = client.post(task_url, headers=headers, json=selection).json()
        if change == "rebind":
            payload["warehouse_authorization_id"] = other["warehouse_authorization_id"]
            assert client.post(base + "/bindings", headers=headers, json=payload).json()["id"] == binding["id"]
            assert client.post(task_url, headers=headers, json=selection).status_code == 409
        else:
            with session_scope() as db:
                db.get(WarehouseAuthorization, grant["warehouse_authorization_id"]).status = "revoked"
            assert client.post(task_url, headers=headers, json=selection).status_code == 403
        Worker().process_once()
        url = f"/api/v2/public/tasks/{task['id']}"
        assert client.get(url, headers=headers).json()["status"] == "failed"
        assert client.post(url + ":retry", headers=headers).status_code == 403


@pytest.mark.usefixtures("directory_store")
def test_internal_agent_requires_service_grant_even_if_metadata_claims_owner():
    with TestClient(app) as client:
        owner, headers = _login(client)
        principal, key = create_principal(client, headers, "service-storage")
        grant = grant_service_storage(owner, principal["id"])
        with session_scope() as db:
            db.query(ServiceGrant).filter_by(service_principal_id=principal["id"]).one().grant_status = "revoked"
        result = client.post("/api/v2/internal/agents/runs", headers={"X-Service-Api-Key": key}, json={
            **grant, "metadata": {"created_via": "analyses"},
        })
        assert result.status_code == 403
        assert "active grant" in result.json()["message"]
