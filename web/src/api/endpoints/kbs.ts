import { request } from "../client";
import type { Schema } from "../types";

export type KnowledgeBase = Schema<"KBResponse">;
export type KBCreateRequest = Schema<"KBCreateRequest">;
export type KBUpdateRequest = Schema<"KBUpdateRequest">;
export type KBStats = Schema<"KBStatsResponse">;
export type KBWorkbench = Schema<"KBWorkbenchResponse">;

export const kbsApi = {
  list: () => request<KnowledgeBase[]>("/api/v2/public/knowledge"),
  get: (kbId: number) => request<KnowledgeBase>(`/api/v2/public/knowledge/${kbId}`),
  create: (payload: KBCreateRequest) => request<KnowledgeBase>("/api/v2/public/knowledge", { method: "POST", json: payload }),
  update: (kbId: number, payload: KBUpdateRequest) => request<KnowledgeBase>(`/api/v2/public/knowledge/${kbId}`, { method: "PATCH", json: payload }),
  remove: (kbId: number) => request<unknown>(`/api/v2/public/knowledge/${kbId}`, { method: "DELETE" }),
  stats: (kbId: number) => request<KBStats>(`/api/v2/public/knowledge/${kbId}/stats`),
  workbench: (kbId: number) => request<KBWorkbench>(`/api/v2/public/knowledge/${kbId}/workbench`),
};
