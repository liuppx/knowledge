import { useState } from "react";
import { Link } from "react-router-dom";

import { messageFor } from "../../api/client";
import { canReadDirectory, type Binding } from "../../api/endpoints/warehouse";
import type { TaskType } from "../../api/endpoints/tasks";
import { TASK_TYPE_LABELS } from "../../api/endpoints/tasks";
import { useCreateTaskFromBindingsMutation } from "../../api/queries/tasks";
import { useBindingsQuery, useDeleteBindingMutation, useUpdateBindingMutation, useWarehouseAuthorizations } from "../../api/queries/warehouse";
import { Badge, ConfirmDialog, ErrorState, LoadingState, formatRelative, useToast } from "../../ui";
import { WarehouseDirectories } from "../warehouse/WarehouseDirectories";

type Confirm = { kind: "unbind" | "delete-index"; binding: Binding } | null;

export function BindingsPanel({ kbId, onTaskCreated }: { kbId: number; onTaskCreated: (taskId: number) => void }) {
  const toast = useToast();
  const bindings = useBindingsQuery(kbId);
  const grants = useWarehouseAuthorizations(kbId);
  const update = useUpdateBindingMutation(kbId);
  const remove = useDeleteBindingMutation(kbId);
  const createTask = useCreateTaskFromBindingsMutation(kbId);
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const rows = bindings.data ?? [];
  const readableIds = new Set(grants.data?.filter(canReadDirectory).map((grant) => grant.id));
  const canRead = (binding: Binding) => !!binding.warehouse_authorization_id && readableIds.has(binding.warehouse_authorization_id);
  const enabledIds = rows.filter((binding) => binding.enabled && canRead(binding)).map((binding) => binding.id);

  async function submitTask(type: TaskType, bindingIds: number[], justBound = false) {
    try {
      const task = await createTask.mutateAsync({ type, payload: { binding_ids: bindingIds } });
      toast.success(`${TASK_TYPE_LABELS[type]}任务 #${task.id} 已创建`);
      onTaskCreated(task.id);
    } catch (cause) {
      toast.error((justBound ? "路径已绑定，可在「已绑定的资料」中重试导入。" : "") + messageFor(cause, "创建任务失败"));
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
        await submitTask("delete", [confirm.binding.id]);
      }
    } catch (cause) {
      toast.error(messageFor(cause, "操作失败"));
    } finally {
      setConfirm(null);
    }
  }

  return (
    <>
      <WarehouseDirectories kbId={kbId} bindings={bindings.data} grants={grants} busy={createTask.isPending}
        onImport={(id) => submitTask("import", [id], true)} />
      {bindings.isLoading ? <LoadingState label="正在读取已绑定的路径…" /> : null}
      {bindings.isError ? <ErrorState error={bindings.error} fallback="加载绑定失败" onRetry={() => void bindings.refetch()} /> : null}
      {rows.length ? (
        <section className="panel">
          <div className="panel-heading bindings-heading">
            <h2>已绑定的资料</h2>
            {enabledIds.length > 1 ? <div className="actions">
              <button type="button" onClick={() => void submitTask("import", enabledIds)} disabled={createTask.isPending}>导入全部可用资料</button>
              <button type="button" onClick={() => void submitTask("reindex", enabledIds)} disabled={createTask.isPending}>重建全部可用资料</button>
            </div> : null}
          </div>
          {rows.map((binding) => {
            const expanded = expandedId === binding.id;
            const unavailable = !canRead(binding);
            const searchable = binding.searchable_document_count ?? 0;
            const disabled = !binding.enabled || unavailable || binding.active_task_count > 0 || createTask.isPending || update.isPending;
            return (
              <div className="binding-item" key={binding.id}>
                <div className="binding-summary">
                  <div>
                    <strong className="directory-path">{binding.source_path}</strong>
                    <div className="binding-state">
                      <Badge status={binding.enabled ? binding.sync_status : "disabled"} title={binding.status_reason ?? undefined} />
                      {grants.isSuccess && unavailable ? <span>请重新连接目录</span> :
                        <span>{binding.document_count} 篇文档{searchable > 0 ? ` · ${searchable} 篇可检索` : binding.document_count > 0 && binding.sync_status === "pending_sync" ? " · 请导入以补齐检索索引" : ""}</span>}
                    </div>
                  </div>
                  <div className="actions">
                    {searchable > 0 ? <Link className="primary-button kb-action-link" to={`/knowledge/${kbId}/search`}>立即检索</Link> : null}
                    <button type="button" className={searchable > 0 ? "outline-button" : "primary-button"} disabled={disabled}
                      onClick={() => void submitTask("import", [binding.id])}>{searchable > 0 ? "更新导入" : "导入"}</button>
                    <button type="button" aria-expanded={expanded} aria-label={`管理 ${binding.source_path}`}
                      onClick={() => setExpandedId(expanded ? null : binding.id)}>{expanded ? "收起" : "管理"}</button>
                  </div>
                </div>
                {expanded ? <div className="binding-manage">
                  <div className="binding-state">
                    <span>{binding.scope_type === "directory" ? "目录" : "文件"} · {binding.chunk_count} 个文本块</span>
                    {binding.latest_task_id ? <>
                      <span>最近任务 #{binding.latest_task_id}</span>
                      <Badge status={binding.latest_task_status} />
                      <span>{formatRelative(binding.latest_task_finished_at ?? binding.last_imported_at)}</span>
                    </> : null}
                  </div>
                  <div className="actions">
                    <label>
                      <input type="checkbox" checked={binding.enabled} disabled={update.isPending}
                        onChange={(event) => void toggle(binding, event.target.checked)} aria-label={`启用 ${binding.source_path}`} />
                      启用
                    </label>
                    <button type="button" disabled={disabled} onClick={() => void submitTask("reindex", [binding.id])}>重建索引</button>
                    <button type="button" onClick={() => setConfirm({ kind: "delete-index", binding })}>删除索引</button>
                    <button type="button" onClick={() => setConfirm({ kind: "unbind", binding })} aria-label={`解绑 ${binding.source_path}`}>解绑</button>
                  </div>
                </div> : null}
              </div>
            );
          })}
        </section>
      ) : null}
      <ConfirmDialog
        open={confirm !== null}
        title={confirm?.kind === "unbind" ? "解绑这条路径？" : "删除这条路径的索引？"}
        description={
          confirm?.kind === "unbind"
            ? `解绑后会停止从 ${confirm.binding.source_path} 导入。Warehouse 原文件会保留。`
            : `将清理 ${confirm?.binding.source_path} 下已索引的文档。Warehouse 原文件会保留。`
        }
        confirmLabel={confirm?.kind === "unbind" ? "解绑" : "创建删除任务"}
        danger
        busy={remove.isPending || createTask.isPending}
        onConfirm={() => void onConfirm()}
        onCancel={() => setConfirm(null)}
      />
    </>
  );
}
