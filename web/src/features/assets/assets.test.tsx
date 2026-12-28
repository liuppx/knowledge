import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, mockFetch } from "../../test/mockFetch";
import { loginAs, renderRoutes } from "../../test/render";
import { AssetsPage } from "./AssetsPage";

const routes = [{ path: "/knowledge/:kbId/assets", element: <AssetsPage /> }];

const TASK = (id: number, status: string, extra: Record<string, unknown> = {}) => ({
  id,
  owner_wallet_address: "0x",
  kb_id: 7,
  task_type: "import",
  status,
  source_paths: ["/apps/x/uploads/a.md"],
  stats_json: {},
  error_message: status === "failed" ? "boom" : "",
  created_at: "2026-01-02T00:00:00",
  started_at: null,
  finished_at: null,
  queue_state: null,
  queue_position: status === "pending" ? 2 : null,
  current_running_task_id: null,
  current_running_task_type: null,
  cancelable: status === "pending" || status === "running",
  claimed_by: null,
  heartbeat_at: null,
  last_stage: status === "running" ? "parsing" : null,
  wait_duration_ms: null,
  run_duration_ms: null,
  ...extra,
});

describe("assets workbench", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists tasks with queue descriptions, polls while active and retries failed ones", async () => {
    loginAs();
    const calls = mockFetch([
      ({ path, method }) => (path === "/api/v2/public/tasks" && method === "GET" ? [TASK(1, "pending"), TASK(2, "failed"), { ...TASK(3, "succeeded"), kb_id: 9 }] : undefined),
      ({ path, method }) => (path === "/api/v2/public/tasks/2:retry" && method === "POST" ? TASK(2, "pending") : undefined),
    ]);
    renderRoutes(routes, "/knowledge/7/assets?tab=tasks");
    const user = userEvent.setup();

    expect(await screen.findByText("排队中 · 第 2 位")).toBeInTheDocument();
    expect(screen.getByText("有任务进行中，每 3 秒刷新")).toBeInTheDocument();
    // Task 3 belongs to another KB and must not leak into this one.
    expect(screen.queryByText("3", { selector: "td" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "重试任务 2" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url === "/api/v2/public/tasks/2:retry")).toBe(true));
  });

  it("opens search for a completed import with searchable excerpts", async () => {
    loginAs();
    mockFetch([
      ({ path }) => path === "/api/v2/public/tasks" ? [TASK(12, "succeeded", { stats_json: { searchable_evidence_count: 7 } })] : undefined,
      ({ path }) => path.endsWith("/tasks/12/items") ? [] : undefined,
    ]);
    renderRoutes(routes, "/knowledge/7/assets?task=12");
    expect(await screen.findByText("已有资料可检索")).toBeInTheDocument();
    expect(screen.getByText("已生成 7 条资料片段")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "立即检索" })).toHaveAttribute("href", "/knowledge/7/search");
  });

  it("only offers immediate search on a binding with evidence", async () => {
    loginAs();
    mockFetch([
      ({ path }) => path.endsWith("/warehouse/authorizations") ? { items: [] } : undefined,
      ({ path }) => path.endsWith("/bindings") ? [0, 1].map((count) => ({
        id: count + 1, kb_id: 7, source_path: `/personal/docs${count}`, scope_type: "directory",
        enabled: true, document_count: 1, searchable_document_count: count, sync_status: count ? "indexed" : "pending_sync",
      })) : undefined,
    ]);
    renderRoutes(routes, "/knowledge/7/assets");
    expect(await screen.findByRole("link", { name: "立即检索" })).toHaveAttribute("href", "/knowledge/7/search");
    expect(screen.getByRole("button", { name: "更新导入" })).toBeDisabled();
  });

  it("routes imports to authorized bindings without asking for credentials", async () => {
    loginAs();
    const calls = mockFetch([({ path }) => path === "/api/v2/public/tasks" ? [] : undefined]);
    renderRoutes(routes, "/knowledge/7/assets?tab=tasks");
    expect(await screen.findByRole("link", { name: "从已授权目录导入" })).toHaveAttribute("href", "/knowledge/7/assets?tab=bindings");
    expect(screen.queryByLabelText("凭证")).toBeNull();
    expect(calls.some((item) => item.url.includes("/credentials"))).toBe(false);
  });

  it("binds a selected directory to the correct multi-space authorization", async () => {
    loginAs();
    const scope = {
      id: "wauth_multi", status: "active", path_prefixes: ["/personal/docs", "/apps/demo/docs", "/services/demo/docs"],
      scopes: ["asset:read"], expires_at: "2027-02-01T00:00:00Z",
    };
    const calls = mockFetch([
      ({ path }) => path === "/api/v2/public/knowledge/7/warehouse/authorizations" ? { items: [scope], next_page_token: null } : undefined,
      ({ path, method, body }) => path === "/api/v2/public/knowledge/7/bindings" ? (method === "GET" ? [] : body) : undefined,
    ]);
    renderRoutes(routes, "/knowledge/7/assets");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "/services/demo/docs" }));
    await user.click(screen.getByRole("button", { name: "指定子目录或文件" }));
    expect(screen.getByLabelText("要绑定的路径")).toHaveValue("/services/demo/docs");
    await user.click(screen.getByRole("button", { name: "仅绑定" }));
    await waitFor(() => expect(calls.find((call) => call.method === "POST" && call.url.endsWith("/bindings"))?.body).toEqual({
      source_path: "/services/demo/docs", scope_type: "auto", warehouse_authorization_id: "wauth_multi",
    }));
  });

  it("adds a Warehouse source using its directory grant and never falls back to manual credentials", async () => {
    loginAs();
    const calls = mockFetch([
      ({ path }) => path.endsWith("/warehouse/authorizations") ? { items: [
        { id: "wa_read", status: "active", scopes: ["asset:read"], path_prefixes: ["/personal/docs"] },
        { id: "wa_old", status: "revoked", scopes: ["asset:read"], path_prefixes: ["/personal/archive"] },
      ] } : undefined,
      ({ path, method, body }) => path.endsWith("/sources") ? (method === "GET" ? [] : body) : undefined,
    ]);
    renderRoutes(routes, "/knowledge/7/assets?tab=sources");
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("授权目录"), "/personal/docs");
    expect(screen.queryByText("/personal/archive")).toBeNull();
    const input = screen.getByLabelText("来源路径");
    expect(input).toHaveValue("/personal/docs");
    await user.type(input, "-old");
    const submit = within(screen.getByRole("form", { name: "添加来源" })).getByRole("button", { name: "添加" });
    expect(submit).toBeDisabled();
    await user.clear(input);
    await user.type(input, "/personal/docs/guides");
    await user.click(submit);
    await waitFor(() => expect(calls.find((call) => call.method === "POST")?.body).toMatchObject({
      source_path: "/personal/docs/guides", warehouse_authorization_id: "wa_read",
    }));
  });

  it("asks for reconnection on unscoped bindings and still allows disabling and removal", async () => {
    loginAs();
    const calls = mockFetch([
      ({ path }) => path.endsWith("/warehouse/authorizations") ? { items: [], next_page_token: null } : undefined,
      ({ path, method }) =>
        path === "/api/v2/public/knowledge/7/bindings" && method === "GET"
          ? [{ id: 5, kb_id: 7, source_type: "warehouse", source_path: "/apps/x/docs", scope_type: "directory", warehouse_authorization_id: null, enabled: true, sync_status: "synced", document_count: 2, chunk_count: 9, active_task_count: 0 }]
          : undefined,
      ({ path, method, body }) => (path === "/api/v2/public/knowledge/7/bindings/5" && method === "PATCH" ? { id: 5, kb_id: 7, source_type: "warehouse", source_path: "/apps/x/docs", scope_type: "directory", enabled: (body as { enabled: boolean }).enabled, sync_status: "synced", document_count: 2, chunk_count: 9, active_task_count: 0 } : undefined),
      ({ path, method }) => (path === "/api/v2/public/knowledge/7/bindings/5" && method === "DELETE" ? { ok: true } : undefined),
      ({ path, method }) => (path === "/api/v2/public/tasks" && method === "GET" ? [] : undefined),
    ]);
    renderRoutes(routes, "/knowledge/7/assets");
    const user = userEvent.setup();

    expect(await screen.findByText("请重新连接目录")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "导入" })).toBeDisabled();
    await user.click(await screen.findByRole("button", { name: "管理 /apps/x/docs" }));
    expect(screen.getByRole("button", { name: "重建索引" })).toBeDisabled();
    await user.click(await screen.findByLabelText("启用 /apps/x/docs"));
    await waitFor(() => expect(calls.find((call) => call.method === "PATCH")?.body).toEqual({ enabled: false }));

    await user.click(screen.getByRole("button", { name: "解绑 /apps/x/docs" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "解绑" }));
    await waitFor(() => expect(calls.some((call) => call.method === "DELETE" && call.url === "/api/v2/public/knowledge/7/bindings/5")).toBe(true));
  });

  it("shows documents with processing status and deletes an index after confirmation", async () => {
    loginAs();
    const calls = mockFetch([
      ({ path, method }) =>
        path === "/api/v2/public/knowledge/7/documents" && method === "GET"
          ? [{ id: 21, source_path: "/apps/x/uploads/a.md", source_file_name: "a.md", file_type: "markdown", source_kind: "warehouse", parse_status: "parsed", chunk_count: 4, last_indexed_at: "2026-01-02T00:00:00" }]
          : undefined,
      ({ path, method }) => (path === "/api/v2/public/knowledge/7/documents/21" && method === "DELETE" ? json({ ok: true }) : undefined),
      ({ path, method }) => (path === "/api/v2/public/tasks" && method === "GET" ? [] : undefined),
    ]);
    renderRoutes(routes, "/knowledge/7/assets?tab=documents");
    const user = userEvent.setup();

    expect(await screen.findByRole("columnheader", { name: "文本块" })).toBeInTheDocument();
    expect(await screen.findByText("a.md")).toBeInTheDocument();
    expect(screen.getByText("Markdown 文档")).toBeInTheDocument();
    expect(screen.getByText("Warehouse")).toBeInTheDocument();
    expect(screen.getByText("4", { selector: "td" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "删除 a.md" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "删除索引" }));
    await waitFor(() => expect(calls.some((call) => call.method === "DELETE" && call.url === "/api/v2/public/knowledge/7/documents/21")).toBe(true));
  });
});
