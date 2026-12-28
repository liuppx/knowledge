import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, mockFetch, type Handler } from "../../test/mockFetch";
import { loginAs, renderRoutes } from "../../test/render";
import { SearchPage } from "./SearchPage";
import { collectSignals } from "./TraceView";

const routes = [{ path: "/knowledge/:kbId/search", element: <SearchPage /> }];

const RELEASE = { id: 3, kb_id: 7, version: "2026.10.01", status: "published", release_note: "", published_at: "2026-10-01T00:00:00", created_by: "0x", created_at: "", updated_at: "" };
const FORMAL_HIT = { result_kind: "formal", score: 0.9123, content_health_status: "healthy", source_health_summary: "healthy", source_refs: ["/apps/x/docs/cred.md"], knowledge_item_id: 5, knowledge_item_revision_id: 9, title: "读凭证用途", statement: "读凭证用于浏览与绑定。", item_type: "fact", evidence_summaries: [{ evidence_id: 12, evidence_type: "paragraph", text_excerpt: "读凭证用于浏览 warehouse 目录", content_health_status: "healthy", source_ref: "/apps/x/docs/cred.md" }], source_health_details: [], audit_info: { ranking_factors: { mode: "formal" } } };
const EVIDENCE_HIT = { result_kind: "evidence", score: 0.5, content_health_status: "stale", source_health_summary: "stale", source_refs: [], evidence_id: 12, evidence_type: "paragraph", text: "读凭证用于浏览 warehouse 目录。", evidence_summaries: [], source_health_details: [{ source_id: 3, asset_id: 4, asset_path: "/apps/x/docs/cred.md", availability_status: "changed" }], audit_info: {} };
const empty = (mode: string) => ({ kb_id: 7, mode, result_view: "audit", availability_mode: "allow_all", release: null, grant: null, hits: [] });

const base: Handler[] = [
  ({ path }) => (path === "/api/v2/public/knowledge/7/retrieval/logs" ? [{ id: 31, owner_wallet_address: "0x", kb_id: 7, query: "读凭证", query_mode: "search_lab_compare", release_id: 3, result_summary_json: { hits: 2 }, trace_json: { formal_first: { hybrid_enabled: true, vector_signal: "active", vector_widened: 2, rerank_enabled: true, rerank_signal: "degraded:TimeoutError" } }, created_at: "2026-10-01T01:00:00" }] : undefined),
  ({ path }) => (path === "/api/v2/public/knowledge/7/retrieval/logs/31" ? { id: 31, owner_wallet_address: "0x", kb_id: 7, query: "读凭证", query_mode: "search_lab_compare", release_id: 3, result_summary_json: { hits: 2 }, trace_json: { vector_signal: "active", vector_widened: 2, rerank_signal: "degraded:TimeoutError", rerank_count: 0 }, created_at: "2026-10-01T01:00:00" } : undefined),
  ({ path }) => (path === "/api/v2/public/knowledge/7/governance/sources" ? { kb_id: 7, status_counts: { assets_total: 4, stale: 1, evidence_total: 7 }, sources: [], assets: [{ asset_id: 4, source_id: 3, asset_path: "/apps/x/docs/cred.md", availability_status: "changed", evidence_count: 2 }] } : undefined),
];

