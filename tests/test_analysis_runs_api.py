from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
from sqlalchemy import update

from knowledge.db.session import session_scope
from knowledge.core.settings import get_settings
from knowledge.main import app
from knowledge.models import AgentRun, AgentRunArtifact, AgentRunEvent, ServicePrincipal
from knowledge.services.agent_runs import AgentRunService
from knowledge.services.warehouse_scope import warehouse_app_path
from tests.helpers import create_warehouse_grant


def _login(client: TestClient) -> tuple[str, dict[str, str]]:
    account = Account.create()
    challenge = client.post("/api/v2/public/auth:challenge", json={"wallet_address": account.address}).json()
    signature = account.sign_message(encode_defunct(text=challenge["message"])).signature.hex()
    token = client.post("/api/v2/public/auth:verify", json={"wallet_address": account.address, "signature": signature}).json()["access_token"]
    return account.address, {"Authorization": f"Bearer {token}"}


def test_user_can_create_and_list_own_analysis_runs_without_service_key(warehouse_files) -> None:
    with TestClient(app) as client:
        owner_address, headers = _login(client)
        grant = create_warehouse_grant(owner_address)
        created = client.post(
            "/api/v2/public/analyses",
            headers=headers,
            json={
                **grant,
                "warehouse_path": "/apps/knowledge.yeying.pub/uploads/sales.csv",
                "intent": "汇总销售额",
                "constraints": {"max_rows": 500, "allow_sampling": False, "output_formats": ["markdown", "csv"]},
            },
        )
        assert created.status_code == 200
        assert created.json()["run_type"] == "spreadsheet_analysis"
        assert "api_key" not in created.json()
        assert created.json()["metadata_json"]["constraints"] == {
            "max_rows": 500,
            "allow_sampling": False,
            "output_formats": ["markdown", "csv"],
        }
        listed = client.get("/api/v2/public/analyses", headers=headers)
        assert listed.status_code == 200
        assert [run["id"] for run in listed.json()] == [created.json()["id"]]


def test_manual_warehouse_tool_connection_is_retired(warehouse_files) -> None:
    with TestClient(app) as client:
        _, headers = _login(client)
        assert client.get("/api/v2/public/warehouse/tool/credentials", headers=headers).status_code == 404
        assert client.post("/api/v2/public/warehouse/tool/credentials:connect", headers=headers).status_code == 404
        assert client.get("/analysis-runs", headers=headers).status_code == 404


def test_analysis_events_and_artifacts_are_limited_to_run_owner(warehouse_files) -> None:
    with TestClient(app) as client:
        owner_address, owner_headers = _login(client)
        _, other_headers = _login(client)
        grant = create_warehouse_grant(owner_address)
        created = client.post(
            "/api/v2/public/analyses",
            headers=owner_headers,
            json={**grant, "warehouse_path": "/apps/knowledge.yeying.pub/uploads/sales.csv", "intent": "汇总销售额"},
        )
        assert created.status_code == 200
        run_id = created.json()["id"]
        artifact_path = warehouse_app_path(f"runs/{run_id}/artifacts/summary.md")
        warehouse_files[grant["warehouse_authorization_id"]][artifact_path] = b"# Summary\n"
        with session_scope() as db:
            db.add(AgentRunEvent(run_id=run_id, sequence=2, event_type="progress", stage="load", progress=25, message="读取数据"))
            db.add(AgentRunArtifact(
                run_id=run_id,
                artifact_key="summary",
                artifact_type="report",
                role="output",
                status="final",
                warehouse_path=artifact_path,
                file_name="summary.md",
                content_type="text/markdown",
                size=12,
                sha256="a" * 64,
            ))

        events = client.get(f"/api/v2/public/analyses/{run_id}/events", headers=owner_headers)
        artifacts = client.get(f"/api/v2/public/analyses/{run_id}/artifacts", headers=owner_headers)
        assert events.status_code == 200
        assert any(event["message"] == "读取数据" for event in events.json())
        assert artifacts.status_code == 200
        assert artifacts.json()[0]["file_name"] == "summary.md"

        download = client.get(f"/api/v2/public/analyses/{run_id}/artifacts/{artifacts.json()[0]['id']}:download", headers=owner_headers)
        assert download.status_code == 200
        assert download.content == b"# Summary\n"
        assert download.headers["content-type"].startswith("text/markdown")

        assert client.get(f"/api/v2/public/analyses/{run_id}/events", headers=other_headers).status_code == 404
        assert client.get(f"/api/v2/public/analyses/{run_id}/artifacts", headers=other_headers).status_code == 404
        assert client.get(f"/api/v2/public/analyses/{run_id}/artifacts/{artifacts.json()[0]['id']}:download", headers=other_headers).status_code == 404


