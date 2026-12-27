import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { warehouseApi, type BindingCreateRequest, type BindingUpdateRequest, type DirectoryAccess } from "../endpoints/warehouse";
import { kbKeys } from "./kbs";
import { sourceKeys } from "./sources";

export const warehouseKeys = {
  files: (access: DirectoryAccess) => ["warehouse", "files", access.kbId, access.grantId] as const,
  authorizations: (kbId: number) => ["kbs", kbId, "warehouse-authorizations"] as const,
  bindings: (kbId: number) => ["kbs", kbId, "bindings"] as const,
};

export function useBrowseQuery(path: string, access: DirectoryAccess) {
  return useQuery({
    queryKey: [...warehouseKeys.files(access), "entries", path],
    queryFn: () => warehouseApi.browse(path, access),
    staleTime: 0, gcTime: 0,
  });
}

export function usePreviewQuery(path: string | null, access: DirectoryAccess) {
  return useQuery({
    queryKey: [...warehouseKeys.files(access), "preview", path],
    queryFn: () => warehouseApi.preview(path!, access),
    enabled: !!path, staleTime: 0, gcTime: 0,
  });
}

export function useUploadMutation(access: DirectoryAccess) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, targetDir }: { file: File; targetDir: string }) => warehouseApi.upload(file, targetDir, access),
    onSuccess: () => client.invalidateQueries({ queryKey: warehouseKeys.files(access) }),
  });
}

export function useWarehouseAuthorizations(kbId: number) {
  return useQuery({
    queryKey: warehouseKeys.authorizations(kbId),
    queryFn: ({ signal }) => warehouseApi.authorizations.list(kbId, signal),
    refetchOnMount: "always",
  });
}

export function useBindingsQuery(kbId: number) {
  return useQuery({ queryKey: warehouseKeys.bindings(kbId), queryFn: () => warehouseApi.bindings.list(kbId) });
}

function useInvalidateBindings(kbId: number) {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: warehouseKeys.bindings(kbId) });
    void client.invalidateQueries({ queryKey: sourceKeys.list(kbId) });
    void client.invalidateQueries({ queryKey: kbKeys.workbench(kbId) });
    void client.invalidateQueries({ queryKey: kbKeys.stats(kbId) });
  };
}

export function useCreateBindingMutation(kbId: number) {
  const invalidate = useInvalidateBindings(kbId);
  return useMutation({ mutationFn: (payload: BindingCreateRequest) => warehouseApi.bindings.create(kbId, payload), onSuccess: invalidate });
}

export function useUpdateBindingMutation(kbId: number) {
  const invalidate = useInvalidateBindings(kbId);
  return useMutation({
    mutationFn: ({ bindingId, payload }: { bindingId: number; payload: BindingUpdateRequest }) => warehouseApi.bindings.update(kbId, bindingId, payload),
    onSuccess: invalidate,
  });
}

export function useDeleteBindingMutation(kbId: number) {
  const invalidate = useInvalidateBindings(kbId);
  return useMutation({ mutationFn: (bindingId: number) => warehouseApi.bindings.remove(kbId, bindingId), onSuccess: invalidate });
}
