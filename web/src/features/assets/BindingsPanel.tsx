import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { messageFor } from "../../api/client";
import type { Binding } from "../../api/endpoints/warehouse";
import { warehouseApi } from "../../api/endpoints/warehouse";
import type { TaskType } from "../../api/endpoints/tasks";
import { TASK_TYPE_LABELS } from "../../api/endpoints/tasks";
import { useCreateTaskFromBindingsMutation } from "../../api/queries/tasks";
import { useBindingsQuery, useCreateBindingMutation, useDeleteBindingMutation, useUpdateBindingMutation, warehouseKeys } from "../../api/queries/warehouse";
import { Badge, ConfirmDialog, DataTable, Drawer, EmptyState, ErrorState, LoadingState, formatRelative, useToast } from "../../ui";
import { WarehouseBrowser, type PickedPath } from "../warehouse/WarehouseBrowser";

type Confirm = { kind: "unbind"; binding: Binding } | { kind: "delete-index"; bindingIds: number[]; label: string } | null;

export function BindingsPanel({ kbId, appRoot, onTaskCreated }: { kbId: number; appRoot: string; onTaskCreated?: (taskId: number) => void }) {
  const toast = useToast();
  const bindings = useBindingsQuery(kbId);
  const create = useCreateBindingMutation(kbId);
  const update = useUpdateBindingMutation(kbId);
  const remove = useDeleteBindingMutation(kbId);
  const createTask = useCreateTaskFromBindingsMutation(kbId);
  const queryClient = useQueryClient();
  const authorizations = useQuery({ queryKey: ["kbs", kbId, "warehouse-authorizations"], queryFn: () => warehouseApi.authorizations.list(kbId) });
  const [picking, setPicking] = useState(false);
  const [paths, setPaths] = useState<Record<string, string>>({});
  const [confirm, setConfirm] = useState<Confirm>(null);
  const authorizationCreateKey = useRef<string | null>(null);

  const rows = bindings.data ?? [];
  const enabledCount = rows.filter((binding) => binding.enabled).length;

  async function bind(picked: PickedPath) {
    try {
      const binding = await create.mutateAsync({ source_path: picked.path, scope_type: picked.scope, credential_id: picked.access.credentialId ?? null });
      setPicking(false);
      toast.success(`已绑定 ${binding.source_path}`);
    } catch (cause) {
      toast.error(messageFor(cause, "绑定失败"));
    }
  }

  async function startWarehouseAuthorization() {
    try {
      authorizationCreateKey.current ??= crypto.randomUUID();
      const request = await warehouseApi.authorizations.create(kbId, ["asset:read"], authorizationCreateKey.current);
      authorizationCreateKey.current = null;
      window.location.assign(request.authorization_url);
    } catch (cause) {
      toast.error(messageFor(cause, "创建 Warehouse 授权请求失败"));
    }
  }

  async function bindAuthorizedPath(authorizationId: string, defaultPath: string) {
    const sourcePath = (paths[authorizationId] ?? defaultPath).trim();
    try {
      const binding = await create.mutateAsync({ source_path: sourcePath, scope_type: "auto", warehouse_authorization_id: authorizationId });
      toast.success(`已绑定 ${binding.source_path}`);
      await queryClient.invalidateQueries({ queryKey: ["kbs", kbId, "warehouse-authorizations"] });
    } catch (cause) {
      toast.error(messageFor(cause, "绑定 Warehouse 路径失败"));
    }
  }

  async function revokeAuthorization(authorizationId: string) {
    try {
      await warehouseApi.authorizations.revoke(kbId, authorizationId);
      toast.success("Warehouse 授权已撤销");
    } catch (cause) {
      toast.error(messageFor(cause, "撤销 Warehouse 授权失败"));
    } finally {
      await queryClient.invalidateQueries({ queryKey: ["kbs", kbId, "warehouse-authorizations"] });
      await queryClient.invalidateQueries({ queryKey: warehouseKeys.bindings(kbId) });
    }
  }

  async function runTask(type: TaskType, bindingIds: number[], label: string) {
    if (type === "delete") {
      setConfirm({ kind: "delete-index", bindingIds, label });
      return;
    }
    await submitTask(type, bindingIds);
  }

  async function submitTask(type: TaskType, bindingIds: number[]) {
    try {
      const task = await createTask.mutateAsync({ type, payload: { binding_ids: bindingIds } });
      toast.success(`${TASK_TYPE_LABELS[type]}任务 #${task.id} 已创建`);
      onTaskCreated?.(task.id);
    } catch (cause) {
      toast.error(messageFor(cause, "创建任务失败"));
    }
  }

  async function toggle(binding: Binding, enabled: boolean) {
    try {
      await update.mutateAsync({ bindingId: binding.id, payload: { enabled } });
    } catch (cause) {
      toast.error(messageFor(cause, "更新绑定失败"));
    }
  }

  async function onConfirm() {
    if (!confirm) return;
    try {
      if (confirm.kind === "unbind") {
        await remove.mutateAsync(confirm.binding.id);
        toast.success("已解绑");
      } else {
        await submitTask("delete", confirm.bindingIds);
      }
    } catch (cause) {
      toast.error(messageFor(cause, "操作失败"));
    } finally {
      setConfirm(null);
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <h2>Warehouse 绑定</h2>
        <div className="actions">
          <button type="button" className="outline-button" onClick={() => void runTask("import", [], "全部启用绑定")} disabled={!enabledCount || createTask.isPending}>
            导入全部启用绑定
          </button>
          <button type="button" className="outline-button" onClick={() => void runTask("reindex", [], "全部启用绑定")} disabled={!enabledCount || createTask.isPending}>
            重建全部
          </button>
          <button type="button" className="primary-button" onClick={() => setPicking(true)}>
            绑定新路径
          </button>
        </div>
      </div>
      <p className="muted">绑定是知识库与 Warehouse 目录/文件的长期关系，使用读凭证；之后可按绑定批量导入、重建或删除索引。</p>
      <div className="panel-subsection">
        <div className="panel-heading">
          <div><h3>Warehouse 目录授权</h3><p className="muted">Knowledge 发起请求，随后在 Warehouse 登录并选择目录。批准后可在这里绑定授权范围内的目录或文件。</p></div>
          <button type="button" className="primary-button" onClick={() => void startWarehouseAuthorization()}>连接 Warehouse 目录</button>
        </div>
        {authorizations.isError ? <ErrorState error={authorizations.error} fallback="加载 Warehouse 授权失败" onRetry={() => void authorizations.refetch()} /> : null}
        {authorizations.data?.items.filter((item) => item.status === "active" || item.status === "revocation_pending").map((authorization) => (
          <div className="authorization-row" key={authorization.id}>
            <div>
              <strong>{authorization.status === "active" ? "授权目录" : "撤销待重试"}</strong>
              {authorization.status === "active" && authorization.path_prefixes.length > 1 ? (
                <div className="authorization-paths" role="group" aria-label="选择授权目录">
                  {authorization.path_prefixes.map((prefix) => (
                    <button
                      key={prefix}
                      type="button"
                      aria-pressed={(paths[authorization.id] ?? authorization.path_prefixes[0]) === prefix}
                      onClick={() => setPaths((current) => ({ ...current, [authorization.id]: prefix }))}
                    >
                      {prefix}
                    </button>
                  ))}
                </div>
              ) : <span className="muted">{authorization.path_prefixes.join("、")}</span>}
              <span className="muted">范围 {authorization.scopes.join("、")} · 到期 {new Date(authorization.expires_at ?? authorization.request_expires_at).toLocaleDateString()}</span>
            </div>
            <div className="actions">
              {authorization.status === "active" ? <>
                <label className="field compact-field">
                  <span>要绑定的路径</span>
                  <input value={paths[authorization.id] ?? authorization.path_prefixes[0] ?? ""} onChange={(event) => setPaths((current) => ({ ...current, [authorization.id]: event.target.value }))} />
                </label>
                <button type="button" className="outline-button" disabled={create.isPending} onClick={() => void bindAuthorizedPath(authorization.id, authorization.path_prefixes[0] ?? "")}>绑定授权路径</button>
              </> : null}
              <button type="button" className="outline-button" onClick={() => void revokeAuthorization(authorization.id)}>撤销</button>
            </div>
          </div>
        ))}
        {authorizations.data && !authorizations.data.items.some((item) => item.status === "active" || item.status === "revocation_pending") ? <p className="muted">还没有可用授权。开始授权后会跳转到 Warehouse，由你确认可访问目录。</p> : null}
      </div>
      {bindings.isLoading ? <LoadingState /> : null}
      {bindings.isError ? <ErrorState error={bindings.error} fallback="加载绑定失败" onRetry={() => void bindings.refetch()} /> : null}
      {bindings.data ? (
        <DataTable
          rows={rows}
          rowKey={(binding) => binding.id}
          empty={
            <EmptyState
              title="还没有绑定"
              description="可以通过上方的目录授权连接 Warehouse，再绑定获准范围内的路径。"
              action={
                <div className="actions">
                  <button type="button" className="primary-button" onClick={() => setPicking(true)}>
                    绑定新路径
                  </button>
                  <Link className="text-link" to="/warehouse">
                    去配置凭证 →
                  </Link>
                </div>
              }
            />
          }
          columns={[
            {
              key: "path",
              header: "路径",
              render: (binding) => (
                <div>
                  <span className="mono ellipsis">{binding.source_path}</span>
                  <span className="muted">
                    {binding.scope_type} · {binding.warehouse_authorization_id ? "Warehouse 授权" : binding.credential_key_id ? `读凭证 ${binding.credential_key_id}` : "未关联凭证"}
                  </span>
                </div>
              ),
            },
            {
              key: "enabled",
              header: "启用",
              width: "70px",
              render: (binding) => (
                <input type="checkbox" checked={binding.enabled} onChange={(event) => void toggle(binding, event.target.checked)} aria-label={`启用 ${binding.source_path}`} />
              ),
            },
            {
              key: "sync",
              header: "同步",
              width: "120px",
              render: (binding) => <Badge status={binding.enabled ? binding.sync_status : "disabled"} title={binding.status_reason ?? undefined} />,
            },
            { key: "docs", header: "文档 / Chunk", width: "110px", align: "right", render: (binding) => `${binding.document_count} / ${binding.chunk_count}` },
            {
              key: "task",
              header: "最近任务",
              width: "150px",
              render: (binding) =>
                binding.latest_task_id ? (
                  <span>
                    <Badge status={binding.latest_task_status} /> <span className="muted">#{binding.latest_task_id} · {formatRelative(binding.latest_task_finished_at ?? binding.last_imported_at)}</span>
                  </span>
                ) : (
                  <span className="muted">—</span>
                ),
            },
            {
              key: "actions",
              header: "",
              width: "260px",
              align: "right",
              render: (binding) => (
                <div className="actions">
                  <button type="button" className="outline-button" onClick={() => void runTask("import", [binding.id], binding.source_path)} disabled={!binding.enabled}>
                    导入
                  </button>
                  <button type="button" className="outline-button" onClick={() => void runTask("reindex", [binding.id], binding.source_path)} disabled={!binding.enabled}>
                    重建
                  </button>
                  <button type="button" className="outline-button" onClick={() => void runTask("delete", [binding.id], binding.source_path)}>
                    删除索引
                  </button>
                  <button type="button" className="outline-button" onClick={() => setConfirm({ kind: "unbind", binding })} aria-label={`解绑 ${binding.source_path}`}>
                    解绑
                  </button>
                </div>
              ),
            },
          ]}
        />
      ) : null}
      <Drawer open={picking} title="选择要绑定的目录或文件" onClose={() => setPicking(false)} width={760}>
        <WarehouseBrowser initialPath={appRoot} onPick={(picked) => void bind(picked)} pickLabel="绑定此目录" />
      </Drawer>
      <ConfirmDialog
        open={confirm !== null}
        title={confirm?.kind === "unbind" ? "解绑源路径？" : "按绑定源删除索引？"}
        description={
          confirm?.kind === "unbind"
            ? "解绑后不会删除 Warehouse 原文件，但后续不会继续从该路径导入。"
            : `将为 ${confirm?.kind === "delete-index" ? confirm.bindingIds.length || enabledCount : 0} 个绑定源创建删除任务并清理对应已索引文档；Warehouse 原文件不会被删除。`
        }
        confirmLabel={confirm?.kind === "unbind" ? "解绑" : "创建删除任务"}
        danger
        busy={remove.isPending || createTask.isPending}
        onConfirm={() => void onConfirm()}
        onCancel={() => setConfirm(null)}
      />
    </section>
  );
}
