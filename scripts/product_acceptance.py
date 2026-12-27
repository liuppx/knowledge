"""Product acceptance run for docs/validation/产品验证知识库.md §5/§6 using the real documents.

Drives the real HTTP surface (in-process ASGI by default, or --base-url for a
running server) through the whole product loop with a test Warehouse Tool in-process
and mock model provider:

  login → KB → directory authorization → upload docs → bind → import task →
  documents + evidence visible → unpublished search → candidates → accept → items with
  evidence links → publish → search-lab Q01–Q12 → service principal + grant →
  /api/v2/internal/search as a consumer → second-KB isolation check

Prints a Markdown report and writes it to .eval/acceptance_report.md. Exit code
is non-zero when a §6 pass condition fails.

Usage:
  .venv/bin/python scripts/product_acceptance.py            # in-process, knowledge_test DB
  .venv/bin/python scripts/product_acceptance.py --base-url http://127.0.0.1:8002
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

CORPUS_DIR_NAME = "handbook"
CORPUS_FILES = [  # paths under docs/; uploaded under their bare file name
    "README.md",
    "roadmap/知识库架构V1.md",
    "architecture/社区产品关系与开发边界.md",
    "architecture/Agent运行与上下文资产设计.md",
    "integrations/API接入文档.md",
    "guides/控制台操作手册.md",
    "integrations/控制面API文档.md",
    "openapi/knowledge.openapi.yaml",
    "architecture/系统架构.md",
    "archive/Bot与Chat知识库重构PRD.md",
    "integrations/Warehouse鉴权与绑定重构说明.md",
    "integrations/Warehouse凭证使用说明.md",
    "operations/Worker部署与扩缩容建议.md",
]
CORPUS_NAMES = [Path(name).name for name in CORPUS_FILES]
ACTIVE = {"pending", "running", "cancel_requested"}
_acceptance_config_tempdir: tempfile.TemporaryDirectory[str] | None = None


def _configure_config(args: argparse.Namespace) -> None:
    global _acceptance_config_tempdir
    if args.base_url:
        return
    from knowledge.core import settings as settings_module

    _acceptance_config_tempdir = tempfile.TemporaryDirectory(prefix="knowledge-acceptance-")
    config_root = Path(_acceptance_config_tempdir.name)
    (config_root / "knowledge.toml").write_text(
        "[application]\n"
        f"database_url = {json.dumps(args.database_url)}\n"
        'app_env = "development"\n'
        'public_api_rate_limit_per_minute = 5000\n'
        'identity_app_id = "knowledge-acceptance"\n'
        "[warehouse]\n"
        'warehouse_base_url = "https://warehouse.example"\n'

        "[vector_store]\n"
        'vector_store_mode = "db"\n'
        "[model]\n"
        'model_provider_mode = "mock"\n',
        encoding="utf-8",
    )
    settings_module._PROJECT_ROOT = config_root
    settings_module.get_settings.cache_clear()


class Client:
    """Thin wrapper so the same steps run in-process or against a live server."""

    def __init__(self, base_url: str | None, resources: ExitStack) -> None:
        self.resources = resources
        if base_url:
            import httpx

            self._client = httpx.Client(base_url=base_url, timeout=120)
        else:
            from fastapi.testclient import TestClient

            from knowledge.main import app

            self._client = TestClient(app, base_url="https://knowledge.example")
        resources.enter_context(self._client)
        self.in_process = not base_url
        self.headers: dict[str, str] = {}

    def request(self, method: str, path: str, *, expect: int | tuple[int, ...] = 200, headers: dict | None = None, **kwargs):
        response = self._client.request(method, path, headers={**self.headers, **(headers or {})}, **kwargs)
        if response.status_code == 429 and not self.in_process:
            time.sleep(61)
            response = self._client.request(method, path, headers={**self.headers, **(headers or {})}, **kwargs)
        allowed = expect if isinstance(expect, tuple) else (expect,)
        if response.status_code not in allowed:
            raise RuntimeError(f"{method} {path} -> {response.status_code}: {response.text[:400]}")
        return response.json() if response.content else None

    def get(self, path: str, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs):
        return self.request("POST", path, **kwargs)

    def process_pending_once(self) -> None:
        if not self.in_process:
            return
        from knowledge.workers.runner import Worker

        Worker().process_once()


class Report:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.checks: list[tuple[str, bool, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append((name, ok, detail))
        return ok

    def section(self, title: str) -> None:
        self.lines += ["", f"### {title}", ""]

    def line(self, text: str = "") -> None:
        self.lines.append(text)


def login(client: Client) -> str:
    from eth_account import Account
    from eth_account.messages import encode_defunct

    account = Account.create()
    challenge = client.post("/api/v2/public/auth:challenge", json={"wallet_address": account.address})
    signed = Account.sign_message(encode_defunct(text=challenge["message"]), account.key)
    token = client.post("/api/v2/public/auth:verify", json={"wallet_address": account.address, "signature": signed.signature.hex()})
    client.headers = {"Authorization": f"Bearer {token['access_token']}"}
    return account.address


def wait_task(client: Client, task_id: int, report: Report, attempts: int = 60) -> dict:
    task: dict = {}
    for _ in range(attempts):
        task = client.get(f"/api/v2/public/tasks/{task_id}")
        if task["status"] not in ACTIVE:
            return task
        client.process_pending_once()
        time.sleep(0.2)
    report.line(f"- task #{task_id} still {task.get('status')} after {attempts} rounds")
    return task


def spread_candidates(candidates: list[dict], limit: int) -> list[dict]:
    """Sample evenly across source assets so recency does not hide corpus coverage."""
    groups: dict[str, list[dict]] = {}
    for candidate in candidates:
        provenance = candidate.get("provenance_json") or {}
        asset_id = str(provenance.get("asset_id") or "unassigned")
        groups.setdefault(asset_id, []).append(candidate)

    selected: list[dict] = []
    while len(selected) < limit and any(groups.values()):
        for group in groups.values():
            if group and len(selected) < limit:
                selected.append(group.pop(0))
    return selected


def authorize_directory(client: Client, kb_id: int) -> dict:
    endpoint = f"/api/v2/public/knowledge/{kb_id}/warehouse/authorizations"
    scopes = ["asset:read", "asset:write"]
    state = {}
    if client.in_process:
        from datetime import timedelta

        import httpx

        from knowledge.adapters.warehouse_tool import WarehouseToolAssetStore
        from knowledge.api.routes_warehouse_authorizations import authorization_service
        from knowledge.utils.time import utc_now
        from tests import helpers

        key = uuid4().hex
        grant_id = "war_" + key
        request_id = "wri_" + key
        expires = (utc_now() + timedelta(hours=23)).isoformat() + "Z"

        def respond(request):
            if request.url.path.endswith("/integrations/authorizations"):
                state.update(json.loads(request.content))
                return httpx.Response(201, json={
                    "id": grant_id, "requestId": request_id,
                    "authorizationUrl": "https://warehouse.example/authorize?requestid=" + request_id,
                    "expiresAt": (utc_now() + timedelta(minutes=10)).isoformat() + "Z", "maxExpiresAt": expires,
                })
            if request.url.path.endswith("/integrations/codes:exchange"):
                return httpx.Response(200, json={
                    "authorizationId": grant_id, "credentialId": "wt_" + key, "secret": uuid4().hex,
                    "scopes": scopes, "pathPrefixes": ["/personal/acceptance"], "expiresAt": expires,
                })
            if request.url.path.endswith(f"/clients/authorizations/{grant_id}:revoke"):
                return httpx.Response(200, json={"id": grant_id, "status": "revoked"})
            raise AssertionError(request.url.path)

        from unittest.mock import patch

        http = client.resources.enter_context(httpx.Client(transport=httpx.MockTransport(respond)))
        client.resources.enter_context(patch.object(authorization_service, "client", http))
        client.resources.enter_context(patch.object(helpers, "store_root", Path(_acceptance_config_tempdir.name) / "assets"))
        client.resources.enter_context(patch.object(WarehouseToolAssetStore, "_call", helpers.directory_call))

    pending = client.post(endpoint, headers={"Idempotency-Key": uuid4().hex}, expect=201,
                          json={"scopes": scopes, "expires_in": 86400})
    if client.in_process:
        client.post("/api/v2/public/warehouse/authorizations:complete", headers={"Idempotency-Key": uuid4().hex},
                    json={"state": state["state"], "authorization_code": "acceptance"})
    else:
        print("请在已登录的测试浏览器中打开下列链接，为验收知识库选择一个专用读写目录。", flush=True)
        print(pending["authorization_url"], flush=True)
    for _ in range(120):
        item = client.get(f"{endpoint}/{pending['id']}")
        if item["status"] == "active":
            if not set(scopes).issubset(item["scopes"]) or len(item["path_prefixes"]) != 1:
                raise RuntimeError("验收需要一个专用读写目录")
            return item
        if item["status"] != "pending":
            break
        time.sleep(2)
    raise RuntimeError(f"知识库 {kb_id} 未完成目录授权")


def run(args: argparse.Namespace) -> int:
    with ExitStack() as resources:
        return run_acceptance(args, resources)


def run_acceptance(args: argparse.Namespace, resources: ExitStack) -> int:
    _configure_config(args)
    from tests.eval.dataset import DOCS, QUESTIONS

    report = Report()
    client = Client(args.base_url, resources)
    started = time.time()

    report.section("环境")
    if client.in_process:
        login(client)
        report.line("- 本地 TestClient、PostgreSQL 和 Worker，模拟 Warehouse 授权与 Tool，使用测试模型。")
    else:
        from getpass import getpass

        from knowledge.core.origins import normalize_origin

        normalize_origin(args.base_url)
        client.headers = {"Authorization": "Bearer " + getpass("测试账户临时访问令牌（仅本次验收） ")}
        report.line(f"- 联机验收 {args.base_url}")

    # KB.
    kb = client.post("/api/v2/public/knowledge", json={"name": "Knowledge Product Handbook", "description": "产品验证知识库（验收运行）"})
    kb_id = kb["id"]
    report.line(f"- 知识库 #{kb_id} `{kb['name']}`")

    # Upload the acceptance corpus.
    report.section("§6.1/§6.2 导入与文档可见")
    directory = authorize_directory(client, kb_id)
    grant_id = directory["id"]
    report.check("知识库读写目录授权已生效", directory["status"] == "active")
    target_dir = f"{directory['path_prefixes'][0].rstrip('/')}/{CORPUS_DIR_NAME}-{kb_id}"
    uploaded = 0
    for name in CORPUS_FILES:
        content = (REPO_ROOT / "docs" / name).read_bytes()
        client.post(f"/api/v2/public/knowledge/{kb_id}/warehouse/authorizations/{grant_id}/files", expect=201, data={"target_dir": target_dir}, files={"file": (Path(name).name, content, "text/markdown")})
        uploaded += 1
    report.check(f"{len(CORPUS_FILES)} 篇文档上传成功", uploaded == len(CORPUS_FILES), f"{uploaded}/{len(CORPUS_FILES)} → {target_dir}")

    binding = client.post(f"/api/v2/public/knowledge/{kb_id}/bindings", json={"source_path": target_dir, "scope_type": "directory", "warehouse_authorization_id": grant_id})
    task = client.post(f"/api/v2/public/knowledge/{kb_id}/tasks:importfrombindings", json={"binding_ids": [binding["id"]]})
    task = wait_task(client, task["id"], report)
    items = client.get(f"/api/v2/public/tasks/{task['id']}/items")
    report.line(f"- 导入任务 #{task['id']} 状态 `{task['status']}`，文件明细 {len(items)} 条：" + ", ".join(sorted({str(item['status']) for item in items})))
    documents = client.get(f"/api/v2/public/knowledge/{kb_id}/documents")
    names = {doc["source_file_name"] for doc in documents}
    missing = [name for name in CORPUS_NAMES if name not in names]
    report.check(f"{len(CORPUS_FILES)} 篇文档全部导入，无静默跳过", task["status"] == "succeeded" and not missing, f"documents={len(documents)} missing={missing}")
    report.check("文档列表显示文件级状态与 chunk 数", all(doc["parse_status"] and doc["chunk_count"] > 0 for doc in documents) and bool(documents), f"chunks={sum(doc['chunk_count'] for doc in documents)}")
    bindings = client.get(f"/api/v2/public/knowledge/{kb_id}/bindings")
    report.line(f"- 绑定 sync_status `{bindings[0]['sync_status']}` · document_count {bindings[0]['document_count']}")

    # No manual source creation, scan, evidence build or vector backfill here.
    report.section("绑定导入后直接检索")
    sources = client.get(f"/api/v2/public/knowledge/{kb_id}/sources")
    source = next((row for row in sources if row.get("binding_id") == binding["id"]), None)
    report.check("自动登记绑定来源", bool(source and source["warehouse_authorization_id"] == grant_id))
    if source is None:
        raise RuntimeError("import did not register the authorized source")
    evidence = client.get(f"/api/v2/public/knowledge/{kb_id}/evidence", params={"source_id": source["id"]})
    report.check("所有文档已可检索", bindings[0]["searchable_document_count"] == len(documents)
                 and len(evidence) == sum(doc["chunk_count"] for doc in documents) > 0, f"证据 {len(evidence)} 条")
    report.line(
        f"- 已索引 {len(documents)} 篇文档，自动生成 {len(evidence)} 条 Evidence。"
        "下面先在未发布状态下验证原文检索和引用。"
    )
    preview = client.post(f"/api/v2/public/knowledge/{kb_id}/search:compare",
                          json={"query": QUESTIONS[0]["query"], "top_k": 6, "result_view": "audit"})
    expected = {DOCS[key]["file"] for key in QUESTIONS[0]["expected"]}
    matched = {Path(ref).name for hit in preview["evidence_only"]["hits"] for ref in hit["source_refs"]} & expected
    report.check("未发布时检索命中原文引用", bool(matched) and not preview["formal_only"]["hits"]
                 and bool(preview["formal_first"]["hits"]), ", ".join(sorted(matched)))
    report.line(f"- Evidence only 引用命中：{', '.join(sorted(matched)) or '无'}。Formal only 命中数 {len(preview['formal_only']['hits'])}。")

    report.section("知识生产：Evidence → 候选 → 正式知识项")
    generated = client.post(f"/api/v2/public/knowledge/{kb_id}/sources/{source['id']}:generatecandidates")
    candidates = [candidate for candidate in client.get(f"/api/v2/public/knowledge/{kb_id}/candidates") if candidate["review_status"] == "pending_review"]
    report.line(f"- 生成候选 {generated['created_count']}（复用 {generated['reused_count']}），待审核 {len(candidates)}")
    accepted = 0
    acceptance_limit = args.max_accept or len(candidates)
    for candidate in spread_candidates(candidates, acceptance_limit):
        client.post(f"/api/v2/public/knowledge/{kb_id}/candidates/{candidate['id']}:accept", json={})
        accepted += 1
    items_list = client.get(f"/api/v2/public/knowledge/{kb_id}/items")
    report.line(f"- 接受候选 {accepted} 条 → 正式知识项 {len(items_list)}")
    report.check("候选可接受为正式知识项", accepted > 0 and len(items_list) >= accepted)
    without_evidence = [item["id"] for item in items_list if not item.get("evidence_count")]
    report.check("§6.5 每个正式知识项可回查至少一个 Evidence", bool(items_list) and not without_evidence, f"缺证据链的知识项: {without_evidence[:10]}")
    if items_list:
        detail = client.get(f"/api/v2/public/knowledge/{kb_id}/items/{items_list[0]['id']}")
        links = detail["current_revision"]["evidence_links"] if detail.get("current_revision") else []
        report.line(f"- 抽查知识项 #{items_list[0]['id']}「{items_list[0].get('title')}」：修订 #{items_list[0].get('revision_no')}，evidence_links {len(links)}")

    # Publish.
    report.section("发布")
    release = client.post(f"/api/v2/public/knowledge/{kb_id}/releases", json={"version": time.strftime("%Y.%m.%d-acceptance"), "release_note": "产品验收运行"})
    current = client.get(f"/api/v2/public/knowledge/{kb_id}/releases/current")
    report.check("发布成功且成为当前版本", current["release"]["id"] == release["release"]["id"], f"{release['release']['version']} · {len(release['items'])} 个知识项")

    # Search lab Q01–Q12.
    report.section("§6.3 Q01–Q12 检索（search-lab，top_k=6）")
    report.line("| ID | 类型 | formal_first 命中 | 预期来源命中 | Top1 |")
    report.line("| --- | --- | --- | --- | --- |")
    hits_on_expected = 0
    scored = 0
    for question in QUESTIONS:
        expected_files = {DOCS[key]["file"] for key in question["expected"] if DOCS[key]["file"] in CORPUS_NAMES}
        compare = client.post(f"/api/v2/public/knowledge/{kb_id}/search:compare", json={"query": question["query"], "top_k": 6, "result_view": "audit", "availability_mode": "allow_all"})
        hits = compare["formal_first"]["hits"]
        files_hit: list[str] = []
        for hit in hits:
            for ref in hit.get("source_refs") or []:
                files_hit.append(Path(ref).name)
            for summary in hit.get("evidence_summaries") or []:
                files_hit.append(Path(summary.get("source_ref", "")).name)
        matched = sorted(expected_files & set(files_hit))
        top = hits[0] if hits else None
        top_label = (top.get("title") or (top.get("text") or "")[:40]) if top else "—"
        if question["expected"]:
            scored += 1
            if matched:
                hits_on_expected += 1
            cell = f"✅ {', '.join(matched)}" if matched else f"❌ 期望 {', '.join(sorted(expected_files)) or '—'}"
        else:
            cell = f"ℹ️ 无金标；命中 {', '.join(sorted(set(files_hit))[:3]) or '∅'}"
        report.line(f"| {question['id']} | {question['kind']} | {len(hits)} | {cell} | {top_label} |")
    report.check("Q01–Q11 至少 9 题命中预期来源（检索层）", hits_on_expected >= 9, f"{hits_on_expected}/{scored}")
    logs = client.get(f"/api/v2/public/knowledge/{kb_id}/retrieval/logs", params={"limit": 5})
    trace = logs[0]["trace_json"] if logs else {}
    report.line(f"- 检索日志 {len(logs)} 条（最近一条 trace keys: {sorted(trace.keys())[:8]}）")

    # Consumer path: principal + grant + /api/v2/internal/search.
    report.section("消费方契约：Service Principal → Grant → /api/v2/internal/search")
    principal = client.post("/api/v2/public/service/principals", json={"service_id": "acceptance.chat." + uuid4().hex, "display_name": "Acceptance Chat", "identity_type": "api_key"})
    grant = client.post(f"/api/v2/public/knowledge/{kb_id}/grants", json={"service_principal_id": principal["principal"]["id"], "release_selection_mode": "latest_published", "default_result_mode": "referenced"})
    service_headers = {"X-Service-Api-Key": principal["api_key"]}
    service = client.request("POST", "/api/v2/internal/search", headers=service_headers, json={"kb_id": kb_id, "query": QUESTIONS[0]["query"], "top_k": 5}, expect=(200, 401, 403))
    ok = isinstance(service, dict) and "hits" in service
    report.check("消费方可用 API Key 经授权检索", ok, f"grant #{grant['id']} · hits={len(service['hits']) if ok else service}")

    # KB isolation.
    report.section("§6.6 知识库切换不串库")
    other = client.post("/api/v2/public/knowledge", json={"name": "Acceptance Empty KB", "description": ""})
    other_docs = client.get(f"/api/v2/public/knowledge/{other['id']}/documents")
    other_items = client.get(f"/api/v2/public/knowledge/{other['id']}/items")
    other_search = client.post(f"/api/v2/public/knowledge/{other['id']}/search:compare", json={"query": QUESTIONS[0]["query"], "top_k": 6, "result_view": "compact", "availability_mode": "allow_all"})
    isolated = not other_docs and not other_items and not other_search["formal_first"]["hits"]
    report.check("空知识库看不到另一个知识库的数据", isolated, f"docs={len(other_docs)} items={len(other_items)} hits={len(other_search['formal_first']['hits'])}")
    client.request("DELETE", f"/api/v2/public/knowledge/{other['id']}")
    client.request("PATCH", f"/api/v2/public/service/principals/{principal['principal']['id']}",
                   json={"principal_status": "revoked"})
    if not args.keep:
        client.post(f"/api/v2/public/knowledge/{kb_id}/warehouse/authorizations/{grant_id}:revoke")
        denied = client.post(f"/api/v2/public/knowledge/{kb_id}/tasks:importfrombindings",
                             json={"binding_ids": [binding["id"]]}, expect=403)
        if not denied.get("code"):
            raise RuntimeError("Expected a structured error after revocation")
        report.line("- 已撤销验收目录授权，再次导入返回 403。")
        client.request("DELETE", f"/api/v2/public/knowledge/{kb_id}")

    # Summary.
    passed = sum(1 for _, ok, _ in report.checks if ok)
    header = [
        "## 产品验收运行报告",
        "",
        f"- 时间：{time.strftime('%Y-%m-%d %H:%M:%S')} · 耗时 {time.time() - started:.1f}s",
        f"- 结果：**{passed}/{len(report.checks)} 项通过**",
        "",
        "| 检查 | 结果 | 说明 |",
        "| --- | --- | --- |",
    ] + [f"| {name} | {'✅' if ok else '❌'} | {detail} |" for name, ok, detail in report.checks]
    text = "\n".join(header + report.lines) + "\n"
    out = args.report
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"written: {out}")
    return 0 if passed == len(report.checks) else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="", help="run against a live server instead of in-process")
    parser.add_argument("--database-url", default=os.environ.get("TEST_DATABASE_URL", "postgresql://knowledge:knowledge@127.0.0.1:5432/knowledge_test?gssencmode=disable"))
    parser.add_argument("--report", type=Path, default=REPO_ROOT / ".eval" / "acceptance_report.md")
    parser.add_argument("--max-accept", type=int, default=200, help="maximum candidates accepted, 0 accepts all")
    parser.add_argument("--keep", action="store_true", help="keep the acceptance KB instead of deleting it")
    try:
        sys.exit(run(parser.parse_args()))
    finally:
        if _acceptance_config_tempdir is not None:
            _acceptance_config_tempdir.cleanup()


if __name__ == "__main__":
    main()