describe("search lab", () => {
  afterEach(() => vi.restoreAllMocks());

  it("counts the default results once, opens both kinds of citations and compares without repeating the search", async () => {
    loginAs();
    const calls = mockFetch([
      ...base,
      ({ path }) => path === "/api/v2/public/knowledge/7/evidence/12" ? {
        id: 12, kb_id: 7, asset_id: 4, evidence_type: "paragraph", text: "核对用的完整原文", vector_status: "indexed",
        source_locator: { asset_path: "/apps/x/docs/cred.md", section_path: { h1: "使用说明", h2: "目录浏览" }, chunk_index: 0 },
      } : undefined,
      ({ path }) => path === "/api/v2/public/knowledge/8/retrieval/logs" ? [] : undefined,
      ({ path }) => path === "/api/v2/public/knowledge/8/governance/sources" ? { kb_id: 8, status_counts: {}, sources: [], assets: [] } : undefined,
      ({ path, method, body }) =>
        path === "/api/v2/public/knowledge/7/search:compare" && method === "POST"
          ? { kb_id: 7, query: (body as { query: string }).query, current_release: RELEASE, retrieval_log_id: 31, formal_only: { ...empty("formal_only"), hits: [FORMAL_HIT] }, evidence_only: { ...empty("evidence_only"), hits: [EVIDENCE_HIT] }, formal_first: { ...empty("formal_first"), hits: [FORMAL_HIT, EVIDENCE_HIT] } }
          : undefined,
    ]);
    const { router } = renderRoutes(routes, "/knowledge/7/search");
    const user = userEvent.setup();

    expect(calls).toHaveLength(0);
    await user.click(screen.getByText("检索选项"));
    expect(screen.getByRole("option", { name: "完整对比" })).toHaveValue("audit");
    await user.type(screen.getByLabelText("查询"), "读凭证");
    await user.selectOptions(screen.getByLabelText("可用性"), "healthy_only");
    await user.click(screen.getByRole("button", { name: "检索" }));

    await waitFor(() => expect(calls.find((call) => call.url === "/api/v2/public/knowledge/7/search:compare")?.body).toEqual({ query: "读凭证", top_k: 5, result_view: "audit", availability_mode: "healthy_only" }));
    expect(await screen.findByText("2026.10.01")).toBeInTheDocument();
    expect(screen.getByLabelText("最多返回条数")).toHaveValue(5);
    expect(screen.getByText("“读凭证” · 2 条结果")).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.queryByRole("heading", { name: "已发布知识" })).toBeNull();
    const original = screen.getByRole("button", { name: "查看原文" });
    await user.click(original);
    const dialog = within(await screen.findByRole("dialog", { name: "查看原文" }));
    expect(await dialog.findByText("核对用的完整原文")).toBeInTheDocument();
    expect(dialog.getByText("使用说明 / 目录浏览")).toBeInTheDocument();
    expect(dialog.getByText("第 1 个片段")).toBeInTheDocument();
    expect(dialog.getByRole("link", { name: "整理此文件的知识" })).toHaveAttribute("href", "/knowledge/7/production?tab=evidence&asset=4");
    expect(dialog.getByRole("link", { name: "打开片段详情" })).toHaveAttribute("href", "/knowledge/7/production?evidence=12");
    await user.keyboard("{Escape}");
    expect(original).toHaveFocus();
    expect(screen.getByLabelText("查询")).toHaveValue("读凭证");
    await user.click(screen.getByRole("button", { name: "查看原文 · cred.md" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("核对用的完整原文");
    await user.click(screen.getByRole("button", { name: "关闭" }));
    await user.click(screen.getByRole("button", { name: "对比三种检索方式" }));
    const formalFirst = screen.getByRole("heading", { name: "知识优先" }).closest("section")!;
    expect(within(formalFirst).getAllByRole("link", { name: "读凭证用途" })[0]).toHaveAttribute("href", "/knowledge/7/production?item=5");
    expect(within(formalFirst).getByText("2 条")).toBeInTheDocument();
    expect(within(formalFirst).getByRole("button", { name: "查看原文" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "已发布知识" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "资料片段" })).toBeInTheDocument();
    expect(within(formalFirst).getByText("已变更")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "返回检索结果" }));
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "查看原文" }));
    await act(async () => { await router.navigate("/knowledge/8/search"); });
    expect(screen.queryByRole("article")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByLabelText("查询")).toHaveValue("");
  });

  it("explains next steps when nothing is hit and the KB is unpublished", async () => {
    loginAs();
    mockFetch([...base, ({ path, method }) => (path === "/api/v2/public/knowledge/7/search:compare" && method === "POST" ? { kb_id: 7, query: "x", current_release: null, retrieval_log_id: null, formal_only: empty("formal_only"), evidence_only: empty("evidence_only"), formal_first: empty("formal_first") } : undefined)]);
    renderRoutes(routes, "/knowledge/7/search");
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("查询"), "x");
    await user.click(screen.getByRole("button", { name: "检索" }));

    expect(await screen.findByText("没有找到相关内容")).toBeInTheDocument();
    expect(screen.getByText(/无需发布/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "查看导入任务" })).toHaveAttribute("href", "/knowledge/7/assets?tab=tasks");
  });

  it("retries a failed original, labels historical content and clears previous hits on a failed query", async () => {
    loginAs();
    let attempts = 0;
    mockFetch([
      ({ path, body }) => {
        if (path.endsWith("/evidence/12")) return attempts++ === 0
          ? json({ code: "NOT_FOUND", message: "读取片段失败" }, 404)
          : { id: 12, kb_id: 7, asset_id: 4, evidence_type: "paragraph", text: "历史内容", vector_status: "superseded" };
        if (!path.endsWith("/search:compare")) return;
        const query = (body as { query: string }).query;
        return query === "x"
          ? { query, formal_first: { ...empty("formal_first"), hits: [EVIDENCE_HIT] } }
          : json({ code: "UNAVAILABLE", message: "检索服务暂不可用" }, 503);
      },
    ]);
    renderRoutes(routes, "/knowledge/7/search");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("查询"), "x{Enter}");
    await user.click(await screen.findByRole("button", { name: "查看原文" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("读取片段失败");
    await user.click(screen.getByRole("button", { name: "重试" }));
    expect(await screen.findByText("历史内容")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("历史片段");
    expect(screen.queryByRole("link", { name: "整理此文件的知识" })).toBeNull();
    await user.keyboard("{Escape}");
    await user.type(screen.getByLabelText("查询"), "y{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("检索服务暂不可用");
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("shows retrieval logs with hybrid/rerank signals and source health", async () => {
    loginAs();
    mockFetch(base);
    renderRoutes(routes, "/knowledge/7/search");
    const user = userEvent.setup();

    await user.click(screen.getByText("检索日志与来源健康"));
    expect(await screen.findByText("资料片段 7")).toBeInTheDocument();
    expect(await screen.findByText("降级")).toBeInTheDocument(); // worst signal of the log row
    expect(screen.getByText("/apps/x/docs/cred.md", { selector: ".mono" })).toBeInTheDocument();
    await user.click(screen.getByText("读凭证", { selector: ".ellipsis" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("向量补召 2 条");
    expect(dialog).toHaveTextContent("降级：TimeoutError");
  });

  it("collects signals from flat and nested traces", () => {
    expect(collectSignals({ vector_signal: "active", rerank_signal: "mock_skipped" }).map((signal) => signal.value)).toEqual(["active", "mock_skipped"]);
    expect(collectSignals({ formal: { hybrid_enabled: false }, evidence: { vector_signal: "active_no_index" } }).map((signal) => `${signal.label}=${signal.value}`)).toEqual(["formal · 混合检索=disabled", "evidence · 混合检索=active_no_index"]);
    expect(collectSignals(null)).toEqual([]);
  });
});
