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
export type Binding = Schema<"SourceBindingResponse">;
export type BindingCreateRequest = Schema<"SourceBindingCreateRequest">;
export type BindingUpdateRequest = Schema<"SourceBindingUpdateRequest">;
export type WarehouseAuthorization = Schema<"WarehouseAuthorizationRead">;
export type WarehouseAuthorizationCreate = Schema<"WarehouseAuthorizationCreateResponse">;

export function canReadDirectory(grant: WarehouseAuthorization) {
  return grant.status === "active" && grant.scopes.includes("asset:read");
}

export function withinDirectory(path: string, root: string) {
  return !!root && (path === root || path.startsWith(root + "/")) &&
    !path.includes("//") && !path.includes("\\") && !path.split("/").some((part) => part === "." || part === "..");
}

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
  bindings: {
    list: (kbId: number) => request<Binding[]>(`/api/v2/public/knowledge/${kbId}/bindings`),
    create: (kbId: number, payload: BindingCreateRequest) => request<Binding>(`/api/v2/public/knowledge/${kbId}/bindings`, { method: "POST", json: payload }),
    update: (kbId: number, bindingId: number, payload: BindingUpdateRequest) =>
      request<Binding>(`/api/v2/public/knowledge/${kbId}/bindings/${bindingId}`, { method: "PATCH", json: payload }),
    remove: (kbId: number, bindingId: number) => request<unknown>(`/api/v2/public/knowledge/${kbId}/bindings/${bindingId}`, { method: "DELETE" }),
  },
  authorizations: {
    list: async (kbId: number, signal: AbortSignal) => {
      const items = new Map<string, WarehouseAuthorization>();
      const seen = new Set<string>();
      let pageToken: string | null | undefined;
      do {
        const page = await request<Schema<"WarehouseAuthorizationListResponse">>(
          `/api/v2/public/knowledge/${kbId}/warehouse/authorizations`, { query: { page_token: pageToken }, signal },
        );
        for (const item of page.items) items.set(item.id, item);
        pageToken = page.next_page_token;
        if (pageToken && seen.has(pageToken)) throw new Error("授权目录列表未能完整加载，请重试。");
        if (pageToken) seen.add(pageToken);
      } while (pageToken);
      return Array.from(items.values());
    },
    create: (kbId: number, scopes: Array<"asset:read" | "asset:write"> = ["asset:read"], idempotencyKey: string = crypto.randomUUID()) =>
      request<WarehouseAuthorizationCreate>(`/api/v2/public/knowledge/${kbId}/warehouse/authorizations`, {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        json: { scopes, expires_in: 2592000 },
      }),
    complete: (payload: { state: string; authorization_code?: string; error?: string }) =>
      request<{ id: string; knowledge_base_id: number; status: string; scopes: string[]; path_prefixes: string[]; expires_at: string | null }>(
        "/api/v2/public/warehouse/authorizations:complete",
        { method: "POST", headers: { "Idempotency-Key": payload.state }, json: payload },
      ),
    revoke: (kbId: number, authorizationId: string) =>
      request<WarehouseAuthorization>(`/api/v2/public/knowledge/${kbId}/warehouse/authorizations/${authorizationId}:revoke`, { method: "POST" }),
  },
};
