import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { loginWithWalletIdentity } from "@yeying-community/web3-bs";
import { KB, json, mockFetch, type Handler } from "../../test/mockFetch";
import { loginAs, renderRoutes } from "../../test/render";
import { WarehousePage } from "./WarehousePage";

vi.mock("@yeying-community/web3-bs", () => ({
  getProvider: vi.fn(async () => ({})),
  loginWithWalletIdentity: vi.fn(async () => ({ walletAddress: "0x1234567890abcdef1234", token: "fixture", response: {} })),
}));

const routes = [{ path: "/warehouse", element: <WarehousePage /> }];
const WRITE = { id: 9, credential_kind: "read_write", key_id: "AKWRITE", key_secret_masked: "***", root_path: "/apps/x", status: "active", created_at: "", updated_at: "" };

function handlers(overrides: Handler[] = []): Handler[] {
  return [
    ...overrides,
    ({ path }) => path === "/api/v2/public/knowledge" ? [KB(7)] : undefined,
    ({ path, method }) => path.endsWith("/warehouse/authorizations") && method === "GET" ? { items: [] } : undefined,
    ({ path, method }) => path.endsWith("/bindings") && method === "GET" ? [] : undefined,
    ({ path }) => (path === "/api/v2/public/warehouse/status" ? { wallet_address: "0x", credentials_ready: true, read_credentials_count: 0, write_credential_id: 9, write_credential_status: "active", write_root_path: "/apps/x", current_app_id: "x", current_app_root: "/apps/x", current_app_upload_dir: "/apps/x/uploads" } : undefined),
    ({ path, method }) => (path === "/api/v2/public/warehouse/credentials/read" && method === "GET" ? [] : undefined),
    ({ path, method }) => (path === "/api/v2/public/warehouse/credentials/write" && method === "GET" ? { configured: true, credential: WRITE } : undefined),
    ({ path }) => (path === "/api/v2/public/warehouse/uploads" ? [] : undefined),
    ({ path }) => (path === "/api/v2/public/warehouse/browse" ? { wallet_address: "0x", path: "/apps/x", entries: [{ path: "/apps/x/docs", name: "docs", entry_type: "directory", size: 0 }] } : undefined),
  ];
}

describe("warehouse workbench", () => {
  afterEach(() => vi.restoreAllMocks());

  it("adds a read credential", async () => {
    loginAs();
    const calls = mockFetch(handlers([({ path, method, body }) => (path === "/api/v2/public/warehouse/credentials/read" && method === "POST" ? { ...WRITE, id: 4, credential_kind: "read", key_id: (body as { key_id: string }).key_id } : undefined)]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "高级工具" }));
    expect(await screen.findByText("docs")).toBeInTheDocument(); // status resolved → default root path is /apps/x
    await user.click(screen.getByRole("button", { name: "存储设置" }));
    const form = screen.getByRole("form", { name: "新增读凭证" });
    await user.type(within(form).getByLabelText("新增读凭证 Access Key ID"), "AKREAD");
    await user.type(within(form).getByLabelText("新增读凭证 Secret"), "s3cret");
    await user.click(within(form).getByRole("button", { name: "添加读凭证" }));

    await waitFor(() => expect(calls.find((call) => call.method === "POST" && call.url === "/api/v2/public/warehouse/credentials/read")?.body).toEqual({ key_id: "AKREAD", key_secret: "s3cret", root_path: "/apps/x" }));
  });

  it("uploads files as multipart to the chosen target directory", async () => {
    loginAs();
    const calls = mockFetch(handlers([({ path, method }) => (path === "/api/v2/public/warehouse:upload" && method === "POST" ? { warehouse_path: "/apps/x/uploads/demo.md", file_name: "demo.md", size: 3, uploaded_at: "2026-01-01T00:00:00" } : undefined)]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "高级工具" }));
    expect(await screen.findByText("docs")).toBeInTheDocument(); // status + credentials resolved
    const input = screen.getByLabelText("选择文件") as HTMLInputElement;
    await waitFor(() => expect(input).toBeEnabled());
    await user.upload(input, new File(["abc"], "demo.md", { type: "text/markdown" }));
    await user.click(screen.getByRole("button", { name: /上传 1 个文件/ }));

    await waitFor(() => expect(calls.some((call) => call.url === "/api/v2/public/warehouse:upload")).toBe(true));
    const body = calls.find((call) => call.url === "/api/v2/public/warehouse:upload")!.body as FormData;
    expect(body).toBeInstanceOf(FormData);
    expect(body.get("target_dir")).toBe("/apps/x/uploads");
    expect((body.get("file") as File).name).toBe("demo.md");
    // Both the inline batch summary and the toast report the result.
    expect(await screen.findAllByText(/已上传 1 个文件/)).toHaveLength(2);
  });

  it("deletes the write credential after confirmation and browses the app root", async () => {
    loginAs();
    const calls = mockFetch(handlers([({ path, method }) => (path === "/api/v2/public/warehouse/credentials/write" && method === "DELETE" ? { ok: true } : undefined)]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "高级工具" }));
    expect(await screen.findByText("docs")).toBeInTheDocument(); // browser used the write credential
    await user.click(screen.getByRole("button", { name: "存储设置" }));
    await user.click(await screen.findByRole("button", { name: "删除" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "删除" }));
    await waitFor(() => expect(calls.some((call) => call.method === "DELETE" && call.url === "/api/v2/public/warehouse/credentials/write")).toBe(true));
  });

  it("uses Warehouse's own login API only when connecting the separate analysis tool", async () => {
    loginAs();
    const calls = mockFetch(handlers([
      ({ path }) => path.endsWith("/warehouse/status") ? { warehouse_base_url: "https://warehouse.example" } : undefined,
      ({ path }) => path.endsWith("/tool/credentials") ? null : undefined,
      ({ path }) => path.endsWith("/tool/credentials:connect") ? { status: "active" } : undefined,
    ]));
    renderRoutes(routes, "/warehouse");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "高级工具" }));
    await user.click(await screen.findByRole("button", { name: "分析运行" }));
    expect(loginWithWalletIdentity).not.toHaveBeenCalled();
    await user.click(await screen.findByRole("button", { name: "连接 Warehouse Tool" }));
    expect(loginWithWalletIdentity).toHaveBeenCalledWith(expect.objectContaining({
      baseUrl: "https://warehouse.example/api/v1/public/auth", storeToken: false,
    }));
    await waitFor(() => expect(calls.some((call) => call.url.endsWith("/tool/credentials:connect"))).toBe(true));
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
