import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch } from "../../test/mockFetch";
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

  it("lets the owner cancel a running analysis", async () => {
    loginAs();
    let status = "running";
    const calls = mockFetch([
      ({ path, method }) => path === "/api/v1/public/analyses" && method === "GET"
        ? [{ ...activeRun, status }]
        : undefined,
      ({ path, method }) => {
        if (path !== "/api/v1/public/analyses/run_123:cancel" || method !== "POST") return undefined;
        status = "cancelled";
        return { ...activeRun, status };
      },
    ]);
    renderElement(<AnalysisRunsPanel />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "取消任务" }));

    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url === "/api/v1/public/analyses/run_123:cancel")).toBe(true));
    expect(await screen.findByText("cancelled · run_123")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "取消任务" })).not.toBeInTheDocument();
  });

  it("lets the owner retry a failed analysis and opens the new run", async () => {
    loginAs();
    let listedRuns: MockRun[] = [failedRun];
    const calls = mockFetch([
      ({ path, method }) => path === "/api/v1/public/analyses" && method === "GET" ? listedRuns : undefined,
      ({ path, method }) => {
        if (path !== "/api/v1/public/analyses/run_123:retry" || method !== "POST") return undefined;
        listedRuns = [retryRun, failedRun];
        return retryRun;
      },
      ({ path }) => path === "/api/v1/public/analyses/run_retry/artifacts" ? [] : undefined,
      ({ path }) => path === "/api/v1/public/analyses/run_retry/events:stream"
        ? new Response("", { status: 200, headers: { "Content-Type": "text/event-stream" } })
        : undefined,
    ]);
    renderElement(<AnalysisRunsPanel />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "重试分析" }));

    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url === "/api/v1/public/analyses/run_123:retry")).toBe(true));
    expect(await screen.findByText("queued · run_retry")).toBeInTheDocument();
  });
});
