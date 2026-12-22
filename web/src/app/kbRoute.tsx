import { useEffect } from "react";
import { Navigate, Outlet, useParams } from "react-router-dom";

import { useKbsQuery } from "../api/queries/kbs";
import { ErrorState, LoadingState } from "../ui";
import { readLastKbId, rememberKbId } from "./lastKb";

export function parseKbId(raw: string | undefined): number | null {
  const value = Number(raw);
  return Number.isInteger(value) && value > 0 ? value : null;
}

/** Typed access to the KB in the URL. Only valid under the /knowledge/:kbId subtree. */
export function useKbId(): number {
  const kbId = parseKbId(useParams().kbId);
  if (kbId === null) throw new Error("useKbId used outside /knowledge/:kbId");
  return kbId;
}

/** Validates :kbId, remembers it for the `/` redirect, and renders the section. */
export function KbLayout() {
  const kbId = parseKbId(useParams().kbId);
  useEffect(() => {
    if (kbId !== null) rememberKbId(kbId);
  }, [kbId]);
  if (kbId === null) return <Navigate to="/knowledge" replace />;
  return <Outlet key={kbId} />;
}

/** Resume the last KB only if it belongs to the current wallet's workbench. */
export function RootRedirect() {
  const lastKbId = readLastKbId();
  const kbs = useKbsQuery();
  if (lastKbId === null) return <Navigate to="/knowledge" replace />;
  if (kbs.isPending) return <LoadingState label="正在读取知识库…" />;
  if (kbs.isError) return <ErrorState error={kbs.error} fallback="加载知识库失败" onRetry={() => void kbs.refetch()} />;
  const canResume = kbs.data.some((kb) => kb.id === lastKbId);
  return <Navigate to={canResume ? `/knowledge/${lastKbId}/overview` : "/knowledge"} replace />;
}
