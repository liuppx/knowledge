import { Link } from "react-router-dom";

import { messageFor } from "../../api/client";
import { RETRYABLE_TASK_STATUSES, TASK_TYPE_LABELS, describeTaskQueue, isTaskActive, type Task } from "../../api/endpoints/tasks";
import { useCancelTaskMutation, useKbTasks, useRetryTaskMutation, useTaskItemsQuery } from "../../api/queries/tasks";
import { Badge, DataTable, Drawer, EmptyState, ErrorState, LoadingState, formatDateTime, formatDuration, useToast } from "../../ui";

type Props = { kbId: number; selectedTaskId: number | null; onSelectTask: (taskId: number | null) => void };

export function TasksPanel({ kbId, selectedTaskId, onSelectTask }: Props) {
  const toast = useToast();
  const tasks = useKbTasks(kbId);
  const retry = useRetryTaskMutation();
  const cancel = useCancelTaskMutation();

  const selected = tasks.kbTasks.find((task) => task.id === selectedTaskId) ?? null;

  async function act(action: "retry" | "cancel", task: Task) {
    try {
      const updated = action === "retry" ? await retry.mutateAsync(task.id) : await cancel.mutateAsync(task.id);
      toast.success(action === "retry" ? `任务 #${task.id} 已重新排队` : `任务 #${updated.id} ${updated.status === "canceled" ? "已取消" : "取消中"}`);
    } catch (cause) {
      toast.error(messageFor(cause, "操作失败"));
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <h2>任务</h2>
        <div className="actions">
          {tasks.hasActive ? <Badge status="running">有任务进行中，每 3 秒刷新</Badge> : null}
        </div>
      </div>
      <Link className="warehouse-more" to={`/knowledge/${kbId}/assets?tab=bindings`}>从已授权目录导入</Link>
      {tasks.isLoading ? <LoadingState /> : null}
      {tasks.isError ? <ErrorState error={tasks.error} fallback="加载任务失败" onRetry={() => void tasks.refetch()} /> : null}
      {tasks.data ? (
        <DataTable
          rows={tasks.kbTasks}
          rowKey={(task) => task.id}
          selectedKey={selectedTaskId}
          onRowClick={(task) => onSelectTask(task.id)}
          empty={<EmptyState title="还没有任务" description="在「绑定」中选择已授权的目录并导入。" />}
          columns={[
            { key: "id", header: "#", width: "70px", render: (task) => task.id },
            { key: "type", header: "类型", width: "110px", render: (task) => TASK_TYPE_LABELS[task.task_type] ?? task.task_type },
            {
              key: "status",
              header: "状态",
              width: "220px",
              render: (task) => (
                <div>
                  <Badge status={task.status} />
                  <span className="muted" style={{ display: "block", marginTop: 2 }}>
                    {describeTaskQueue(task)}
                    {task.last_stage && isTaskActive(task.status) ? ` · ${task.last_stage}` : ""}
                  </span>
                </div>
              ),
            },
            { key: "paths", header: "来源", render: (task) => <span className="mono ellipsis" title={task.source_paths.join(", ")}>{task.source_paths.join(", ") || "—"}</span> },
            { key: "created", header: "创建", width: "160px", render: (task) => formatDateTime(task.created_at) },
            { key: "duration", header: "耗时", width: "90px", align: "right", render: (task) => formatDuration(task.run_duration_ms) },
            {
              key: "actions",
              header: "",
              width: "130px",
              align: "right",
              render: (task) => (
                <div className="actions" onClick={(event) => event.stopPropagation()}>
                  {task.cancelable ? (
                    <button type="button" className="outline-button" onClick={() => void act("cancel", task)} disabled={cancel.isPending}>
                      {task.status === "cancel_requested" ? "取消中" : "取消"}
                    </button>
                  ) : null}
                  {RETRYABLE_TASK_STATUSES.has(task.status) ? (
                    <button type="button" className="outline-button" onClick={() => void act("retry", task)} disabled={retry.isPending} aria-label={`重试任务 ${task.id}`}>
                      重试
                    </button>
                  ) : null}
                </div>
              ),
            },
          ]}
        />
      ) : null}
      <TaskDrawer task={selected} onClose={() => onSelectTask(null)} />
    </section>
  );
}

function TaskDrawer({ task, onClose }: { task: Task | null; onClose: () => void }) {
  const active = task ? isTaskActive(task.status) : false;
  const searchable = Number(task?.stats_json?.searchable_evidence_count ?? 0);
  const items = useTaskItemsQuery(task?.id ?? null, active);
  return (
    <Drawer open={task !== null} title={task ? `任务 #${task.id} · ${TASK_TYPE_LABELS[task.task_type] ?? task.task_type}` : ""} onClose={onClose} width={760}>
      {task ? (
        <>
          {searchable > 0 && (task.status === "succeeded" || task.status === "partial_success") ? (
            <div className="panel-heading">
              <div>
                <strong>已有资料可检索</strong>
                <p className="muted">已生成 {searchable} 条资料片段</p>
              </div>
              <Link className="primary-button kb-action-link" to={`/knowledge/${task.kb_id}/search`}>立即检索</Link>
            </div>
          ) : null}
          <dl className="detail-grid">
            <div>
              <dt>状态</dt>
              <dd>
                <Badge status={task.status} /> <span className="muted">{describeTaskQueue(task)}</span>
              </dd>
            </div>
            <div>
              <dt>阶段</dt>
              <dd>{task.last_stage ?? "—"}</dd>
            </div>
            <div>
              <dt>创建 / 开始 / 结束</dt>
              <dd>
                {formatDateTime(task.created_at)} / {formatDateTime(task.started_at)} / {formatDateTime(task.finished_at)}
              </dd>
            </div>
            <div>
              <dt>等待 / 执行耗时</dt>
              <dd>
                {formatDuration(task.wait_duration_ms)} / {formatDuration(task.run_duration_ms)}
              </dd>
            </div>
            <div>
              <dt>Worker</dt>
              <dd>{task.claimed_by ?? "—"} {task.heartbeat_at ? <span className="muted">· 心跳 {formatDateTime(task.heartbeat_at)}</span> : null}</dd>
            </div>
            <div>
              <dt>来源</dt>
              <dd className="mono">{task.source_paths.join(", ") || "—"}</dd>
            </div>
          </dl>
          {task.error_message ? (
            <p className="alert" role="alert">
              {task.error_message}
            </p>
          ) : null}
          {task.stats_json && Object.keys(task.stats_json).length ? <details><summary>任务统计</summary><pre className="pre-json">{JSON.stringify(task.stats_json, null, 2)}</pre></details> : null}
          <h3 style={{ margin: "16px 0 8px" }}>文件明细</h3>
          {items.isLoading ? <LoadingState /> : null}
          {items.isError ? <ErrorState error={items.error} fallback="加载明细失败" /> : null}
          {items.data ? (
            <DataTable
              dense
              rows={items.data}
              rowKey={(item) => item.id}
              empty={<p className="muted state-row">暂无文件明细。</p>}
              columns={[
                { key: "file", header: "文件", render: (item) => <span className="ellipsis" title={item.source_path}>{item.file_name || item.source_path}</span> },
                { key: "status", header: "状态", width: "100px", render: (item) => <Badge status={item.status} /> },
                { key: "stage", header: "阶段", width: "110px", render: (item) => item.stage ?? "—" },
                { key: "chunks", header: "Chunk", width: "70px", align: "right", render: (item) => item.processed_chunks ?? 0 },
                { key: "duration", header: "耗时", width: "90px", align: "right", render: (item) => formatDuration(item.duration_ms) },
                { key: "message", header: "说明", render: (item) => <span className="muted">{[item.error_type, item.message].filter(Boolean).join(" · ") || "—"}</span> },
              ]}
            />
          ) : null}
        </>
      ) : null}
    </Drawer>
  );
}
