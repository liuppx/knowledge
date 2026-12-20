import { useQuery } from "@tanstack/react-query";

import { request } from "../client";
import type { Schema } from "../types";

export type OpsOverview = Schema<"OpsOverviewResponse">;
export type StoresHealth = Schema<"StoresHealthResponse">;
export type WorkerStatus = Schema<"WorkerStatusRead">;
export type TaskFailure = Schema<"TaskFailureRead">;

export const opsApi = {
  overview: () => request<OpsOverview>("/api/v1/admin/ops/overview"),
  storesHealth: () => request<StoresHealth>("/api/v1/admin/ops/stores/health"),
  workers: () => request<WorkerStatus[]>("/api/v1/admin/ops/workers"),
  failures: (traceId?: string, limit = 20) => request<TaskFailure[]>("/api/v1/admin/ops/tasks/failures", { query: { trace_id: traceId || undefined, limit } }),
};

const OPS_POLL_MS = 10_000;

/**
 * Probe the admin boundary once so the shell can hide the operations entry
 * for ordinary wallets. The server remains the source of truth and still
 * returns 403 for every protected operations request.
 */
export function useAdminAccessQuery() {
  return useQuery({
    queryKey: ["ops", "access"],
    queryFn: async () => {
      await opsApi.overview();
      return true;
    },
    retry: false,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
}

export function useOpsOverviewQuery() {
  return useQuery({ queryKey: ["ops", "overview"], queryFn: opsApi.overview, refetchInterval: OPS_POLL_MS, retry: false });
}
export function useStoresHealthQuery() {
  return useQuery({ queryKey: ["ops", "stores"], queryFn: opsApi.storesHealth, refetchInterval: 30_000 });
}
export function useWorkersQuery() {
  return useQuery({ queryKey: ["ops", "workers"], queryFn: opsApi.workers, refetchInterval: OPS_POLL_MS });
}
export function useFailuresQuery(traceId: string) {
  return useQuery({ queryKey: ["ops", "failures", traceId], queryFn: () => opsApi.failures(traceId) });
}
