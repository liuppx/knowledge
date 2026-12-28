"""Acceptance contract: a Warehouse binding makes its files searchable in one task."""

from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient

from knowledge.db.session import engine, session_scope
from knowledge.main import app
from knowledge.models import (
    EmbeddingRecord, ImportTask, UnitEmbeddingRecord, WarehouseAuthorization,
)
from knowledge.services.unit_retrieval import UnitEmbeddingIndexer
from knowledge.workers.runner import Worker
from tests.helpers import create_warehouse_grant, directory_path
from tests.test_analysis_runs_api import _login


@pytest.fixture
def bound(directory_store):
    with TestClient(app) as client:
        owner, headers = _login(client)
        grant = create_warehouse_grant(owner, roots=["/personal/demo_1"], scopes=["asset:read"])
        kb_id = grant["kb_id"]
        base = f"/api/v2/public/knowledge/{kb_id}"
        path = "/personal/demo_1/nested/guide.md"
        local = directory_path(owner, path)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text("# KY-ORBIT-271\nWednesday handover", encoding="utf-8")
        binding = client.post(base + "/bindings", headers=headers, json={
            "source_path": "/personal/demo_1", "warehouse_authorization_id": grant["warehouse_authorization_id"],
        }).json()

        def run(action="import"):
            task = client.post(base + f"/tasks:{action}frombindings", headers=headers,
                               json={"binding_ids": [binding["id"]]})
            task.raise_for_status()
            Worker().process_once()
            return client.get(f"/api/v2/public/tasks/{task.json()['id']}", headers=headers).json()

        yield client, headers, kb_id, base, binding, local, run


def test_import_search_citation_isolation_and_repeat_without_reembedding(bound, monkeypatch):
    client, headers, kb_id, base, binding, _, run = bound
    # Database chunk vectors must be reused, including on unchanged imports.
    monkeypatch.setattr(UnitEmbeddingIndexer, "_embedding", lambda self: pytest.fail("duplicate embedding"))
    task = run()
    assert task["status"] == "succeeded"
    count = task["stats_json"]["searchable_evidence_count"]
    assert count > 0
    sources = client.get(base + "/sources", headers=headers).json()
    assert len(sources) == 1
    assert sources[0]["binding_id"] == binding["id"]
    assert sources[0]["warehouse_authorization_id"] == binding["warehouse_authorization_id"]
    assert client.get(base + "/bindings", headers=headers).json()[0]["searchable_document_count"] == 1
    question = {"query": "KY-ORBIT-271"}
    result = client.post(base + "/search:compare", json=question, headers=headers).json()
    assert result["current_release"] is None and not result["formal_only"]["hits"]
    hit = result["evidence_only"]["hits"][0]
    assert result["formal_first"]["hits"][0]["evidence_id"] == hit["evidence_id"]
    assert hit["source_refs"] == ["/personal/demo_1/nested/guide.md"]
    assert hit["audit_info"]["source_locator"]["chunk_index"] == 0
    other = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "empty"}).json()["id"]
    empty = client.post(f"/api/v2/public/knowledge/{other}/search:compare", json=question, headers=headers).json()
    assert not any(empty[mode]["hits"] for mode in ("evidence_only", "formal_first", "formal_only"))

    again = run()
    assert again["stats_json"]["skipped_files"] == 1
    assert again["stats_json"]["searchable_evidence_count"] == count
    assert run("reindex")["status"] == "succeeded"
    evidence = client.get(base + "/evidence", headers=headers).json()
    assert len(evidence) == count and evidence[0]["id"] == hit["evidence_id"]
    with session_scope() as db:
        vectors = db.query(UnitEmbeddingRecord).filter_by(kb_id=kb_id, unit_kind="evidence").all()
        assert len(vectors) == count
        assert vectors[0].vector_json == db.query(EmbeddingRecord).filter_by(kb_id=kb_id).first().vector_json
    assert client.post(base + "/units:reindex", headers=headers).json()["skipped"] == count


def test_keyword_import_skips_embedding_and_can_be_backfilled(bound, monkeypatch):
    from knowledge.core.settings import get_settings
    from knowledge.services.embedding import MockEmbeddingProvider

    client, headers, kb_id, base, _, _, run = bound
    settings = get_settings()
    with monkeypatch.context() as scoped:
        scoped.setattr(settings, "retrieval_hybrid_enabled", False)
        scoped.setattr(settings, "retrieval_rerank_enabled", False)
        scoped.setattr(MockEmbeddingProvider, "embed_texts", lambda *args: pytest.fail("unexpected embedding"))
        assert run()["status"] == "succeeded"
        assert run()["status"] == "succeeded"
        hits = client.post(base + "/search:compare", headers=headers, json={"query": "handover"}).json()
        assert len(hits["formal_first"]["hits"]) == 1
        assert hits["formal_first"]["hits"][0]["source_refs"] == ["/personal/demo_1/nested/guide.md"]
        assert client.get(base + "/bindings", headers=headers).json()[0]["searchable_document_count"] == 1
        assert client.post(base + "/units:reindex", headers=headers).status_code == 400
        with session_scope() as db:
            assert db.query(EmbeddingRecord).filter_by(kb_id=kb_id).count() == 0
            assert db.query(UnitEmbeddingRecord).filter_by(kb_id=kb_id).count() == 0

    # Enabling hybrid retrieval later must not require a file change.
    assert client.post(base + "/units:reindex", headers=headers).json()["indexed"] == 1
    assert run()["status"] == "succeeded"
    assert client.post(base + "/units:reindex", headers=headers).json()["skipped"] == 1


