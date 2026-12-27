import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { KB, mockFetch, json } from "../../test/mockFetch";
import { loginAs, renderElement } from "../../test/render";
import { AnalysisRunsPanel } from "./runs/AnalysisRunsPanel";

type MockRun = {
  id: string;
  status: string;
  created_at: string;
  finished_at: string | null;
  error_summary: string;
  attempt?: number;
  retry_of_run_id?: string | null;
};

const activeRun: MockRun = {
  id: "run_123",
  status: "running",
  created_at: "2026-01-02T00:00:00",
  finished_at: null,
  error_summary: "",
};
const failedRun = { ...activeRun, status: "failed", finished_at: "2026-01-02T00:01:00", error_summary: "读取文件失败" };
const retryRun = { ...activeRun, id: "run_retry", status: "queued", attempt: 2, retry_of_run_id: "run_123" };

describe("analysis runs", () => {
  afterEach(() => vi.restoreAllMocks());

  it("selects a spreadsheet from a writable grant and submits its knowledge base and grant", async () => {
    loginAs();
    const calls = mockFetch([
      ({ path }) => path === "/api/v2/public/knowledge" ? [KB(7)] : undefined,
      ({ path }) => path.endsWith("/authorizations") ? { items: [
        { id: "wauth_read", status: "active", scopes: ["asset:read"], path_prefixes: ["/personal/other"] },
        { id: "wauth_write", status: "active", scopes: ["asset:read", "asset:write"], path_prefixes: ["/personal/reports"] },
      ] } : undefined,
      ({ path }) => path.endsWith("/wauth_write/entries") ? { entries: [
        { name: "data.csv", path: "/personal/reports/data.csv", entry_type: "file" },
        { name: "demo.md", path: "/personal/reports/demo.md", entry_type: "file" },
      ] } : undefined,
      ({ path, method }) => path.endsWith("/analyses") ? method === "GET" ? [] : json({ message: "请重新选择文件" }, 400) : undefined,
    ]);
    renderElement(<AnalysisRunsPanel />);
    const user = userEvent.setup();
    await user.click(await screen.findByText("data.csv"));
    expect(screen.queryByText("demo.md")).toBeNull();
    expect(screen.queryByText("/personal/other")).toBeNull();
    await user.type(screen.getByLabelText("分析目标"), "按月汇总");
    await user.click(screen.getByRole("button", { name: "创建分析任务" }));
    await screen.findByText("请重新选择文件");
    expect(calls.find((item) => item.method === "POST")?.body).toMatchObject({
      kb_id: 7, warehouse_authorization_id: "wauth_write", warehouse_path: "/personal/reports/data.csv", intent: "按月汇总",
    });
    expect(calls.some((item) => item.url.includes("/warehouse/uploads") || item.url.includes("/credentials"))).toBe(false);
  });

  it("lets the owner cancel a running analysis", async () => {
    loginAs();
    let status = "running";
    const calls = mockFetch([
      ({ path }) => path === "/api/v2/public/knowledge" ? [] : undefined,
      ({ path, method }) => path === "/api/v2/public/analyses" && method === "GET"
        ? [{ ...activeRun, status }]
        : undefined,
      ({ path, method }) => {
        if (path !== "/api/v2/public/analyses/run_123:cancel" || method !== "POST") return undefined;
        status = "cancelled";
        return { ...activeRun, status };
      },
    ]);
    renderElement(<AnalysisRunsPanel />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "取消任务" }));

    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url === "/api/v2/public/analyses/run_123:cancel")).toBe(true));
    expect(await screen.findByText("已取消 · run_123")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "取消任务" })).not.toBeInTheDocument();
  });

  it("lets the owner retry a failed analysis and opens the new run", async () => {
    loginAs();
    let listedRuns: MockRun[] = [failedRun];
    const calls = mockFetch([
      ({ path }) => path === "/api/v2/public/knowledge" ? [] : undefined,
      ({ path, method }) => path === "/api/v2/public/analyses" && method === "GET" ? listedRuns : undefined,
      ({ path, method }) => {
        if (path !== "/api/v2/public/analyses/run_123:retry" || method !== "POST") return undefined;
        listedRuns = [retryRun, failedRun];
        return retryRun;
      },
      ({ path }) => path === "/api/v2/public/analyses/run_retry/artifacts" ? [] : undefined,
      ({ path }) => path === "/api/v2/public/analyses/run_retry/events:stream"
        ? new Response("", { status: 200, headers: { "Content-Type": "text/event-stream" } })
        : undefined,
    ]);
    renderElement(<AnalysisRunsPanel />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "重试分析" }));

    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url === "/api/v2/public/analyses/run_123:retry")).toBe(true));
    expect(await screen.findByText("已排队 · run_retry")).toBeInTheDocument();
  });
});
