from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from threading import Event

import pytest
from eth_account import Account
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update

from knowledge.core.settings import get_settings
from knowledge.db.session import session_scope
from knowledge.main import app
from knowledge.models import (
    AgentRun,
    AgentRunArtifact,
    AgentRunEvent,
    AgentRunStep,
    WorkerStatus,
)
from knowledge.services.agent_run_progress import AgentRunProgressService
from knowledge.services.spreadsheet_analysis import (
    SpreadsheetAnalysisQueue,
    SpreadsheetAnalysisService,
)
from knowledge.utils.time import utc_now
from knowledge.workers.runner import Worker, WorkerHeartbeat
from tests.helpers import create_warehouse_grant
from tests.test_agent_runs import login


@pytest.fixture
def analysis_run(warehouse_files):
    with TestClient(app) as client:
        account = Account.create()
        headers = login(client, account)
        grant = create_warehouse_grant(account.address)
        content = b"region,amount\neast,42\nwest,18\n"
        upload = client.post(
            f"/api/v2/public/knowledge/{grant['kb_id']}/warehouse/authorizations/{grant['warehouse_authorization_id']}/files",
            headers=headers,
            data={"target_dir": "/apps/knowledge.yeying.pub/uploads"},
            files={"file": ("sales.csv", content, "text/csv")},
        )
        upload.raise_for_status()
        created = client.post(
            "/api/v2/public/analyses", headers=headers,
            json={**grant, "warehouse_path": upload.json()["warehouse_path"], "intent": "检查表格结构"},
        )
        created.raise_for_status()
        run_id = created.json()["id"]
        with session_scope() as db:
            run = db.get(AgentRun, run_id)
            run.created_at = utc_now() - timedelta(days=365)
        with session_scope() as db:
            assert SpreadsheetAnalysisQueue.claim_next(db, "analysis-test-worker") == run_id
        yield client, headers, run_id, account.address.lower(), hashlib.sha256(content).hexdigest()
        with session_scope() as db:
            db.execute(
                update(AgentRun)
                .where(AgentRun.owner_wallet_address == account.address.lower())
                .where(AgentRun.status.in_(("queued", "running")))
                .values(status="cancelled", finished_at=utc_now())
            )


@pytest.mark.parametrize("legacy", [False, True])
def test_worker_recovers_expired_analysis_and_preserves_retry_lineage(analysis_run, monkeypatch, legacy, warehouse_files):
    client, headers, run_id, owner, _ = analysis_run
    expired = utc_now() - timedelta(seconds=get_settings().worker_run_lease_ttl_seconds + 10)
    with session_scope() as db:
        run = db.get(AgentRun, run_id)
        run.started_at = expired
        run.heartbeat_at = None if legacy else expired
        run.claimed_by = None if legacy else "lost-worker"
        db.add(AgentRunStep(run_id=run_id, sequence=1, step_type="resolve", status="completed"))
        db.add(AgentRunStep(run_id=run_id, sequence=2, step_type="profile", status="running"))
    worker = Worker()
    monkeypatch.setattr(worker, "_claim_batch", lambda limit: [])
    monkeypatch.setattr(worker, "_process_spreadsheet_runs", lambda limit: 0)

    assert worker.process_once() == 0
    failed = client.get(f"/api/v2/public/analyses/{run_id}", headers=headers).json()
    assert failed["status"] == "failed"
    assert "心跳已过期" in failed["error_summary"]
    assert failed["finished_at"]
    assert failed["manifest_sync_status"] == "synced"
    with session_scope() as db:
        steps = list(db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run_id).order_by(AgentRunStep.sequence)))
        assert [step.status for step in steps] == ["completed", "failed"]
        assert steps[1].finished_at is not None
        assert SpreadsheetAnalysisQueue.recover_stale_runs(db) == []
    events = client.get(f"/api/v2/public/analyses/{run_id}/events", headers=headers).json()
    assert [event["event_type"] for event in events] == ["run.queued", "run.failed"]
    assert events[-1]["retryable"] is True
    manifest = next(iter(warehouse_files.values()))[failed["warehouse_run_path"] + "/manifest.json"]
    assert json.loads(manifest)["status"] == "failed"

    retried = client.post(f"/api/v2/public/analyses/{run_id}:retry", headers=headers)
    assert retried.status_code == 200
    child = retried.json()
    assert child["status"] == "queued"
    assert child["retry_of_run_id"] == run_id
    assert child["attempt"] == 2
    assert child["claimed_by"] is None and child["heartbeat_at"] is None


