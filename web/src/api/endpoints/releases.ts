import { ApiError, request } from "../client";
import type { Schema } from "../types";

export type Release = Schema<"KBReleaseRead">;
export type ReleaseItem = Schema<"KBReleaseItemRead">;
export type ReleaseDetail = Schema<"ReleaseDetailResponse">;
export type ReleasePublishRequest = Schema<"ReleasePublishRequest">;
export type ReleaseHotfixRequest = Schema<"ReleaseHotfixRequest">;
export type ReleaseRollbackRequest = Schema<"ReleaseRollbackRequest">;
export type ReleaseDiff = Schema<"ReleaseDiffResponse">;
export type ReleaseDiffEntry = Schema<"ReleaseDiffEntry">;

export const releasesApi = {
  list: (kbId: number) => request<Release[]>(`/api/v2/public/knowledge/${kbId}/releases`),
  get: (kbId: number, releaseId: number) => request<ReleaseDetail>(`/api/v2/public/knowledge/${kbId}/releases/${releaseId}`),
  /** `null` when the KB has never been published (backend answers 404). */
  current: async (kbId: number): Promise<ReleaseDetail | null> => {
    try {
      return await request<ReleaseDetail>(`/api/v2/public/knowledge/${kbId}/releases/current`);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 404) return null;
      throw cause;
    }
  },
  publish: (kbId: number, payload: ReleasePublishRequest) => request<ReleaseDetail>(`/api/v2/public/knowledge/${kbId}/releases`, { method: "POST", json: payload }),
  hotfix: (kbId: number, releaseId: number, payload: ReleaseHotfixRequest) =>
    request<ReleaseDetail>(`/api/v2/public/knowledge/${kbId}/releases/${releaseId}:hotfix`, { method: "POST", json: payload }),
  rollback: (kbId: number, releaseId: number, payload: ReleaseRollbackRequest) =>
    request<ReleaseDetail>(`/api/v2/public/knowledge/${kbId}/releases/${releaseId}:rollback`, { method: "POST", json: payload }),
  /** Server-side snapshot diff of `releaseId` against `baseId`. */
  diff: (kbId: number, releaseId: number, baseId: number) => request<ReleaseDiff>(`/api/v2/public/knowledge/${kbId}/releases/${releaseId}/diff?base=${baseId}`),
};
