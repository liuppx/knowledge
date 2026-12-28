import { request } from "../client";
import type { Schema } from "../types";

export type Document = Schema<"DocumentRead">;
export type DocumentDetail = Schema<"DocumentDetailRead">;
export type DocumentChunk = Schema<"DocumentChunkRead">;

const FILE_TYPE_LABELS: Record<string, string> = {
  markdown: "Markdown 文档",
  pdf: "PDF 文档",
  json: "JSON 数据",
  csv: "CSV 表格",
  yaml: "YAML 数据",
  text: "文本文件",
};
const SOURCE_KIND_LABELS: Record<string, string> = {
  warehouse: "Warehouse",
  local_file: "本地文件",
  github_repository: "GitHub 仓库",
};

export function fileTypeLabel(value: string): string {
  return FILE_TYPE_LABELS[value] ?? value;
}

export function sourceKindLabel(value: string): string {
  return SOURCE_KIND_LABELS[value] ?? value;
}

export const documentsApi = {
  list: (kbId: number) => request<Document[]>(`/api/v2/public/knowledge/${kbId}/documents`),
  get: (kbId: number, documentId: number) => request<DocumentDetail>(`/api/v2/public/knowledge/${kbId}/documents/${documentId}`),
  remove: (kbId: number, documentId: number) => request<Schema<"OkResponse">>(`/api/v2/public/knowledge/${kbId}/documents/${documentId}`, { method: "DELETE" }),
};
