import { request } from "../client";
import type { Schema } from "../types";

export type Evidence = Schema<"EvidenceUnitRead">;
export type EvidenceBuildResponse = Schema<"EvidenceBuildResponse">;
export type UnitReindexResponse = Schema<"UnitReindexResponse">;
export type Candidate = Schema<"KnowledgeItemCandidateRead">;
export type CandidateGenerationResponse = Schema<"CandidateGenerationResponse">;
export type CandidateAcceptRequest = Schema<"CandidateAcceptRequest">;
export type CandidateRejectRequest = Schema<"CandidateRejectRequest">;
export type KnowledgeItem = Schema<"KnowledgeItemListRead">;
export type KnowledgeItemDetail = Schema<"KnowledgeItemDetailResponse">;
export type KnowledgeItemRevision = Schema<"KnowledgeItemRevisionDetailRead">;
export type ManualItemCreateRequest = Schema<"ManualItemCreateRequest">;
export type ManualItemUpdateRequest = Schema<"ManualItemUpdateRequest">;

// knowledge/services/item_contracts.py SUPPORTED_ITEM_TYPES
export const ITEM_TYPES = ["fact", "rule", "procedure", "faq", "reference"] as const;
export const ITEM_TYPE_LABELS: Record<string, string> = { fact: "事实", rule: "规则", procedure: "流程", faq: "问答", reference: "参考" };
export const CANDIDATE_REVIEW_STATUSES = ["pending_review", "accepted", "rejected", "merged"] as const;
export const LIFECYCLE_STATUSES = ["candidate", "confirmed", "rejected", "archived"] as const;

export type EvidenceFilters = { source_id?: number | null; asset_id?: number | null; evidence_type?: string | null; vector_status?: string | null };
export type Scope = { kind: "source" | "asset"; id: number };

export const EVIDENCE_TYPE_LABELS: Record<string, string> = {
  markdown_section: "文档段落",
  pdf_passage: "PDF 段落",
  json_record: "JSON 记录",
  csv_row_group: "表格行组",
  yaml_block: "YAML 内容块",
  text_passage: "文本段落",
  text_span: "文本片段",
  paragraph: "段落",
};

export function evidenceTypeLabel(value: string): string {
  return EVIDENCE_TYPE_LABELS[value] ?? value;
}

export const productionApi = {
  evidence: {
    list: (kbId: number, filters: EvidenceFilters = {}) => request<Evidence[]>(`/api/v2/public/knowledge/${kbId}/evidence`, { query: filters }),
    get: (kbId: number, evidenceId: number) => request<Evidence>(`/api/v2/public/knowledge/${kbId}/evidence/${evidenceId}`),
    build: (kbId: number, scope: Scope) =>
      request<EvidenceBuildResponse>(`/api/v2/public/knowledge/${kbId}/${scope.kind === "source" ? "sources" : "assets"}/${scope.id}:buildevidence`, { method: "POST" }),
    reindexUnits: (kbId: number) => request<UnitReindexResponse>(`/api/v2/public/knowledge/${kbId}/units:reindex`, { method: "POST" }),
  },
  candidates: {
    list: (kbId: number) => request<Candidate[]>(`/api/v2/public/knowledge/${kbId}/candidates`),
    generate: (kbId: number, scope: Scope) =>
      request<CandidateGenerationResponse>(`/api/v2/public/knowledge/${kbId}/${scope.kind === "source" ? "sources" : "assets"}/${scope.id}:generatecandidates`, { method: "POST" }),
    accept: (kbId: number, candidateId: number, payload: CandidateAcceptRequest) =>
      request<KnowledgeItemDetail>(`/api/v2/public/knowledge/${kbId}/candidates/${candidateId}:accept`, { method: "POST", json: payload }),
    reject: (kbId: number, candidateId: number, payload: CandidateRejectRequest) =>
      request<Candidate>(`/api/v2/public/knowledge/${kbId}/candidates/${candidateId}:reject`, { method: "POST", json: payload }),
  },
  items: {
    list: (kbId: number) => request<KnowledgeItem[]>(`/api/v2/public/knowledge/${kbId}/items`),
    get: (kbId: number, itemId: number) => request<KnowledgeItemDetail>(`/api/v2/public/knowledge/${kbId}/items/${itemId}`),
    createManual: (kbId: number, payload: ManualItemCreateRequest) => request<KnowledgeItemDetail>(`/api/v2/public/knowledge/${kbId}/items/manual`, { method: "POST", json: payload }),
    update: (kbId: number, itemId: number, payload: ManualItemUpdateRequest) =>
      request<KnowledgeItemDetail>(`/api/v2/public/knowledge/${kbId}/items/${itemId}`, { method: "PATCH", json: payload }),
  },
};