def test_unpublished_search_does_not_pad_results_with_unmatched_excerpts(bound):
    client, headers, _, base, _, local, run = bound
    local.write_text("# Alpha\nHandover instructions\n\n# Beta\nBudget notes", encoding="utf-8")
    assert run()["status"] == "succeeded"
    assert len(client.get(base + "/evidence", headers=headers).json()) == 2
    for query, expected in (("Handover", 1), ("absentkeyword", 0)):
        response = client.post(base + "/search:compare", headers=headers, json={"query": query, "top_k": 5})
        response.raise_for_status()
        result = response.json()
        assert len(result["evidence_only"]["hits"]) == expected
        assert result["formal_first"]["hits"] == result["evidence_only"]["hits"]
        log = client.get(base + f"/retrieval/logs/{result['retrieval_log_id']}", headers=headers).json()
        assert log["result_summary_json"]["formal_first_count"] == expected


def test_change_and_delete_retire_search_results_but_preserve_citations(bound):
    client, headers, kb_id, base, _, local, run = bound
    assert run()["status"] == "succeeded"
    source = client.get(base + "/sources", headers=headers).json()[0]
    previous = client.get(base + "/evidence", headers=headers).json()[0]
    candidates = client.post(base + f"/sources/{source['id']}:generatecandidates", headers=headers)
    assert candidates.json()["created_count"] > 0
    local.write_text("Completely different content: UpdatedCode", encoding="utf-8")
    assert run("reindex")["status"] == "succeeded"
    old = client.get(base + f"/evidence/{previous['id']}", headers=headers).json()
    assert old["text"] == previous["text"] and old["vector_status"] == "superseded"
    result = client.post(base + "/search:compare", headers=headers, json={"query": "handover"}).json()
    assert not result["evidence_only"]["hits"]
    assert not result["formal_first"]["hits"]
    assert "UpdatedCode" in client.get(base + "/evidence", headers=headers).json()[0]["text"]
    assert run("delete")["status"] == "succeeded"
    assert client.get(base + "/evidence", headers=headers).json() == []
    with session_scope() as db:
        assert not db.query(UnitEmbeddingRecord).filter_by(kb_id=kb_id, unit_kind="evidence").count()
    assert local.exists()


def test_binding_lifecycle_and_delete_document(bound):
    client, headers, kb_id, base, binding, _, run = bound
    assert run()["status"] == "succeeded"
    url = base + f"/bindings/{binding['id']}"
    def current_source():
        return client.get(base + "/sources", headers=headers).json()[0]
    assert client.patch(url, json={"enabled": False}, headers=headers).status_code == 200
    assert not current_source()["enabled"] and current_source()["warehouse_authorization_id"] is None
    assert client.patch(url, json={"enabled": True}, headers=headers).status_code == 200
    assert current_source()["warehouse_authorization_id"] == binding["warehouse_authorization_id"]
    assert client.delete(url, headers=headers).status_code == 200
    assert not current_source()["enabled"] and current_source()["warehouse_authorization_id"] is None
    assert client.get(base + "/evidence", headers=headers).json()
    doc = client.get(base + "/documents", headers=headers).json()[0]
    assert client.delete(base + f"/documents/{doc['id']}", headers=headers).status_code == 200
    assert not client.get(base + "/evidence", headers=headers).json()


def test_failure_is_visible_and_retry_repairs_skipped_file(bound, monkeypatch):
    client, headers, _, base, _, _, run = bound
    def fail(*args, **kwargs):
        raise ValueError("test index failure")
    with monkeypatch.context() as patch:
        patch.setattr(UnitEmbeddingIndexer, "index_evidence", fail)
        task = run()
    assert task["status"] == "failed" and "test index failure" in task["error_message"]
    assert client.get(base + "/sources", headers=headers).json() == []
    assert client.get(base + "/bindings", headers=headers).json()[0]["sync_status"] == "failed"
    recovered = run()
    assert recovered["status"] == "succeeded"
    assert recovered["stats_json"]["skipped_files"] == 1
    assert recovered["stats_json"]["searchable_evidence_count"] > 0


