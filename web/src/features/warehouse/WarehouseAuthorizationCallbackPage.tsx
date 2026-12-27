import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { messageFor } from "../../api/client";
import { warehouseApi } from "../../api/endpoints/warehouse";
import { LoadingState } from "../../ui";

type AuthorizationCallback = { state: string; authorization_code?: string; error?: string };

export function WarehouseAuthorizationCallbackPage() {
  const navigate = useNavigate();
  const started = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [deniedKbId, setDeniedKbId] = useState<number | null>(null);
  const [pendingCompletion, setPendingCompletion] = useState<AuthorizationCallback | null>(null);

  async function finishAuthorization(payload: AuthorizationCallback) {
    setPendingCompletion(payload);
    setError(null);
    try {
      const result = await warehouseApi.authorizations.complete(payload);
      setPendingCompletion(null);
      const key = `knowledge:warehouse-return:${result.id}`;
      const mode = sessionStorage.getItem(key);
      sessionStorage.removeItem(key);
      if (result.status === "denied") {
        setDeniedKbId(result.knowledge_base_id);
        return;
      }
      const destination = mode === "analysis" ? `/runs?kb=${result.knowledge_base_id}`
        : `/knowledge/${result.knowledge_base_id}/assets?tab=bindings`;
      navigate(destination, { replace: true, state: { warehouseAuthorizationId: result.id, mode } });
    } catch (cause: unknown) {
      setError(messageFor(cause, "完成 Warehouse 授权失败"));
    }
  }

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    const state = fragment.get("state") ?? "";
    const code = fragment.get("code");
    const remoteError = fragment.get("error");
    window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}`);
    if (!state || (!code && !remoteError)) {
      setError("Warehouse 回调缺少授权结果，请回到知识库重新发起授权。");
      return;
    }
    void finishAuthorization({ state, ...(code ? { authorization_code: code } : { error: remoteError ?? "access_denied" }) });
  }, [navigate]);

  if (error) {
    return (
      <section className="panel">
        <p className="eyebrow">Warehouse 授权</p>
        <h1>未能完成授权</h1>
        <p role="alert">{error}</p>
        {pendingCompletion ? <button type="button" className="primary-button" onClick={() => void finishAuthorization(pendingCompletion)}>重试完成授权</button> : null}
        <button type="button" className="primary-button" onClick={() => navigate("/knowledge", { replace: true })}>返回知识库</button>
      </section>
    );
  }
  if (deniedKbId !== null) {
    return (
      <section className="panel">
        <p className="eyebrow">Warehouse 授权</p>
        <h1>授权请求已拒绝</h1>
        <p className="muted">本次没有连接目录，已有授权保持不变。</p>
        <button type="button" className="primary-button" onClick={() => navigate(`/knowledge/${deniedKbId}/assets?tab=bindings`, { replace: true })}>返回知识库绑定</button>
      </section>
    );
  }
  return <section className="panel"><h1>正在完成 Warehouse 授权</h1><LoadingState /></section>;
}
