import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { readLastKbId, rememberKbId } from "../../app/lastKb";
import { KB, WORKBENCH, json, mockFetch } from "../../test/mockFetch";
import { loginAs, renderRoutes } from "../../test/render";
import { KbIndexPage } from "./KbIndexPage";
import { OverviewPage } from "./OverviewPage";

const routes = [
  { path: "/knowledge", element: <KbIndexPage /> },
  { path: "/knowledge/:kbId/overview", element: <OverviewPage /> },
];

describe("knowledge base management", () => {
  afterEach(() => vi.restoreAllMocks());

  it("edits a KB from the list and sends the retrieval config", async () => {
    loginAs();
    const calls = mockFetch([
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [KB(7, "Handbook")] : undefined),
      ({ method, path, body }) => (method === "PATCH" && path === "/api/v2/public/knowledge/7" ? { ...KB(7), ...(body as object) } : undefined),
    ]);
    renderRoutes(routes, "/knowledge");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "编辑 Handbook" }));
    const form = screen.getByRole("form", { name: "知识库设置" });
    expect(form).toHaveTextContent("每段文本长度");
    expect(form).toHaveTextContent("相邻段落重复长度");
    expect(form).toHaveTextContent("最多返回结果");
    expect(form).toHaveTextContent("记忆参考条数");
    expect(form).toHaveTextContent("向量模型");
    const nameInput = within(form).getByDisplayValue("Handbook");
    await user.clear(nameInput);
    await user.type(nameInput, "Handbook v2");
    await user.click(within(form).getByRole("button", { name: "保存" }));

    await waitFor(() => expect(calls.some((call) => call.method === "PATCH")).toBe(true));
    const patch = calls.find((call) => call.method === "PATCH")!;
    expect(patch.body).toMatchObject({ name: "Handbook v2", retrieval_config: { chunk_size: 800, retrieval_top_k: 6 } });
    expect(await screen.findByText("知识库设置已保存")).toBeInTheDocument();
  });

  it("deletes a KB after confirmation and forgets it as the last KB", async () => {
    loginAs();
    rememberKbId(7);
    const calls = mockFetch([
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [KB(7, "Handbook")] : undefined),
      ({ method, path }) => (method === "DELETE" && path === "/api/v2/public/knowledge/7" ? { ok: true } : undefined),
    ]);
    renderRoutes(routes, "/knowledge");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "删除 Handbook" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("不可恢复");
    await user.click(screen.getByRole("button", { name: "删除" }));

    await waitFor(() => expect(calls.some((call) => call.method === "DELETE" && call.url === "/api/v2/public/knowledge/7")).toBe(true));
    expect(readLastKbId()).toBeNull();
  });

  it("guides a new KB to import an authorized directory", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v2/public/knowledge/7" ? KB(7, "Handbook") : undefined),
      ({ path }) => (path === "/api/v2/public/knowledge/7/workbench" ? WORKBENCH(7, { kb_name: "Handbook" }) : undefined),
      ({ path }) => (path === "/api/v2/public/knowledge/7/releases/current" ? json({ detail: "no release" }, 404) : undefined),
    ]);
    renderRoutes(routes, "/knowledge/7/overview");

    expect(await screen.findByRole("heading", { level: 1, name: "Handbook" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "导入资料" })).toHaveAttribute("href", "/knowledge/7/assets?tab=bindings");
    expect(screen.queryByRole("link", { name: "发布第一个版本" })).not.toBeInTheDocument();
  });

  it.each([
    ["has_enabled_sources", "扫描资料来源", "assets?tab=sources"],
    ["has_scanned_assets", "整理资料片段", "production?tab=evidence"],
    ["has_evidence", "立即检索", "search"],
    ["has_pending_candidates", "审核候选知识", "production?tab=candidates"],
    ["has_publishable_content", "发布第一个版本", "release"],
  ])("links to the next action for %s", async (flag, action, path) => {
    loginAs();
    const workbench = WORKBENCH(7);
    mockFetch([
      ({ path }) => (path === "/api/v2/public/knowledge/7" ? KB(7) : undefined),
      ({ path }) => (path === "/api/v2/public/knowledge/7/workbench" ? { ...workbench, workflow: { ...workbench.workflow, [flag]: true } } : undefined),
      ({ path }) => (path === "/api/v2/public/knowledge/7/releases/current" ? json({ detail: "no release" }, 404) : undefined),
    ]);
    renderRoutes(routes, "/knowledge/7/overview");
    expect(await screen.findByRole("link", { name: action })).toHaveAttribute("href", `/knowledge/7/${path}`);
  });

  it("renders release version, bindings and recent tasks on the overview", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v2/public/knowledge/7" ? KB(7) : undefined),
      ({ path }) =>
        path === "/api/v2/public/knowledge/7/workbench"
          ? WORKBENCH(7, {
              bindings: [{ id: 1, kb_id: 7, source_type: "warehouse", source_path: "/apps/x/docs", scope_type: "directory", enabled: true, sync_status: "synced", document_count: 11, chunk_count: 40, active_task_count: 0 }],
              recent_tasks: [{ id: 42, task_type: "import", status: "succeeded", source_paths: ["/apps/x/docs"], created_at: "2026-01-02T00:00:00", finished_at: "2026-01-02T00:01:00" }],
            })
          : undefined,
      ({ path }) =>
        path === "/api/v2/public/knowledge/7/releases/current"
          ? { release: { id: 3, kb_id: 7, version: "2026.10.01", status: "published", release_note: "first", published_at: "2026-10-01T00:00:00", created_by: "0x", supersedes_release_id: null, created_at: "", updated_at: "" }, items: [{ id: 1, release_id: 3, knowledge_item_id: 5, knowledge_item_revision_id: 9, item_version_hash: "h", content_health_status: "healthy" }] }
          : undefined,
    ]);
    renderRoutes(routes, "/knowledge/7/overview");

    expect(await screen.findByText("2026.10.01")).toBeInTheDocument();
    expect(screen.getByText("文本块")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "检索已发布的知识" })).toHaveAttribute("href", "/knowledge/7/search");
    expect(screen.getByText("/apps/x/docs", { selector: ".mono" })).toBeInTheDocument();
    expect(screen.getByText("import")).toBeInTheDocument();
    expect(screen.getByText("成功")).toBeInTheDocument();
  });
});