def test_analysis_heartbeat_checks_claim_owner_and_terminal_status(analysis_run):
    client, headers, run_id, _, _ = analysis_run
    old_heartbeat = utc_now() - timedelta(seconds=30)
    with session_scope() as db:
        db.get(AgentRun, run_id).heartbeat_at = old_heartbeat
        db.add(WorkerStatus(worker_name="analysis-test-worker", last_seen_at=old_heartbeat))
    with session_scope() as db:
        assert SpreadsheetAnalysisQueue.touch_heartbeat(db, run_id, "another-worker") is False
        assert db.get(AgentRun, run_id).heartbeat_at == old_heartbeat
        assert SpreadsheetAnalysisQueue.touch_heartbeat(db, run_id, "analysis-test-worker") is True
        assert db.get(AgentRun, run_id).heartbeat_at > old_heartbeat
        assert db.get(WorkerStatus, "analysis-test-worker").last_seen_at > old_heartbeat
        assert SpreadsheetAnalysisQueue.recover_stale_runs(db) == []
    assert client.post(f"/api/v2/public/analyses/{run_id}:cancel", headers=headers).status_code == 200
    with session_scope() as db:
        assert SpreadsheetAnalysisQueue.touch_heartbeat(db, run_id, "analysis-test-worker") is False


def test_recovery_rechecks_heartbeat_after_selecting_candidate(analysis_run, monkeypatch):
    _, _, run_id, _, _ = analysis_run
    expired = utc_now() - timedelta(seconds=get_settings().worker_run_lease_ttl_seconds + 10)
    with session_scope() as db:
        db.get(AgentRun, run_id).heartbeat_at = expired
    fail_run = AgentRunProgressService.fail_run

    def refresh_then_fail(self, db, candidate_id, message, **options):
        assert candidate_id == run_id
        with session_scope() as heartbeat_db:
            assert SpreadsheetAnalysisQueue.touch_heartbeat(heartbeat_db, run_id, "analysis-test-worker")
        return fail_run(self, db, candidate_id, message, **options)

    monkeypatch.setattr(AgentRunProgressService, "fail_run", refresh_then_fail)
    with session_scope() as db:
        assert SpreadsheetAnalysisQueue.recover_stale_runs(db) == []
        assert db.get(AgentRun, run_id).status == "running"


def test_expired_worker_cannot_register_artifact_or_emit_second_failure(analysis_run, monkeypatch):
    _, _, run_id, _, expected_sha = analysis_run
    service = SpreadsheetAnalysisService()
    write = service.artifacts.asset_store.write

    def expire_during_upload(*args, **kwargs):
        asset = write(*args, **kwargs)
        with session_scope() as recovery_db:
            run = recovery_db.get(AgentRun, run_id)
            run.heartbeat_at = utc_now() - timedelta(seconds=get_settings().worker_run_lease_ttl_seconds + 10)
        with session_scope() as recovery_db:
            assert SpreadsheetAnalysisQueue.recover_stale_runs(recovery_db) == [run_id]
        return asset

    monkeypatch.setattr(service.artifacts.asset_store, "write", expire_during_upload)
    with session_scope() as db:
        run = service.process(db, run_id)
        assert run.status == "failed"
        assert "心跳已过期" in run.error_summary
        assert run.input_manifest_json[0]["sha256"] == expected_sha
        assert list(db.scalars(select(AgentRunArtifact).where(AgentRunArtifact.run_id == run_id))) == []
        events = list(db.scalars(select(AgentRunEvent).where(AgentRunEvent.run_id == run_id).order_by(AgentRunEvent.sequence)))
        assert [event.event_type for event in events].count("run.failed") == 1
        assert "run.completed" not in [event.event_type for event in events]
        steps = list(db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run_id).order_by(AgentRunStep.sequence)))
        assert steps[-1].step_type == "publish" and steps[-1].status == "failed"