def test_analysis_run_owner_can_cancel_queued_run(monkeypatch, warehouse_files) -> None:
    with TestClient(app) as client:
        owner_address, owner_headers = _login(client)
        _, other_headers = _login(client)
        monkeypatch.setattr(get_settings(), "admin_wallet_addresses", [owner_address.lower()])
        grant = create_warehouse_grant(owner_address)
        created = client.post(
            "/api/v2/public/analyses",
            headers=owner_headers,
            json={**grant, "warehouse_path": "/apps/knowledge.yeying.pub/uploads/sales.csv", "intent": "汇总销售额"},
        )
        assert created.status_code == 200
        run_id = created.json()["id"]
        queued_before = client.get("/api/v2/admin/ops/overview", headers=owner_headers).json()
        assert queued_before["analysis_runs_queued"] >= 1

        cancelled = client.post(f"/api/v2/public/analyses/{run_id}:cancel", headers=owner_headers)
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert client.get(f"/api/v2/public/analyses/{run_id}", headers=owner_headers).json()["status"] == "cancelled"
        cancelled_counts = client.get("/api/v2/admin/ops/overview", headers=owner_headers).json()
        assert cancelled_counts["analysis_runs_cancelled"] >= queued_before["analysis_runs_cancelled"] + 1

        events = client.get(f"/api/v2/public/analyses/{run_id}/events", headers=owner_headers)
        assert [event["event_type"] for event in events.json()] == ["run.queued", "run.cancelled"]
        assert client.post(f"/api/v2/public/analyses/{run_id}:cancel", headers=other_headers).status_code == 404


def test_analysis_run_owner_can_retry_cancelled_run(warehouse_files) -> None:
    with TestClient(app) as client:
        owner_address, owner_headers = _login(client)
        _, other_headers = _login(client)
        grant = create_warehouse_grant(owner_address)
        created = client.post(
            "/api/v2/public/analyses",
            headers=owner_headers,
            json={**grant, "warehouse_path": "/apps/knowledge.yeying.pub/uploads/sales.csv", "intent": "汇总销售额"},
        )
        assert created.status_code == 200
        run_id = created.json()["id"]

        active_retry = client.post(f"/api/v2/public/analyses/{run_id}:retry", headers=owner_headers)
        assert active_retry.status_code == 409

        cancelled = client.post(f"/api/v2/public/analyses/{run_id}:cancel", headers=owner_headers)
        assert cancelled.status_code == 200
        retried = client.post(f"/api/v2/public/analyses/{run_id}:retry", headers=owner_headers)
        assert retried.status_code == 200
        assert retried.json()["id"] != run_id
        assert retried.json()["status"] == "queued"
        assert retried.json()["retry_of_run_id"] == run_id
        assert retried.json()["attempt"] == 2

        again = client.post(f"/api/v2/public/analyses/{run_id}:retry", headers=owner_headers)
        assert again.status_code == 200
        assert again.json()["id"] == retried.json()["id"]
        assert client.post(f"/api/v2/public/analyses/{run_id}:retry", headers=other_headers).status_code == 404


def test_cancellation_retries_if_worker_claims_queued_run_concurrently(warehouse_files) -> None:
    with TestClient(app) as client:
        owner_address, owner_headers = _login(client)
        grant = create_warehouse_grant(owner_address)
        created = client.post(
            "/api/v2/public/analyses",
            headers=owner_headers,
            json={**grant, "warehouse_path": "/apps/knowledge.yeying.pub/uploads/sales.csv", "intent": "汇总销售额"},
        )
        assert created.status_code == 200
        run_id = created.json()["id"]

        with session_scope() as cancel_session:
            run = cancel_session.get(AgentRun, run_id)
            principal = cancel_session.get(ServicePrincipal, run.service_principal_id)
            assert run.status == "queued"
            with session_scope() as worker_session:
                worker_session.execute(
                    update(AgentRun)
                    .where(AgentRun.id == run_id)
                    .where(AgentRun.status == "queued")
                    .values(status="running")
                )

            cancelled = AgentRunService().finish_run(cancel_session, principal, run_id, "cancelled")
            assert cancelled.status == "cancelled"

        events = client.get(f"/api/v2/public/analyses/{run_id}/events", headers=owner_headers)
        assert [event["event_type"] for event in events.json()] == ["run.queued", "run.cancelled"]
