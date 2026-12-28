import csv
import io
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from knowledge.db.session import session_scope
from knowledge.main import app
from knowledge.models import AgentRun, WarehouseAuthorization
from knowledge.services.spreadsheet_analysis import SpreadsheetAnalysisService
from knowledge.services.spreadsheet_planner_provider import SpreadsheetPlanningProvider, SpreadsheetPlanningResult
from knowledge.utils.time import utc_now
from tests.helpers import create_warehouse_grant
from tests.test_analysis_runs_api import _login


def _url(grant):
    return f"/api/v2/public/knowledge/{grant['kb_id']}/warehouse/authorizations/{grant['warehouse_authorization_id']}"


def _upload(client, headers, grant, directory, name="sales.csv", content=b"region,amount\neast,42\nwest,18\n"):
    return client.post(
        _url(grant) + "/files", headers=headers, data={"target_dir": directory},
        files={"file": (name, content, "text/csv")},
    )


def _analysis(client, headers, grant, path):
    return client.post("/api/v2/public/analyses", headers=headers, json={
        **grant, "warehouse_path": path, "intent": "检查销售数据结构",
    })


def _process(run_id):
    with session_scope() as db:
        run = db.get(AgentRun, run_id)
        run.status = "running"
        db.commit()
        return SpreadsheetAnalysisService().process(db, run_id).status


def test_scoped_upload_preview_worker_and_download_use_the_selected_directory(warehouse_files):
    with TestClient(app) as client:
        owner, headers = _login(client)
        root = "/personal/销售"
        grant = create_warehouse_grant(owner, roots=["/apps/demo", root])
        url = _url(grant)
        upload = _upload(client, headers, grant, root + "/2026")
        assert upload.status_code == 201
        path = upload.json()["warehouse_path"]
        assert path == root + "/2026/sales.csv"
        assert _upload(client, headers, grant, root + "/2026").status_code == 409
        entries = client.get(url + "/entries", headers=headers, params={"path": root + "/2026"}).json()["entries"]
        assert [row["path"] for row in entries] == [path]
        preview = client.get(url + "/preview", headers=headers, params={"path": path})
        assert "east" in preview.json()["preview"]
        created = _analysis(client, headers, grant, path)
        assert created.status_code == 200
        run_id = created.json()["id"]
        run_path = f"{root}/runs/{run_id}"
        assert created.json()["warehouse_run_path"] == run_path
        assert _process(run_id) == "completed"
        files = warehouse_files[grant["warehouse_authorization_id"]]
        assert run_path + "/manifest.json" in files
        api = f"/api/v2/public/analyses/{run_id}/artifacts"
        artifact = client.get(api, headers=headers).json()[0]
        assert artifact["warehouse_path"].startswith(run_path + "/artifacts/")
        download = api + f"/{artifact['id']}:download"
        assert client.get(download, headers=headers).content == files[artifact["warehouse_path"]]
        with session_scope() as db:
            db.get(WarehouseAuthorization, grant["warehouse_authorization_id"]).status = "revoked"
        assert client.get(download, headers=headers).status_code == 403


