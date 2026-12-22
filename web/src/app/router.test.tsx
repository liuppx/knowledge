import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { KB, WORKBENCH, json, mockFetch } from "../test/mockFetch";
import { loginAs, renderRoutes } from "../test/render";
import { rememberKbId } from "./lastKb";
import { routes } from "./router";

function mockApi() {
  return mockFetch([
    ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [KB(7, "Handbook"), KB(9, "Second")] : undefined),
    ({ path }) => (path === "/api/v2/public/knowledge/7" ? KB(7, "Handbook") : undefined),
    ({ path }) => (path === "/api/v2/public/knowledge/7/workbench" ? WORKBENCH(7, { kb_name: "Handbook" }) : undefined),
    ({ path }) => (path === "/api/v2/public/knowledge/7/releases/current" ? json({ detail: "none" }, 404) : undefined),
    ({ method }) => (method === "GET" ? [] : undefined),
  ]);
}

describe("app routing", () => {
  afterEach(() => vi.restoreAllMocks());

  it("redirects anonymous users to /login", async () => {
    mockApi();
    const { router } = renderRoutes(routes, "/knowledge/7/assets?tab=sources#source-list");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(router.state.location.state).toEqual({ from: "/knowledge/7/assets?tab=sources#source-list" });
  });

  it("marks the active workbench section and scopes nav links to the KB in the URL", async () => {
    loginAs();
    mockApi();
    renderRoutes(routes, "/knowledge/7/search");

    const nav = screen.getByRole("navigation", { name: "知识库工作台" });
    const active = await within(nav).findByRole("link", { name: /检索台/ });
    expect(active).toHaveClass("active");
    expect(within(nav).getByRole("link", { name: /资产与导入/ })).toHaveAttribute("href", "/knowledge/7/assets");
    await waitFor(() => expect(screen.getByLabelText("选择知识库")).toHaveValue("7"));
  });

  it("sends / to the last used KB overview", async () => {
    loginAs();
    rememberKbId(7);
    mockApi();
    const { router } = renderRoutes(routes, "/");

    await waitFor(() => expect(router.state.location.pathname).toBe("/knowledge/7/overview"));
    expect(await screen.findByRole("heading", { level: 1, name: "Handbook" })).toBeInTheDocument();
  });

  it("falls back to the KB list without a remembered KB", async () => {
    loginAs();
    mockApi();
    const { router } = renderRoutes(routes, "/");
    await waitFor(() => expect(router.state.location.pathname).toBe("/knowledge"));
  });

  it("shows first-time setup when the remembered KB is unavailable to this wallet", async () => {
    loginAs();
    rememberKbId(7);
    mockFetch([({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [] : undefined)]);
    const { router } = renderRoutes(routes, "/");

    expect(await screen.findByRole("heading", { name: "创建第一个知识库" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/knowledge");
    expect(screen.queryByRole("link", { name: "发布与授权" })).not.toBeInTheDocument();
  });

  it("hides operations navigation for an ordinary wallet", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v2/admin/ops/overview" ? json({ detail: "Administrator access required" }, 403) : undefined),
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [] : undefined),
    ]);
    renderRoutes(routes, "/knowledge");

    const globalNav = await screen.findByRole("navigation", { name: "全局" });
    expect(within(globalNav).queryByRole("link", { name: /运维/ })).not.toBeInTheDocument();
  });

  it("redirects a direct operations visit for an ordinary wallet", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v2/admin/ops/overview" ? json({ detail: "Administrator access required" }, 403) : undefined),
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [] : undefined),
    ]);
    const { router } = renderRoutes(routes, "/ops");

    await waitFor(() => expect(router.state.location.pathname).toBe("/knowledge"));
    expect(screen.queryByRole("heading", { name: "运维" })).not.toBeInTheDocument();
  });

  it("shows operations navigation for an administrator", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v2/admin/ops/overview" ? {} : undefined),
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [] : undefined),
    ]);
    renderRoutes(routes, "/knowledge");

    const globalNav = await screen.findByRole("navigation", { name: "全局" });
    expect(await within(globalNav).findByRole("link", { name: /运维/ })).toBeInTheDocument();
  });

  it("lets an authenticated wallet create a migration API key without a knowledge base", async () => {
    loginAs();
    const calls = mockFetch([
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/service/principals" ? [] : undefined),
      ({ method, path }) => (method === "POST" && path === "/api/v2/public/service/principals" ? {
        principal: {
          id: 21,
          owner_wallet_address: "0x1234567890abcdef1234",
          service_id: "session-migration-work-laptop-abcdef12",
          display_name: "工作笔记本",
          identity_type: "migration_key",
          credential_fingerprint: "fingerprint",
          principal_status: "active",
        },
        api_key: "svc_migration_key_once",
      } : undefined),
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge" ? [] : undefined),
      ({ path }) => (path.startsWith("/api/v2/admin/ops/") ? json({ detail: "Administrator access required" }, 403) : undefined),
    ]);
    const { router } = renderRoutes(routes, "/keys");

    expect(await screen.findByRole("heading", { name: "API 密钥" })).toBeInTheDocument();
    await screen.findByRole("link", { name: /API 密钥/ });
    await screen.findByLabelText("电脑名称");
    const input = screen.getByLabelText("电脑名称");
    await import("@testing-library/user-event").then(async ({ default: userEvent }) => {
      await userEvent.type(input, "工作笔记本");
      await userEvent.click(screen.getByRole("button", { name: "创建 API 密钥" }));
    });

    expect(await screen.findByText("svc_migration_key_once")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "POST" && call.url.endsWith("/api/v2/public/service/principals"))?.body).toMatchObject({
      display_name: "工作笔记本",
      identity_type: "migration_key",
    });
    expect(router.state.location.pathname).toBe("/keys");
  });
});
