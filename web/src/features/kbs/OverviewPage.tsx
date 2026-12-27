import { useState, type ReactNode } from "react";
import { ArrowRight, Settings, Trash2 } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";

import { useKbQuery, useKbWorkbenchQuery } from "../../api/queries/kbs";
import { useCurrentReleaseQuery } from "../../api/queries/releases";
import type { Schema } from "../../api/types";
import { useKbId } from "../../app/kbRoute";
import { Badge, DataTable, ErrorState, LoadingState, formatDateTime, formatRelative } from "../../ui";
import { KbManageDialogs } from "./KbManageDialogs";

export function OverviewPage() {
  const kbId = useKbId();
  const navigate = useNavigate();
  const workbench = useKbWorkbenchQuery(kbId);
  const kb = useKbQuery(kbId);
  const release = useCurrentReleaseQuery(kbId);
  const [dialog, setDialog] = useState<"edit" | "delete" | null>(null);

  if (workbench.isLoading) return <LoadingState />;
  if (workbench.isError || !workbench.data) return <ErrorState error={workbench.error} fallback="加载知识库概览失败" onRetry={() => void workbench.refetch()} />;
  const data = workbench.data;
  const counts = data.binding_status_counts;

  return (
    <>
      <header className="page-header kb-overview-header">
        <div>
          <h1>{data.kb_name}</h1>
          {data.kb_description ? <p className="muted">{data.kb_description}</p> : null}
        </div>
        <div className="actions">
          <Badge status={data.kb_status} />
          <button type="button" className="outline-button" onClick={() => setDialog("edit")} disabled={!kb.data}>
            <Settings size={15} /> 设置
          </button>
          <button type="button" className="outline-button" onClick={() => setDialog("delete")} disabled={!kb.data} aria-label="删除知识库">
            <Trash2 size={15} />
          </button>
        </div>
      </header>

      {release.isPending ? <LoadingState label="正在读取发布状态…" /> : null}
      {release.isError ? <ErrorState error={release.error} fallback="加载发布信息失败" onRetry={() => void release.refetch()} /> : null}
      {release.isSuccess ? (
        <NextStep kbId={kbId} workflow={data.workflow} release={release.data} />
      ) : null}

      <div className="metric-grid">
        <Metric label="绑定目录" value={data.stats.bindings_count} />
        <Metric label="文档" value={data.stats.documents_count} />
        <Metric label="Chunk" value={data.stats.chunks_count} />
        <Metric label="最近任务" value={<Badge status={data.stats.latest_task_status} />} hint={formatRelative(data.stats.latest_task_finished_at)} />
      </div>

      <div className={release.data ? "two-column" : undefined}>
        {release.data ? (
          <section className="panel">
            <div className="panel-heading">
              <h2>当前发布</h2>
              <Link className="text-link" to={`/knowledge/${kbId}/release`}>发布与授权</Link>
            </div>
            <dl className="detail-grid">
              <div>
                <dt>版本</dt>
                <dd>
                  <strong>{release.data.release.version}</strong> <Badge status={release.data.release.status} />
                </dd>
              </div>
              <div>
                <dt>发布时间</dt>
                <dd>{formatDateTime(release.data.release.published_at)}</dd>
              </div>
              <div>
                <dt>知识项</dt>
                <dd>{release.data.items?.length ?? 0}</dd>
              </div>
              <div>
                <dt>说明</dt>
                <dd className="muted">{release.data.release.release_note || "—"}</dd>
              </div>
            </dl>
          </section>
        ) : null}

        <section className="panel">
          <div className="panel-heading">
            <h2>绑定状态</h2>
            <Link className="text-link" to={`/knowledge/${kbId}/assets`}>
              资产与导入 →
            </Link>
          </div>
          <div className="chip-row">
            <span>共 {counts.total}</span>
            <span>启用 {counts.enabled}</span>
            <span>已索引 {counts.indexed}</span>
            <span>同步中 {counts.syncing}</span>
            <span>待同步 {counts.pending_sync}</span>
            <span>失败 {counts.failed}</span>
          </div>
          <DataTable
            dense
            rows={data.bindings}
            rowKey={(binding) => binding.id}
            empty={<p className="muted state-row">还没有绑定 Warehouse 目录。</p>}
            columns={[
              { key: "path", header: "路径", render: (binding) => <span className="mono ellipsis">{binding.source_path}</span> },
              { key: "sync", header: "同步", render: (binding) => <Badge status={binding.enabled ? binding.sync_status : "disabled"} />, width: "110px" },
              { key: "docs", header: "文档", render: (binding) => binding.document_count, width: "70px", align: "right" },
            ]}
          />
        </section>
      </div>

      <section className="panel">
        <h2>最近任务</h2>
        <DataTable
          rows={data.recent_tasks}
          rowKey={(task) => task.id}
          onRowClick={(task) => navigate(`/knowledge/${kbId}/assets?task=${task.id}`)}
          empty={<p className="muted state-row">还没有导入任务。</p>}
          columns={[
            { key: "id", header: "#", render: (task) => task.id, width: "70px" },
            { key: "type", header: "类型", render: (task) => task.task_type, width: "160px" },
            { key: "status", header: "状态", render: (task) => <Badge status={task.status} />, width: "120px" },
            { key: "paths", header: "来源", render: (task) => <span className="muted ellipsis">{task.source_paths.join(", ") || "—"}</span> },
            { key: "finished", header: "完成时间", render: (task) => formatDateTime(task.finished_at ?? task.created_at), width: "180px" },
          ]}
        />
      </section>

      <KbManageDialogs
        editing={dialog === "edit" ? (kb.data ?? null) : null}
        deleting={dialog === "delete" ? (kb.data ?? null) : null}
        onClose={() => setDialog(null)}
        onDeleted={() => navigate("/knowledge", { replace: true })}
      />
    </>
  );
}

