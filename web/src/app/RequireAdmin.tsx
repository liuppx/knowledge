import { Navigate, Outlet } from "react-router-dom";

import { ApiError } from "../api/client";
import { useAdminAccessQuery } from "../api/endpoints/ops";
import { ErrorState, LoadingState } from "../ui";

/** Keep ordinary wallets out of the operations page while preserving the API boundary. */
export function RequireAdmin() {
  const access = useAdminAccessQuery();

  if (access.isPending) return <LoadingState label="正在检查运维权限…" />;
  if (access.isError) {
    if (access.error instanceof ApiError && access.error.status === 403) {
      return <Navigate to="/" replace />;
    }
    return <ErrorState error={access.error} fallback="无法确认运维权限" onRetry={() => void access.refetch()} />;
  }
  return <Outlet />;
}
