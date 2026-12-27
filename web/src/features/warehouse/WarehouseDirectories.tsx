import { useEffect, useRef, useState } from "react";
import { useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { ArrowUpRight, FolderOpen } from "lucide-react";

import { messageFor } from "../../api/client";
import { canReadDirectory, warehouseApi, withinDirectory, type Binding, type WarehouseAuthorization } from "../../api/endpoints/warehouse";
import { useCreateBindingMutation, warehouseKeys } from "../../api/queries/warehouse";
import { Badge, ConfirmDialog, ErrorState, LoadingState, useToast } from "../../ui";

type Props = {
  kbId: number;
  bindings: Binding[] | undefined;
  grants: UseQueryResult<WarehouseAuthorization[]>;
  busy: boolean;
  onImport: (bindingId: number) => Promise<void>;
};

export function WarehouseDirectories({ kbId, bindings, grants, busy, onImport }: Props) {
  const toast = useToast();
  const client = useQueryClient();
  const create = useCreateBindingMutation(kbId);
  const returnedId = useLocation().state?.warehouseAuthorizationId;
  const [connecting, setConnecting] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [confirm, setConfirm] = useState<WarehouseAuthorization | null>(null);
  const requestKey = useRef<string | null>(null);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    const handleReturn = (event: PageTransitionEvent) => {
      if (event.persisted) {
        setConnecting(false);
        requestKey.current = null;
        void client.invalidateQueries({ queryKey: warehouseKeys.authorizations(kbId) });
      }
    };
    window.addEventListener("pageshow", handleReturn);
    return () => {
      mounted.current = false;
      window.removeEventListener("pageshow", handleReturn);
    };
  }, [client, kbId]);

  const grantsToShow = (grants.data ?? [])
    .filter((grant) => grant.status === "active" || grant.status === "revocation_pending")
    .sort((a, b) => Number(b.id === returnedId) - Number(a.id === returnedId));
  const disabled = busy || connecting || create.isPending || revoking;

  async function connect() {
    setConnecting(true);
    try {
      requestKey.current ??= crypto.randomUUID();
      const request = await warehouseApi.authorizations.create(kbId, ["asset:read"], requestKey.current);
      if (mounted.current) window.location.assign(request.authorization_url);
    } catch (cause) {
      setConnecting(false);
      toast.error(messageFor(cause, "无法打开 Warehouse，请重试"));
    }
  }

  async function bind(grant: WarehouseAuthorization, path: string, startImport: boolean) {
    try {
      const binding = await create.mutateAsync({ source_path: path, scope_type: "auto", warehouse_authorization_id: grant.id });
      if (!mounted.current) return;
      if (startImport && binding.enabled) await onImport(binding.id);
      else toast.success(binding.enabled ? `已绑定 ${binding.source_path}` : "已更新绑定，请先启用该路径再导入");
    } catch (cause) {
      toast.error(messageFor(cause, "未能绑定，请检查目录和授权范围"));
    }
  }

  async function revoke() {
    if (!confirm) return;
    setRevoking(true);
    try {
      await warehouseApi.authorizations.revoke(kbId, confirm.id);
      toast.success("已撤销目录授权");
    } catch (cause) {
      toast.error(messageFor(cause, "未能完成撤销，请重试"));
    } finally {
      await Promise.all([warehouseKeys.authorizations(kbId), warehouseKeys.bindings(kbId)]
        .map((queryKey) => client.invalidateQueries({ queryKey })));
      setRevoking(false);
      setConfirm(null);
    }
  }

  return (
    <section className="panel warehouse-directories" aria-label="Warehouse 目录">
      <div className="directory-heading">
        <FolderOpen size={26} aria-hidden />
        <div>
          <h2>{grantsToShow.length ? "已连接的目录" : "选择资料目录"}</h2>
          <p className="muted">{grantsToShow.length ? "选择要导入的目录，也可以指定其中的文件。" : "前往 Warehouse 确认只读授权，返回后即可导入。"}</p>
        </div>
        <button className={grantsToShow.length ? "outline-button" : "primary-button"} type="button" disabled={disabled} onClick={() => void connect()}>
          {connecting ? "正在前往 Warehouse…" : grantsToShow.length ? "连接其他目录" : "连接 Warehouse 目录"}<ArrowUpRight size={16} aria-hidden />
        </button>
      </div>
      {grants.isPending ? <LoadingState label="正在读取授权目录…" /> : null}
      {grants.isError ? <ErrorState error={grants.error} fallback="加载目录失败" onRetry={() => void grants.refetch()} /> : null}
      {grantsToShow.map((grant) => (
        <Directory key={grant.id} grant={grant} bindings={bindings} disabled={disabled}
          onRevoke={() => setConfirm(grant)} onBind={(path, startImport) => void bind(grant, path, startImport)} />
      ))}
      <ConfirmDialog open={!!confirm} title="撤销这次授权？" danger confirmLabel="撤销授权" busy={revoking}
        description={<>知识库将无法再通过这次授权读取以下目录。已导入的文档会保留。<p className="directory-path">{confirm?.path_prefixes.join("、")}</p></>}
        onCancel={() => setConfirm(null)} onConfirm={() => void revoke()} />
    </section>
  );
}

