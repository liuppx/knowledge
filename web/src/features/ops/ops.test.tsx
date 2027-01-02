import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch } from "../../test/mockFetch";
import { loginAs, renderRoutes } from "../../test/render";
import { OpsPage } from "./OpsPage";

describe("ops page", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the configured supplier and endpoint separately from disabled capabilities", async () => {
    loginAs();
    mockFetch([
      ({ path }) => path === "/api/v2/admin/ops/stores/health" ? {
        database: "ok", vector_store_mode: "db", vector_store_status: { status: "ok" },
        model_provider_mode: "deepseek", model_provider_status: "configured",
        model_endpoints: { chat: { provider: "deepseek", model: "planner", endpoint: "/v1/chat/completions" } },
        warehouse_base_url: "https://warehouse.example",
      } : undefined,
      ({ path }) => path === "/api/v2/admin/ops/overview" ? {} : [],
    ]);
    renderRoutes([{ path: "/ops", element: <OpsPage /> }], "/ops");
    expect(await screen.findByText("deepseek · planner")).toBeInTheDocument();
    expect(screen.getByText("/v1/chat/completions")).toBeInTheDocument();
    expect(screen.getAllByText("已禁用")).toHaveLength(2);
  });

  it("renders queue metrics, store health, workers and failures with task links", async () => {
    loginAs();
    mockFetch([
      ({ path }) => (path === "/api/v2/admin/ops/overview" ? { knowledge_bases: 2, documents: 11, chunks: 40, tasks_total: 9, tasks_pending: 1, tasks_running: 0, tasks_claimed_stale: 0, avg_task_wait_ms: 1200, avg_task_run_ms: 3400, analysis_runs_queued: 2, analysis_runs_running: 1, analysis_runs_completed: 8, analysis_runs_failed: 1, analysis_runs_cancelled: 3, long_term_memories: 0, short_term_memories: 0, memory_ingestions: 0, retrieval_logs: 5, source_assets_missing: 0, source_assets_stale: 1, uploads: 3 } : undefined),
      ({ path }) => (path === "/api/v2/admin/ops/stores/health" ? { database: "ok", vector_store_mode: "db", vector_store_status: { backend: "db", status: "ok" }, model_provider_mode: "mock", model_provider_status: "mock-or-not-configured", warehouse_base_url: "https://warehouse.example" } : undefined),
      ({ path }) => (path === "/api/v2/admin/ops/workers" ? [{ worker_name: "knowledge-worker-1", status: "idle", last_seen_at: new Date().toISOString(), last_processed_at: null, processed_count: 7, last_error: null, active_tasks_count: 0 }] : undefined),
      ({ path }) => (path === "/api/v2/admin/ops/tasks/failures" ? [{ id: 42, kb_id: 7, task_type: "import", status: "failed", trace_id: "tr-1", source_paths: ["/apps/x/a.md"], error_message: "parse error", stats_json: {}, finished_at: "2026-10-01T00:00:00", created_at: "2026-10-01T00:00:00" }] : undefined),
    ]);
    renderRoutes([{ path: "/ops", element: <OpsPage /> }], "/ops");

    expect(await screen.findByText("排队任务")).toBeInTheDocument();
    expect(screen.getByText("知识库 / 文档 / 文本块")).toBeInTheDocument();
    expect(screen.getByText("1.2 s / 3.4 s")).toBeInTheDocument();
    expect(screen.getByText("分析排队")).toBeInTheDocument();
    expect(screen.getByText("1 / 3")).toBeInTheDocument();
    expect(screen.getByText("未配置（mock）")).toBeInTheDocument();
    expect(await screen.findByText("knowledge-worker-1")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "42" })).toHaveAttribute("href", "/knowledge/7/assets?task=42");
    expect(screen.getByText("parse error")).toBeInTheDocument();
  });
});