@pytest.mark.parametrize("grant_state", ["active", "revoked", "replaced"])
def test_offline_upgrade_only_backfills_matching_historical_binding(bound, monkeypatch, grant_state):
    client, headers, kb_id, base, binding, _, run = bound
    migration = import_module("migrations.versions.20261227_2200-binding_evidence")
    # Simulate a v0.0.23 task: stored chunks and vectors, no searchable source.
    with monkeypatch.context() as patch:
        patch.setattr("knowledge.services.ingestion.IngestionService._sync_evidence", lambda *args: 0)
        task = run()
    assert task["status"] == "succeeded"
    with session_scope() as db:
        if grant_state == "revoked":
            db.get(WarehouseAuthorization, binding["warehouse_authorization_id"]).status = "revoked"
        elif grant_state == "replaced":
            row = db.get(ImportTask, task["id"])
            row.stats_json = {**row.stats_json, "path_grants": {binding["source_path"]: "wauth_previous"}}
    monkeypatch.setattr(UnitEmbeddingIndexer, "_embedding", lambda self: pytest.fail("offline upgrade"))
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
        migration.upgrade()
    evidence = client.get(base + "/evidence", headers=headers).json()
    if grant_state != "active":
        assert not evidence
        return
    assert len(client.get(base + "/sources", headers=headers).json()) == 1
    assert len(evidence) == task["stats_json"]["processed_chunks"] > 0
    assert client.post(base + "/units:reindex", headers=headers).json()["skipped"] == len(evidence)


def test_empty_rescan_preserves_missing_file_history(bound):
    client, headers, _, base, _, local, run = bound
    assert run()["status"] == "succeeded"
    local.unlink()
    assert run()["status"] == "succeeded"
    assets = client.get(base + "/assets", headers=headers).json()
    assert [asset["availability_status"] for asset in assets] == ["missing"]
    result = client.post(base + "/search:compare", headers=headers,
                         json={"query": "handover", "availability_mode": "healthy_only"}).json()
    assert not result["evidence_only"]["hits"]


def test_cancel_during_evidence_rolls_back_document_and_evidence(bound, monkeypatch):
    client, headers, _, base, _, _, run = bound
    from knowledge.services.ingestion import IngestionService
    sync = IngestionService._sync_evidence

    def cancel_after_sync(self, db, task, *args):
        count = sync(self, db, task, *args)
        with session_scope() as other:
            other.get(ImportTask, task.id).status = "cancel_requested"
        return count

    monkeypatch.setattr(IngestionService, "_sync_evidence", cancel_after_sync)
    task = run()
    assert task["status"] == "canceled"
    for path in ("/sources", "/documents", "/evidence"):
        assert client.get(base + path, headers=headers).json() == []


@pytest.mark.parametrize("action", ["delete", "reindex"])
def test_cancel_preserves_existing_document_evidence_and_search(bound, monkeypatch, action):
    client, headers, kb_id, base, _, local, run = bound
    from knowledge.services.ingestion import IngestionService

    assert run()["status"] == "succeeded"
    documents = client.get(base + "/documents", headers=headers).json()
    evidence = client.get(base + "/evidence", headers=headers).json()
    with session_scope() as db:
        vectors = {
            row.id: row.vector_json
            for row in db.query(UnitEmbeddingRecord).filter_by(kb_id=kb_id, unit_kind="evidence")
        }
    method = "_handle_delete" if action == "delete" else "_sync_evidence"
    original = getattr(IngestionService, method)

    def cancel_after_work(self, db, task, *args):
        result = original(self, db, task, *args)
        response = client.post(f"/api/v2/public/tasks/{task.id}:cancel", headers=headers)
        assert response.status_code == 200 and response.json()["status"] == "cancel_requested"
        return result

    monkeypatch.setattr(IngestionService, method, cancel_after_work)
    if action == "reindex":
        local.write_text("Replacement content should be rolled back", encoding="utf-8")
    task = run(action)
    assert task["status"] == "canceled"
    assert task["stats_json"]["rollback"]["restored_documents"] == len(documents)
    assert client.get(base + "/documents", headers=headers).json() == documents
    assert client.get(base + "/evidence", headers=headers).json() == evidence
    result = client.post(base + "/search:compare", headers=headers, json={"query": "KY-ORBIT-271"}).json()
    assert result["evidence_only"]["hits"][0]["evidence_id"] == evidence[0]["id"]
    with session_scope() as db:
        assert {
            row.id: row.vector_json
            for row in db.query(UnitEmbeddingRecord).filter_by(kb_id=kb_id, unit_kind="evidence")
        } == vectors
    assert local.exists()


def test_imported_vectors_enable_semantic_recall_without_manual_reindex(bound, monkeypatch):
    client, headers, _, base, _, _, run = bound
    from knowledge.api.routes_search_lab import search_lab_service
    from knowledge.services.embedding import MockEmbeddingProvider

    class TestProvider(MockEmbeddingProvider):
        provider_name = "test-vector"

        def embed_query(self, text):
            return [1.0, 0.0]

    monkeypatch.setattr(MockEmbeddingProvider, "embed_texts", lambda self, texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(search_lab_service.service_search_service, "_embedding_provider", TestProvider(2))
    assert run()["status"] == "succeeded"
    response = client.post(base + "/search:compare", headers=headers, json={"query": "unrelatedxyz"}).json()
    assert response["evidence_only"]["hits"][0]["source_refs"] == ["/personal/demo_1/nested/guide.md"]
    log = client.get(base + f"/retrieval/logs/{response['retrieval_log_id']}", headers=headers).json()
    assert log["trace_json"]["evidence"]["vector_signal"] == "active"
    assert log["trace_json"]["evidence"]["vector_widened"] > 0