function Directory({ grant, bindings, disabled, onBind, onRevoke }: {
  grant: WarehouseAuthorization;
  bindings: Binding[] | undefined;
  disabled: boolean;
  onBind: (path: string, startImport: boolean) => void;
  onRevoke: () => void;
}) {
  const [chosen, setChosen] = useState(grant.path_prefixes[0] ?? "");
  const [custom, setCustom] = useState(false);
  const [target, setTarget] = useState(chosen);
  const path = custom ? target.trim().replace(/\/$/, "") : chosen;
  const inScope = withinDirectory(path, chosen);
  const existing = bindings?.find((item) => item.source_path === path);
  const linked = existing?.warehouse_authorization_id === grant.id;
  const pending = grant.status === "revocation_pending";
  const readable = canReadDirectory(grant);
  const allowed = !!bindings && !!chosen && inScope && !disabled && !linked;

  return (
    <div className="directory-grant">
      <div className="directory-meta">
        <Badge status={pending ? "pending" : "ok"}>{pending ? "撤销待重试" : readable ? "已授权" : "无读取权限"}</Badge>
        {grant.expires_at ? <span className="muted">{new Date(grant.expires_at).toLocaleDateString()} 到期</span> : null}
        <button className="warehouse-more" type="button" disabled={disabled} onClick={onRevoke}>{pending ? "重试撤销" : "撤销授权"}</button>
      </div>
      <div className="directory-choice">
        {readable && grant.path_prefixes.length > 1 ? (
          <div className="authorization-paths" role="group" aria-label="选择授权目录">
            {grant.path_prefixes.map((prefix) => (
              <button type="button" key={prefix} aria-pressed={chosen === prefix} onClick={() => { setChosen(prefix); setTarget(prefix); }}>
                {prefix}
              </button>
            ))}
          </div>
        ) : <strong className="directory-path">{grant.path_prefixes.join("、")}</strong>}
        {readable && (linked ? <span className="muted">已绑定</span> : (
          <button type="button" className="primary-button" disabled={!allowed} onClick={() => onBind(path, true)}>
            {existing ? "更新绑定并导入" : "绑定并导入"}
          </button>
        ))}
      </div>
      {readable ? <>
        <div className="directory-options">
          <button className="warehouse-more" type="button" aria-expanded={custom} onClick={() => setCustom(!custom)}>
            {custom ? "使用整个目录" : "指定子目录或文件"}
          </button>
          {!linked ? <button type="button" className="warehouse-more" disabled={!allowed} onClick={() => onBind(path, false)}>
            {existing ? "仅更新绑定" : "仅绑定"}
          </button> : null}
        </div>
        {custom ? <label className="field">要绑定的路径
          <input value={target} onChange={(event) => setTarget(event.target.value)} aria-invalid={!inScope} />
          {!inScope && <span role="alert">请输入所选目录内的路径。</span>}
        </label> : null}
      </> : null}
    </div>
  );
}
