import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch } from "../../test/mockFetch";
import { loginAs, renderElement } from "../../test/render";
import { AnalysisRunsPanel } from "./runs/AnalysisRunsPanel";

const activeRun = {
  id: "run_123",
  status: "running",
  created_at: "2026-01-02T00:00:00",
  finished_at: null,
  error_summary: "",
};

describe("analysis runs", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lets the owner cancel a running analysis", async () => {
    loginAs();
    let status = "running";
    const calls = mockFetch([
      ({ path, method }) => path === "/analysis-runs" && method === "GET"
        ? [{ ...activeRun, status }]
        : undefined,
      ({ path, method }) => {
        if (path !== "/analysis-runs/run_123/cancel" || method !== "POST") return undefined;
        status = "cancelled";
        return { ...activeRun, status };
      },
    ]);
    renderElement(<AnalysisRunsPanel />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "取消任务" }));

    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url === "/analysis-runs/run_123/cancel")).toBe(true));
    expect(await screen.findByText("cancelled · run_123")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "取消任务" })).not.toBeInTheDocument();
  });
});
