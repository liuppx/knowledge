import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { KB, json, mockFetch, type Handler } from "../../test/mockFetch";
import { loginAs, renderRoutes } from "../../test/render";
import { WarehouseAuthorizationCallbackPage } from "./WarehouseAuthorizationCallbackPage";
import { WarehousePage } from "./WarehousePage";

const routes = [{ path: "/warehouse", element: <WarehousePage /> }];
const writable = { id: "wauth_write", status: "active", scopes: ["asset:read", "asset:write"], path_prefixes: ["/personal/docs"] };
const base = "/api/v2/public/knowledge/7/warehouse/authorizations/wauth_write";

function handlers(overrides: Handler[] = []): Handler[] {
  return [
    ...overrides,
    ({ path }) => path === "/api/v2/public/knowledge" ? [KB(7)] : undefined,
    ({ path, method }) => path.endsWith("/warehouse/authorizations") && method === "GET" ? { items: [] } : undefined,
    ({ path, method }) => path.endsWith("/bindings") && method === "GET" ? [] : undefined,
  ];
}

describe("warehouse workbench", () => {
  afterEach(() => vi.restoreAllMocks());

  it("returns an analysis connection to its knowledge base and forgets the navigation hint", async () => {
    loginAs();
    const key = "knowledge:warehouse-return:wauth_write";
    sessionStorage.setItem(key, "analysis");
    window.history.replaceState(null, "", "/warehouse/authorize/callback#state=sample&code=example");
    const calls = mockFetch([
      ({ path }) => path.endsWith("/authorizations:complete") ? { ...writable, knowledge_base_id: 7 } : undefined,
    ]);
    const { router } = renderRoutes([
      { path: "/warehouse/authorize/callback", element: <WarehouseAuthorizationCallbackPage /> },
      { path: "/runs", element: <span>分析页面</span> },
    ], "/warehouse/authorize/callback");
    await screen.findByText("分析页面");
    expect(router.state.location).toMatchObject({ search: "?kb=7", state: { warehouseAuthorizationId: writable.id } });
    expect(calls).toHaveLength(1);
    expect(window.location.hash).toBe("");
    expect(sessionStorage.getItem(key)).toBeNull();
    window.history.replaceState(null, "", "/");
  });

  it("uploads only to the selected writable directory and refreshes its entries", async () => {
    loginAs();
    const calls = mockFetch(handlers([
      ({ path }) => path.endsWith("/authorizations") ? { items: [writable] } : undefined,
      ({ path, url }) => path === base + "/entries" ? { entries: url.includes("nested") ? [] : [
        { path: "/personal/docs/nested", name: "nested", entry_type: "directory" },
      ] } : undefined,
      ({ path }) => path === base + "/files" ? { warehouse_path: "/personal/docs/nested/demo.md" } : undefined,
    ]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "浏览与上传" }));
    expect(screen.queryByRole("button", { name: /上一级/ })).toBeNull();
    await user.click(await screen.findByText("nested"));
    await screen.findByText("空目录");
    await user.upload(screen.getByLabelText("选择文件"), new File(["abc"], "demo.md", { type: "text/markdown" }));
    await user.click(screen.getByRole("button", { name: "上传 1 个文件" }));
    await screen.findAllByText(/已上传 1 个文件/);
    const body = calls.find((call) => call.url === base + "/files")!.body as FormData;
    expect(body.get("target_dir")).toBe("/personal/docs/nested");
    expect((body.get("file") as File).name).toBe("demo.md");
    expect(calls.filter((c) => c.url.includes("nested"))).toHaveLength(2);
    expect(calls.some((c) => c.url.includes("/credentials"))).toBe(false);
  });

  it("browses and previews a read-only grant without offering uploads or account credentials", async () => {
    loginAs();
    mockFetch(handlers([
      ({ path }) => path.endsWith("/authorizations") ? { items: [{ ...writable, scopes: ["asset:read"] }] } : undefined,
      ({ path }) => path === base + "/entries" ? { entries: [
        { path: "/personal/docs/file.md", name: "file.md", entry_type: "file" },
      ] } : undefined,
      ({ path }) => path === base + "/preview" ? { preview: "知识库预览" } : undefined,
    ]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "浏览文件" }));
    await user.click(await screen.findByText("file.md"));
    await screen.findByText("知识库预览");
    expect(screen.queryByLabelText("选择文件")).toBeNull();
    expect(screen.queryByText(/高级工具|存储设置|凭证/)).toBeNull();
  });

  it("asks for write permission only after an explicit action", async () => {
    loginAs();
    const calls = mockFetch(handlers([
      ({ method }) => method === "POST" ? json({ message: "请重试" }, 503) : undefined,
    ]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "需要上传文件或分析表格？" }));
    expect(calls.every((call) => call.method === "GET")).toBe(true);
    await user.click(screen.getByRole("button", { name: "连接读写目录" }));
    await screen.findByText("请重试");
    expect(calls.filter((call) => call.method === "POST").map((call) => call.body)).toEqual([
      { scopes: ["asset:read", "asset:write"], expires_in: 2592000 },
    ]);
  });

  it("guides a first-time user to create a knowledge base without fetching account credentials", async () => {
    loginAs();
    const calls = mockFetch(handlers([({ path }) => path === "/api/v2/public/knowledge" ? [] : undefined]));
    renderRoutes(routes, "/warehouse");
    expect(await screen.findByRole("link", { name: "创建知识库" })).toHaveAttribute("href", "/knowledge");
    expect(calls.map((call) => call.url)).toEqual(["/api/v2/public/knowledge"]);
    expect(screen.queryByText(/凭证未就绪|一键初始化|用钱包签名并创建凭证/)).toBeNull();
  });

  it("only requests directory reads for the selected knowledge base and reuses the retry key", async () => {
    loginAs();
    const calls = mockFetch(handlers([
      ({ path }) => path === "/api/v2/public/knowledge" ? [KB(7), KB(8)] : undefined,
      ({ method }) => method === "POST" ? json({ message: "无法打开 Warehouse" }, 503) : undefined,
    ]));
    renderRoutes(routes, "/warehouse?kb=999");
    const user = userEvent.setup();
    const select = await screen.findByLabelText("目标知识库");
    expect(select).toHaveValue("");
    expect(calls).toHaveLength(1);
    await user.selectOptions(select, "8");
    const button = await screen.findByRole("button", { name: "连接 Warehouse 目录" });
    await user.click(button);
    await screen.findByText("无法打开 Warehouse");
    await user.click(button);
    const posts = calls.filter((call) => call.method === "POST");
    expect(posts).toHaveLength(2);
    expect(posts[0]).toMatchObject({ url: "/api/v2/public/knowledge/8/warehouse/authorizations", body: { scopes: ["asset:read"] } });
    const keys = vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method === "POST")
      .map(([, options]) => new Headers(options?.headers).get("Idempotency-Key"));
    expect(keys[0]).toBeTruthy();
    expect(keys[0]).toBe(keys[1]);
    expect(calls.every((call) => call.url.startsWith("/api/v2/public/knowledge"))).toBe(true);
  });

  it("binds once and imports just the chosen directory, then opens the created task", async () => {
    loginAs();
    const calls = mockFetch(handlers([
      ({ path, url }) => path.endsWith("/warehouse/authorizations") ? (url.includes("page_token=next") ?
        { items: [{ id: "wauth_read", status: "active", scopes: ["asset:read"], path_prefixes: ["/personal/guides"] }] } :
        { items: [{ id: "wauth_old", status: "expired" }], next_page_token: "next" }) : undefined,
      ({ path, method, body }) => path.endsWith("/bindings") && method === "POST" ? { ...body as object, id: 43, enabled: true } : undefined,
      ({ path }) => path.endsWith("/tasks:importfrombindings") ? { id: 96, kb_id: 7 } : undefined,
    ]));
    const { router } = renderRoutes([...routes, { path: "/knowledge/:kbId/assets", element: <span>任务详情</span> }], "/warehouse");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "绑定并导入" }));
    await screen.findByText("任务详情");
    expect(router.state.location).toMatchObject({ pathname: "/knowledge/7/assets", search: "?task=96" });
    expect(calls.filter((call) => call.method === "POST").map((call) => call.body)).toEqual([
      { source_path: "/personal/guides", scope_type: "auto", warehouse_authorization_id: "wauth_read" },
      { binding_ids: [43] },
    ]);
  });

  it("preserves the binding if task creation fails and retries without reauthorizing", async () => {
    loginAs();
    const bound = { id: 9, enabled: true, source_path: "/personal/notes", warehouse_authorization_id: "wauth_notes" };
    let saved = false;
    const calls = mockFetch(handlers([
      ({ path }) => path.endsWith("/warehouse/authorizations") ? { items: [
        { id: "wauth_notes", status: "active", scopes: ["asset:read"], path_prefixes: [bound.source_path] },
      ] } : undefined,
      ({ path, method }) => {
        if (!path.endsWith("/bindings")) return undefined;
        if (method === "GET") return saved ? [bound] : [];
        saved = true;
        return bound;
      },
      ({ path }) => path.endsWith(":importfrombindings") ? json({ message: "请稍后重试" }, 503) : undefined,
    ]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "绑定并导入" }));
    expect(await screen.findByText(/路径已绑定/)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "导入" }));
    await waitFor(() => expect(calls.filter((call) => call.method === "POST").map((call) => call.url.split("/").pop()))
      .toEqual(["bindings", "tasks:importfrombindings", "tasks:importfrombindings"]));
  });

  it("asks before revoking all directories of a grant and never offers import during revocation", async () => {
    loginAs();
    const calls = mockFetch(handlers([
      ({ path }) => path.endsWith("/warehouse/authorizations") ? { items: [
        { id: "wauth_retry", status: "revocation_pending", scopes: ["asset:read"], path_prefixes: ["/personal/docs", "/personal/books"] },
      ] } : undefined,
      ({ path }) => path.endsWith(":revoke") ? { status: "revoked" } : undefined,
    ]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "重试撤销" }));
    const confirm = screen.getByRole("alertdialog");
    expect(confirm).toHaveTextContent("/personal/docs、/personal/books");
    expect(screen.queryByRole("button", { name: "绑定并导入" })).toBeNull();
    expect(calls.some((call) => call.method === "POST")).toBe(false);
    await user.click(within(confirm).getByRole("button", { name: "撤销授权" }));
    await waitFor(() => expect(calls.some((call) => call.url.endsWith("/wauth_retry:revoke"))).toBe(true));
  });
});