@pytest.mark.parametrize("operator_key", ["op", "function"])
def test_handover_analysis_reports_only_computations_that_ran(warehouse_files, monkeypatch, operator_key):
    def generate(self, intent, profile):
        assert intent == "按 team 汇总 records"
        assert [column["name"] for column in profile["columns"]] == ["team", "records"]
        return SpreadsheetPlanningResult({
            "group_by": ["team"],
            "aggregations": [{"column": "records", operator_key: "sum", "alias": "total"}],
        })

    monkeypatch.setattr(SpreadsheetPlanningProvider, "generate", generate)
    with TestClient(app) as client:
        owner, headers = _login(client)
        root = "/personal/验收"
        grant = create_warehouse_grant(owner, roots=[root])
        fixture = Path(__file__).resolve().parents[1] / "docs/validation/warehouse/交接表.csv"
        uploaded = _upload(client, headers, grant, root, fixture.name, fixture.read_bytes())
        created = client.post("/api/v2/public/analyses", headers=headers, json={
            **grant, "warehouse_path": uploaded.json()["warehouse_path"],
            "intent": "按 team 汇总 records", "constraints": {"output_formats": ["csv", "markdown"]},
        })
        run_id = created.json()["id"]
        assert _process(run_id) == "completed"
        api = f"/api/v2/public/analyses/{run_id}"
        files = {item["file_name"]: item["id"] for item in client.get(api + "/artifacts", headers=headers).json()}

        def download(name):
            response = client.get(f"{api}/artifacts/{files[name]}:download", headers=headers)
            response.raise_for_status()
            return response.content.decode("utf-8-sig")

        summary = download("summary.md")
        events = client.get(api + "/events", headers=headers).json()
        if operator_key == "op":
            rows = csv.DictReader(io.StringIO(download("result.csv")))
            assert {row["team"]: int(row["total"]) for row in rows} == {"资料组": 17, "审核组": 8}
            assert "结果行数：2" in summary
        else:
            assert "result.csv" not in files
            assert "仅生成表格概览" in summary
            assert any("未执行数据计算" in event["message"] for event in events)


def test_read_only_grant_can_browse_but_cannot_upload_or_start_analysis(warehouse_files):
    with TestClient(app) as client:
        owner, headers = _login(client)
        root = "/apps/knowledge.yeying.pub"
        grant = create_warehouse_grant(owner, scopes=["asset:read"])
        assert client.get(_url(grant) + "/entries", headers=headers, params={"path": root}).status_code == 200
        assert _upload(client, headers, grant, root).status_code == 403
        assert _analysis(client, headers, grant, root + "/sales.csv").status_code == 403
        assert _analysis(client, headers, {}, root + "/sales.csv").status_code in {400, 422}
        assert client.get("/api/v2/public/analyses", headers=headers).json() == []
        assert not any(warehouse_files.values())


def test_file_access_rejects_mismatched_scopes_and_oversize_files_before_io(warehouse_files):
    with TestClient(app) as client:
        owner, headers = _login(client)
        _, other = _login(client)
        grant = create_warehouse_grant(owner, roots=["/personal/docs"])
        wrong_kb = {**grant, "kb_id": create_warehouse_grant(owner)["kb_id"]}
        for invalid, auth, path in [
            (wrong_kb, headers, "/personal/docs"),
            (grant, other, "/personal/docs"),
            (grant, headers, "/personal/docs2"),
            (grant, headers, "/personal/docs/../other"),
        ]:
            assert _upload(client, auth, invalid, path).status_code == 403
            assert client.get(_url(invalid) + "/entries", headers=auth, params={"path": path}).status_code == 403
            assert client.get(_url(invalid) + "/preview", headers=auth, params={"path": path + "/a.md"}).status_code == 403
            assert _analysis(client, auth, invalid, path + "/sales.csv").status_code == 403
        assert _upload(client, headers, grant, "/personal/docs", "../other.csv").status_code == 400
        assert _upload(client, headers, grant, "/personal/docs", content=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
        assert not warehouse_files


@pytest.mark.parametrize("change", ["revoked", "expired", "deleted"])
def test_queued_analysis_never_switches_to_an_account_credential(warehouse_files, change):
    with TestClient(app) as client:
        owner, headers = _login(client)
        grant = create_warehouse_grant(owner)
        path = "/apps/knowledge.yeying.pub/sales.csv"
        run = _analysis(client, headers, grant, path).json()
        with session_scope() as db:
            row = db.get(WarehouseAuthorization, grant["warehouse_authorization_id"])
            if change == "expired":
                row.expires_at = utc_now() - timedelta(seconds=1)
            elif change == "deleted":
                db.delete(row)
            else:
                row.status = change
        assert _process(run["id"]) == "failed"
        result = client.get(f"/api/v2/public/analyses/{run['id']}", headers=headers).json()
        assert result["manifest_sync_status"] == "failed"
        assert client.post(f"/api/v2/public/analyses/{run['id']}:retry", headers=headers).status_code == 403