def test_analysis_claim_skips_locked_queued_run(analysis_run):
    client, headers, run_id, _, _ = analysis_run
    with session_scope() as db:
        original = db.get(AgentRun, run_id)
        original.status = "queued"
        grant = {"kb_id": original.warehouse_kb_id, "warehouse_authorization_id": original.warehouse_authorization_id}
        source_path = original.input_manifest_json[0]["warehousePath"]
    created = client.post(
        "/api/v2/public/analyses", headers=headers,
        json={**grant, "warehouse_path": source_path, "intent": "检查另一个表格"},
    )
    created.raise_for_status()
    next_run_id = created.json()["id"]
    with session_scope() as db:
        db.get(AgentRun, next_run_id).created_at = utc_now() - timedelta(days=364)
    with session_scope() as locked_db:
        locked_db.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
        with session_scope() as another_db:
            another_db.execute(text("SET LOCAL lock_timeout = '1s'"))
            assert SpreadsheetAnalysisQueue.claim_next(another_db, "second-worker") == next_run_id


def test_worker_initialization_failure_closes_analysis_run(analysis_run, monkeypatch):
    _, _, run_id, _, _ = analysis_run

    def fail_initialization(self):
        raise OSError("analysis service initialization failed")

    monkeypatch.setattr(SpreadsheetAnalysisService, "__init__", fail_initialization)
    worker = Worker()
    with pytest.raises(OSError, match="initialization failed"):
        worker._process_spreadsheet_run(run_id)
    with session_scope() as db:
        assert db.get(AgentRun, run_id).status == "failed"
        events = list(db.scalars(select(AgentRunEvent).where(AgentRunEvent.run_id == run_id)))
        assert sum(event.event_type == "run.failed" for event in events) == 1


def test_worker_renews_heartbeat_while_analysis_is_blocked(analysis_run, monkeypatch):
    _, _, run_id, _, _ = analysis_run
    heartbeat_seen = Event()
    initialize = WorkerHeartbeat.__init__
    touch = SpreadsheetAnalysisQueue.touch_heartbeat
    profile = SpreadsheetAnalysisService._profile

    def fast_heartbeat(self, *args, **kwargs):
        initialize(self, *args, **kwargs)
        self.interval_seconds = 0.01

    def record_heartbeat(db, run_id, worker_name):
        alive = touch(db, run_id, worker_name)
        if alive:
            heartbeat_seen.set()
        return alive

    def blocked_profile(self, path, content):
        heartbeat_seen.clear()
        assert heartbeat_seen.wait(timeout=5), "analysis did not receive a background heartbeat"
        return profile(self, path, content)

    monkeypatch.setattr(WorkerHeartbeat, "__init__", fast_heartbeat)
    monkeypatch.setattr(SpreadsheetAnalysisQueue, "touch_heartbeat", staticmethod(record_heartbeat))
    monkeypatch.setattr(SpreadsheetAnalysisService, "_profile", blocked_profile)
    worker = Worker(worker_name="analysis-test-worker")
    worker._process_spreadsheet_run(run_id)
    with session_scope() as db:
        assert db.get(AgentRun, run_id).status == "completed"


def test_failure_state_rolls_back_if_event_cannot_be_recorded(analysis_run, monkeypatch):
    _, _, run_id, _, _ = analysis_run
    with session_scope() as db:
        db.add(AgentRunStep(run_id=run_id, sequence=1, step_type="resolve", status="running"))

    def fail_event(*args, **kwargs):
        raise RuntimeError("event write failed")

    monkeypatch.setattr(AgentRunProgressService, "event", fail_event)
    with pytest.raises(RuntimeError, match="event write failed"), session_scope() as db:
        AgentRunProgressService().fail_run(db, run_id, "worker lost", retryable=True)
    with session_scope() as db:
        assert db.get(AgentRun, run_id).status == "running"
        step = db.scalar(select(AgentRunStep).where(AgentRunStep.run_id == run_id))
        assert step.status == "running"
