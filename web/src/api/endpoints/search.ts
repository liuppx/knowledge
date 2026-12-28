import { request } from "../client";
import type { Schema } from "../types";

export type SearchLabCompareRequest = Schema<"SearchLabCompareRequest">;
export type SearchLabCompareResponse = Schema<"SearchLabCompareResponse">;
export type ServiceSearchResponse = Schema<"ServiceSearchResponse">;
export type SearchHit = Schema<"ServiceSearchHit">;
export type RetrievalLog = Schema<"RetrievalLogRead">;
export type SourceGovernance = Schema<"SourceGovernanceResponse">;

export const RESULT_VIEWS = [
  { value: "compact", label: "简洁结果" },
  { value: "referenced", label: "带来源" },
  { value: "audit", label: "完整对比" },
] as const;
export const AVAILABILITY_MODES = [
  { value: "allow_all", label: "全部来源" },
  { value: "healthy_only", label: "仅健康来源" },
  { value: "exclude_source_missing", label: "排除来源缺失" },
] as const;
export const SEARCH_MODES = [
  { key: "formal_first", label: "知识优先", description: "先查找已发布知识，没有足够结果时再补充资料片段。消费方默认使用此模式。" },
  { key: "formal_only", label: "已发布知识", description: "只查看已经审核并发布的知识项。" },
  { key: "evidence_only", label: "资料片段", description: "直接查找导入资料中的文本片段，适合核对原文或探索尚未整理成正式知识的内容。" },
] as const;

export const searchApi = {
  compare: (kbId: number, payload: SearchLabCompareRequest) => request<SearchLabCompareResponse>(`/api/v2/public/knowledge/${kbId}/search:compare`, { method: "POST", json: payload }),
  retrievalLogs: (kbId: number, limit = 50) => request<RetrievalLog[]>(`/api/v2/public/knowledge/${kbId}/retrieval/logs`, { query: { limit } }),
  retrievalLog: (kbId: number, logId: number) => request<RetrievalLog>(`/api/v2/public/knowledge/${kbId}/retrieval/logs/${logId}`),
  sourceGovernance: (kbId: number) => request<SourceGovernance>(`/api/v2/public/knowledge/${kbId}/governance/sources`),
};
