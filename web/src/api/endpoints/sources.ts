import { request } from "../client";
import type { Schema } from "../types";

export type Source = Schema<"SourceRead">;
export type SourceCreateRequest = Schema<"SourceCreateRequest">;
export type SourceUpdateRequest = Schema<"SourceUpdateRequest">;
export type SourceScanResponse = Schema<"SourceScanResponse">;
export type SourceAsset = Schema<"SourceAssetRead">;

export const SOURCE_TYPES = [
  { value: "warehouse", label: "Warehouse 文件或目录", placeholder: "/apps/knowledge.yeying.pub/uploads" },
  { value: "local_file", label: "本地目录（测试用）", placeholder: "例如 docs" },
  { value: "github_repository", label: "GitHub 仓库", placeholder: "owner/repository@main:docs" },
] as const;

const SOURCE_TYPE_LABELS: Record<string, string> = {
  warehouse: "Warehouse",
  local_file: "本地文件",
  github_repository: "GitHub 仓库",
};
const SOURCE_SCOPE_LABELS: Record<string, string> = {
  directory: "目录",
  file: "单文件",
  auto: "自动",
};
const MISSING_POLICY_LABELS: Record<string, string> = {
  mark_missing: "标记为缺失",
  retain_index_until_confirmed: "确认前保留索引",
};

export function sourceTypeLabel(value: string): string {
  return SOURCE_TYPE_LABELS[value] ?? value;
}

export function sourceScopeLabel(value: string): string {
  return SOURCE_SCOPE_LABELS[value] ?? value;
}

export function missingPolicyLabel(value: string): string {
  return MISSING_POLICY_LABELS[value] ?? value;
}

export const sourcesApi = {
  list: (kbId: number) => request<Source[]>(`/api/v2/public/knowledge/${kbId}/sources`),
  get: (kbId: number, sourceId: number) => request<Source>(`/api/v2/public/knowledge/${kbId}/sources/${sourceId}`),
  create: (kbId: number, payload: SourceCreateRequest) => request<Source>(`/api/v2/public/knowledge/${kbId}/sources`, { method: "POST", json: payload }),
  update: (kbId: number, sourceId: number, payload: SourceUpdateRequest) =>
    request<Source>(`/api/v2/public/knowledge/${kbId}/sources/${sourceId}`, { method: "PATCH", json: payload }),
  scan: (kbId: number, sourceId: number) => request<SourceScanResponse>(`/api/v2/public/knowledge/${kbId}/sources/${sourceId}:scan`, { method: "POST" }),
  assets: (kbId: number, sourceId: number) => request<SourceAsset[]>(`/api/v2/public/knowledge/${kbId}/sources/${sourceId}/assets`),
  allAssets: (kbId: number) => request<SourceAsset[]>(`/api/v2/public/knowledge/${kbId}/assets`),
};
