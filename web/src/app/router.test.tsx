import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { KB, WORKBENCH, json, mockFetch } from "../test/mockFetch";
import { loginAs, renderRoutes } from "../test/render";
import { rememberKbId } from "./lastKb";
import { routes } from "./router";

function mockApi() {
  return mockFetch([
    ({ method, path }) => (method === "GET" && path === "/kbs" ? [KB(7, "Handbook"), KB(9, "Second")] : undefined),
    ({ path }) => (path === "/kbs/7" ? KB(7, "Handbook") : undefined),
    ({ path }) => (path === "/kbs/7/workbench" ? WORKBENCH(7, { kb_name: "Handbook" }) : undefined),
    ({ path }) => (path === "/kbs/7/releases/current" ? json({ detail: "none" }, 404) : undefined),
    ({ method }) => (method === "GET" ? [] : undefined),
  ]);
}

describe("app routing", () => {
  afterEach(() => vi.restoreAllMocks());

  it("redirects anonymous users to /login", async () => {
    mockApi();
    const { router } = renderRoutes(routes, "/kbs/7/assets?tab=sources#source-list");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(router.state.location.state).toEqual({ from: "/kbs/7/assets?tab=sources#source-list" });
  });

  it("marks the active workbench section and scopes nav links to the KB in the URL", async () => {
    loginAs();
    mockApi();
    renderRoutes(routes, "/kbs/7/search");

    const nav = screen.getByRole("navigation", { name: "知识库工作台" });
    const active = await within(nav).findByRole("link", { name: /检索台/ });
    expect(active).toHaveClass("active");
    expect(within(nav).getByRole("link", { name: /资产与导入/ })).toHaveAttribute("href", "/kbs/7/assets");
    await waitFor(() => expect(screen.getByLabelText("选择知识库")).toHaveValue("7"));
  });

  it("sends / to the last used KB overview", async () => {
    loginAs();
    rememberKbId(7);
    mockApi();
    const { router } = renderRoutes(routes, "/");

    await waitFor(() => expect(router.state.location.pathname).toBe("/kbs/7/overview"));
    expect(await screen.findByRole("heading", { level: 1, name: "Handbook" })).toBeInTheDocument();
  });

  it("falls back to the KB list without a remembered KB", async () => {
    loginAs();
    mockApi();
    const { router } = renderRoutes(routes, "/");
    await waitFor(() => expect(router.state.location.pathname).toBe("/kbs"));
  });

  it("shows first-time setup when the remembered KB is unavailable to this wallet", async () => {
    loginAs();
    rememberKbId(7);
    mockFetch([({ method, path }) => (method === "GET" && path === "/kbs" ? [] : undefined)]);
    const { router } = renderRoutes(routes, "/");

    expect(await screen.findByRole("heading", { name: "创建第一个知识库" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/kbs");
    expect(screen.queryByRole("link", { name: "发布与授权" })).not.toBeInTheDocument();
  });

  it("hides operations navigation for an ordinary wallet", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v1/admin/ops/overview" ? json({ detail: "Administrator access required" }, 403) : undefined),
      ({ method, path }) => (method === "GET" && path === "/kbs" ? [] : undefined),
    ]);
    renderRoutes(routes, "/kbs");

    const globalNav = await screen.findByRole("navigation", { name: "全局" });
    expect(within(globalNav).queryByRole("link", { name: /运维/ })).not.toBeInTheDocument();
  });

  it("redirects a direct operations visit for an ordinary wallet", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v1/admin/ops/overview" ? json({ detail: "Administrator access required" }, 403) : undefined),
      ({ method, path }) => (method === "GET" && path === "/kbs" ? [] : undefined),
    ]);
    const { router } = renderRoutes(routes, "/ops");

    await waitFor(() => expect(router.state.location.pathname).toBe("/kbs"));
    expect(screen.queryByRole("heading", { name: "运维" })).not.toBeInTheDocument();
  });

  it("shows operations navigation for an administrator", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v1/admin/ops/overview" ? {} : undefined),
      ({ method, path }) => (method === "GET" && path === "/kbs" ? [] : undefined),
    ]);
    renderRoutes(routes, "/kbs");

    const globalNav = await screen.findByRole("navigation", { name: "全局" });
    expect(await within(globalNav).findByRole("link", { name: /运维/ })).toBeInTheDocument();
  });
});
