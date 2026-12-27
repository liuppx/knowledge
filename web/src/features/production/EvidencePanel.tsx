import { useState } from "react";

import { messageFor } from "../../api/client";
import { evidenceTypeLabel, type Scope } from "../../api/endpoints/production";
import { useBuildEvidenceMutation, useEvidenceDetailQuery, useEvidenceQuery, useGenerateCandidatesMutation, useReindexUnitsMutation } from "../../api/queries/production";
import { Badge, DataTable, Drawer, EmptyState, ErrorState, LoadingState, formatDateTime, useToast } from "../../ui";
import { ScopePicker } from "./ScopePicker";

export function excerpt(text: string, max = 160): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > max ? `${clean.slice(0, max)}…` : clean;
}

type Props = { kbId: number; initialScope?: Scope | null; selectedEvidenceId: number | null; onSelectEvidence: (id: number | null) => void; onCandidatesGenerated: () => void };

export function EvidencePanel({ kbId, initialScope = null, selectedEvidenceId, onSelectEvidence, onCandidatesGenerated }: Props) {
  const toast = useToast();
  const [scope, setScope] = useState<Scope | null>(initialScope);
  const [vectorStatus, setVectorStatus] = useState("");
  const [evidenceType, setEvidenceType] = useState("");
  const filters = {
    source_id: scope?.kind === "source" ? scope.id : null,
    asset_id: scope?.kind === "asset" ? scope.id : null,
    vector_status: vectorStatus || null,
    evidence_type: evidenceType.trim() || null,
  };
  const evidence = useEvidenceQuery(kbId, filters);
  const detail = useEvidenceDetailQuery(kbId, selectedEvidenceId);
  const build = useBuildEvidenceMutation(kbId);
  const generate = useGenerateCandidatesMutation(kbId);
  const reindex = useReindexUnitsMutation(kbId);

  async function runBuild() {
    if (!scope) return;
    try {
      const result = await build.mutateAsync(scope);
      toast.success(`已生成 ${result.built_evidence_count} 条资料片段（处理 ${result.processed_asset_count} 个文件，跳过 ${result.skipped_asset_count}${result.failed_asset_ids?.length ? `，失败 ${result.failed_asset_ids.length}` : ""}）`);
    } catch (cause) {
      toast.error(messageFor(cause, "生成资料片段失败"));
    }
  }

  async function runGenerate() {
    if (!scope) return;
    try {
      const result = await generate.mutateAsync(scope);
      toast.success(`已生成 ${result.created_count} 条候选（复用 ${result.reused_count}），请到「候选审核」处理`);
      onCandidatesGenerated();
    } catch (cause) {
      toast.error(messageFor(cause, "生成候选失败"));
    }
  }

  async function runReindex() {
    try {
      const result = await reindex.mutateAsync();
      const weaviate = result.weaviate ? ` · Weaviate ${String(result.weaviate.status ?? "")}` : "";
      toast.success(`单元向量已回填：新增 ${result.indexed}，未变更 ${result.skipped}${weaviate}`);
    } catch (cause) {
      toast.error(messageFor(cause, "回填失败"));
    }
  }

  return (
    <section className="panel">
      <div className="panel-heading">
        <h2>资料片段</h2>
        <button type="button" className="outline-button" onClick={() => void runReindex()} disabled={reindex.isPending} title="为混合检索回填单元级向量（幂等）">
          {reindex.isPending ? "回填中…" : "回填向量索引"}
        </button>
      </div>
      <p className="muted">资料片段是从文件内容中整理出的可检索文本。绑定导入会自动生成，手动添加的来源需要先扫描，再按来源或文件生成片段。你可以直接检索片段，也可以据此整理候选知识。</p>
      <div className="toolbar">
        <ScopePicker kbId={kbId} value={scope} onChange={setScope} />
        <div className="actions">
          <button type="button" className="primary-button" onClick={() => void runBuild()} disabled={!scope || build.isPending}>
            {build.isPending ? "生成中…" : "生成资料片段"}
          </button>
          <button type="button" className="outline-button" onClick={() => void runGenerate()} disabled={!scope || !evidence.data?.length || generate.isPending} title={!evidence.data?.length ? "先生成资料片段" : undefined}>
            {generate.isPending ? "生成中…" : "生成候选"}
          </button>
        </div>
      </div>
      <div className="toolbar">
        <select aria-label="索引状态" value={vectorStatus} onChange={(event) => setVectorStatus(event.target.value)}>
          <option value="">全部索引状态</option>
          <option value="pending">待索引</option>
          <option value="indexed">已索引</option>
          <option value="failed">索引失败</option>
        </select>
        <input value={evidenceType} onChange={(event) => setEvidenceType(event.target.value)} placeholder="按片段类型筛选" aria-label="片段类型" />
      </div>
      {evidence.isLoading ? <LoadingState /> : null}
      {evidence.isError ? <ErrorState error={evidence.error} fallback="加载资料片段失败" onRetry={() => void evidence.refetch()} /> : null}
      {evidence.data ? (
        <DataTable
          rows={evidence.data}
          rowKey={(unit) => unit.id}
          selectedKey={selectedEvidenceId}
          onRowClick={(unit) => onSelectEvidence(unit.id)}
          empty={<EmptyState title="还没有资料片段" description="绑定并导入资料后会自动生成片段。手动添加的来源需要先扫描，再选择来源或文件生成片段。" />}
          columns={[
            { key: "id", header: "#", width: "70px", render: (unit) => unit.id },
            { key: "type", header: "类型", width: "110px", render: (unit) => evidenceTypeLabel(unit.evidence_type) },
            { key: "text", header: "内容", render: (unit) => <span title={unit.text}>{excerpt(unit.text)}</span> },
            { key: "asset", header: "资产", width: "80px", align: "right", render: (unit) => `#${unit.asset_id}` },
            { key: "vector", header: "向量", width: "100px", render: (unit) => <Badge status={unit.vector_status} /> },
            { key: "created", header: "创建", width: "160px", render: (unit) => formatDateTime(unit.created_at) },
          ]}
        />
      ) : null}
      <Drawer open={selectedEvidenceId !== null} title={`资料片段 #${selectedEvidenceId ?? ""}`} onClose={() => onSelectEvidence(null)} width={720}>
        {detail.isLoading ? <LoadingState /> : null}
        {detail.isError ? <ErrorState error={detail.error} fallback="加载资料片段失败" /> : null}
        {detail.data ? (
          <>
            <div className="actions" style={{ marginBottom: 10 }}>
              <Badge status={detail.data.vector_status} />
              <span className="muted">
                {evidenceTypeLabel(detail.data.evidence_type)} · 文件 #{detail.data.asset_id} · {formatDateTime(detail.data.created_at)}
              </span>
            </div>
            <p className="evidence-text">{detail.data.text}</p>
            <h3 style={{ margin: "14px 0 6px" }}>来源定位</h3>
            <pre className="pre-json">{JSON.stringify(detail.data.source_locator ?? {}, null, 2)}</pre>
            {detail.data.metadata_json && Object.keys(detail.data.metadata_json).length ? (
              <>
                <h3 style={{ margin: "14px 0 6px" }}>元数据</h3>
                <pre className="pre-json">{JSON.stringify(detail.data.metadata_json, null, 2)}</pre>
              </>
            ) : null}
          </>
        ) : null}
      </Drawer>
    </section>
  );
}
