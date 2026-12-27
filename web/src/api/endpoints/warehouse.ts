import { request } from "../client";
import type { Schema } from "../types";

export type BrowseResponse = Schema<"WarehouseBrowseResponse">;
export type WarehouseEntry = Schema<"WarehouseEntry">;
export type WarehousePreview = Schema<"WarehousePreviewResponse">;
export type UploadResponse = Schema<"UploadResponse">;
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

export function canWriteDirectory(grant: WarehouseAuthorization) {
  return canReadDirectory(grant) && grant.scopes.includes("asset:write");
}

export type DirectoryAccess = { kbId: number; grantId: string };

function directoryUrl(access: DirectoryAccess) {
  return `/api/v2/public/knowledge/${access.kbId}/warehouse/authorizations/${encodeURIComponent(access.grantId)}`;
}

export const warehouseApi = {
  browse: (path: string, access: DirectoryAccess) =>
    request<BrowseResponse>(`${directoryUrl(access)}/entries`, { query: { path } }),
  preview: (path: string, access: DirectoryAccess) =>
    request<WarehousePreview>(`${directoryUrl(access)}/preview`, { query: { path } }),
  upload: (file: File, targetDir: string, access: DirectoryAccess) => {
    const body = new FormData();
    body.append("file", file);
    body.append("target_dir", targetDir);
    return request<UploadResponse>(`${directoryUrl(access)}/files`, { method: "POST", body });
  },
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
