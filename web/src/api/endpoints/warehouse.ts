import { request } from "../client";
import type { Schema } from "../types";

export type WarehouseStatus = Schema<"WarehouseStatusResponse">;
export type WarehouseToolCredential = {
  credential_id: string;
  scopes: string[];
  path_prefixes: string[];
  expires_at: string;
  status: string;
};
export type Credential = Schema<"WarehouseCredentialSummary">;
export type CredentialCreateRequest = Schema<"WarehouseCredentialCreateRequest">;
export type CredentialReveal = Schema<"WarehouseCredentialRevealResponse">;
export type WriteCredentialResponse = Schema<"WarehouseWriteCredentialResponse">;
export type BrowseResponse = Schema<"WarehouseBrowseResponse">;
export type WarehouseEntry = Schema<"WarehouseEntry">;
export type WarehousePreview = Schema<"WarehousePreviewResponse">;
export type UploadResponse = Schema<"UploadResponse">;
export type UploadRecord = Schema<"UploadRecordRead">;
export type BootstrapChallenge = Schema<"WarehouseBootstrapChallengeResponse">;
export type BootstrapInitializeRequest = Schema<"WarehouseBootstrapInitializeRequest">;
export type BootstrapInitializeResponse = Schema<"WarehouseBootstrapInitializeResponse">;
export type Binding = Schema<"SourceBindingResponse">;
export type BindingCreateRequest = Schema<"SourceBindingCreateRequest">;
export type BindingUpdateRequest = Schema<"SourceBindingUpdateRequest">;

/** Which credential a browse/preview call uses: a read credential id, or the write credential. */
export type BrowseAccess = { credentialId?: number | null; useWriteCredential?: boolean };

function accessQuery(path: string, access: BrowseAccess) {
  return { path, credential_id: access.credentialId ?? undefined, use_write_credential: access.useWriteCredential ? true : undefined };
}

export const warehouseApi = {
  status: () => request<WarehouseStatus>("/api/v2/public/warehouse/status"),
  toolCredential: {
    get: () => request<WarehouseToolCredential | null>("/api/v2/public/warehouse/tool/credentials"),
    connect: (warehouse_jwt: string) => request<WarehouseToolCredential>("/api/v2/public/warehouse/tool/credentials:connect", { method: "POST", json: { warehouse_jwt } }),
    disconnect: (warehouse_jwt: string) => request<unknown>("/api/v2/public/warehouse/tool/credentials", { method: "DELETE", json: { warehouse_jwt } }),
  },
  readCredentials: {
    list: () => request<Credential[]>("/api/v2/public/warehouse/credentials/read"),
    create: (payload: CredentialCreateRequest) => request<Credential>("/api/v2/public/warehouse/credentials/read", { method: "POST", json: payload }),
    reveal: (credentialId: number) => request<CredentialReveal>(`/api/v2/public/warehouse/credentials/read/${credentialId}/secret`),
    remove: (credentialId: number) => request<unknown>(`/api/v2/public/warehouse/credentials/read/${credentialId}`, { method: "DELETE" }),
  },
  writeCredential: {
    get: () => request<WriteCredentialResponse>("/api/v2/public/warehouse/credentials/write"),
    save: (payload: CredentialCreateRequest) => request<Credential>("/api/v2/public/warehouse/credentials/write", { method: "POST", json: payload }),
    reveal: () => request<CredentialReveal>("/api/v2/public/warehouse/credentials/write/secret"),
    remove: () => request<unknown>("/api/v2/public/warehouse/credentials/write", { method: "DELETE" }),
  },
  browse: (path: string, access: BrowseAccess) => request<BrowseResponse>("/api/v2/public/warehouse/browse", { query: accessQuery(path, access) }),
  preview: (path: string, access: BrowseAccess) => request<WarehousePreview>("/api/v2/public/warehouse/preview", { query: accessQuery(path, access) }),
  upload: (file: File, targetDir: string) => {
    const body = new FormData();
    body.append("file", file);
    body.append("target_dir", targetDir);
    return request<UploadResponse>("/api/v2/public/warehouse:upload", { method: "POST", body });
  },
  uploads: () => request<UploadRecord[]>("/api/v2/public/warehouse/uploads"),
  bootstrapChallenge: () => request<BootstrapChallenge>("/api/v2/public/warehouse/bootstrap:challenge", { method: "POST" }),
  bootstrapInitialize: (payload: BootstrapInitializeRequest) =>
    request<BootstrapInitializeResponse>("/api/v2/public/warehouse/bootstrap:initialize", { method: "POST", json: payload }),
  bindings: {
    list: (kbId: number) => request<Binding[]>(`/api/v2/public/knowledge/${kbId}/bindings`),
    create: (kbId: number, payload: BindingCreateRequest) => request<Binding>(`/api/v2/public/knowledge/${kbId}/bindings`, { method: "POST", json: payload }),
    update: (kbId: number, bindingId: number, payload: BindingUpdateRequest) =>
      request<Binding>(`/api/v2/public/knowledge/${kbId}/bindings/${bindingId}`, { method: "PATCH", json: payload }),
    remove: (kbId: number, bindingId: number) => request<unknown>(`/api/v2/public/knowledge/${kbId}/bindings/${bindingId}`, { method: "DELETE" }),
  },
};