const STEPS = [
  { id: "sources", label: "接入资料" },
  { id: "evidence", label: "整理资料片段" },
  { id: "review", label: "整理知识" },
  { id: "release", label: "发布与授权" },
] as const;

function nextUnpublishedStep(workflow: Schema<"KBWorkflowResponse">) {
  if (workflow.has_publishable_content) {
    return { stage: "release", title: "发布第一个版本", detail: "将已整理的知识固化为版本，再授权团队应用或智能体读取。", path: "release" };
  }
  if (workflow.has_pending_candidates) {
    return { stage: "review", title: "审核候选知识", detail: "核对候选内容和所引用的资料片段，确认后形成正式知识项。", path: "production?tab=candidates" };
  }
  if (workflow.has_evidence) {
    return { stage: "review", title: "立即检索", detail: "资料已可检索。输入关键词或问题，查看命中的原文和出处。", path: "search" };
  }
  if (workflow.has_scanned_assets) {
    return { stage: "evidence", title: "整理资料片段", detail: "选择一个来源或文件，从资料中生成可检索的文本片段。", path: "production?tab=evidence" };
  }
  if (workflow.has_enabled_sources) {
    return { stage: "sources", title: "扫描资料来源", detail: "打开来源列表并点击「扫描」，将目录或文件登记为可处理的资产。", path: "assets?tab=sources" };
  }
  return { stage: "sources", title: "导入资料", detail: "连接 Warehouse 目录，选择「绑定并导入」。导入成功后即可检索原文。", path: "assets?tab=bindings" };
}

function NextStep({ kbId, workflow, release }: {
  kbId: number;
  workflow: Schema<"KBWorkflowResponse">;
  release: Schema<"ReleaseDetailResponse"> | null;
}) {
  const step = release
    ? release.items?.length
      ? { title: "检索已发布的知识", detail: "输入一个真实问题，查看命中的知识和原文引用。", path: "search" }
      : { title: "查看发布与授权", detail: "查看当前版本的内容，管理可以读取此版本的服务。", path: "release" }
    : nextUnpublishedStep(workflow);
  const base = `/knowledge/${kbId}`;

  return (
    <section className="panel kb-start kb-next-step" aria-labelledby="kb-next-heading">
      <div className="kb-next-action">
        <div>
          <h2 id="kb-next-heading">{release ? "继续使用知识库" : "下一步"}</h2>
          <p>{step.detail}</p>
        </div>
        <Link className="primary-button kb-action-link" to={`${base}/${step.path}`}>
          {step.title} <ArrowRight size={16} aria-hidden="true" />
        </Link>
      </div>
      {"stage" in step ? (
        <ol className="kb-workflow" aria-label="从资料到发布">
          {STEPS.map(({ id, label }) => (
            <li key={id} aria-current={id === step.stage ? "step" : undefined}>{label}</li>
          ))}
        </ol>
      ) : null}
      {!release ? (
        <div className="kb-alternatives">
          <Link className="text-link" to={`${base}/production?tab=items`}>手工录入知识</Link>
          <Link className="text-link" to={`${base}/ontology`}>维护对象与关系</Link>
          {workflow.has_evidence && step.path !== "search" ? <Link className="text-link" to={`${base}/search`}>立即检索</Link> : null}
          {workflow.has_evidence ? <Link className="text-link" to={`${base}/production?tab=evidence`}>生成候选知识</Link> :
            <Link className="text-link" to={`${base}/assets?tab=sources`}>添加其他来源</Link>}
        </div>
      ) : null}
    </section>
  );
}

function Metric({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="metric">
      <strong>{value}</strong>
      <span>
        {label}
        {hint && hint !== "—" ? ` · ${hint}` : ""}
      </span>
    </div>
  );
}
