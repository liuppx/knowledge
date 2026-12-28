import { useState } from "react";
import { Link } from "react-router-dom";

import { messageFor } from "../../api/client";
import { EVIDENCE_TYPE_LABELS, evidenceTypeLabel, type Scope } from "../../api/endpoints/production";
import { useBuildEvidenceMutation, useEvidenceQuery, useGenerateCandidatesMutation, useReindexUnitsMutation } from "../../api/queries/production";
import { useAllAssetsQuery, useSourcesQuery } from "../../api/queries/sources";
import { Badge, DataTable, EmptyState, ErrorState, LoadingState, formatDateTime, useToast } from "../../ui";
import { EvidenceDrawer } from "./EvidenceDrawer";
import { ScopePicker } from "./ScopePicker";

export function excerpt(text: string, max = 160): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > max ? `${clean.slice(0, max)}…` : clean;
}

type Props = {
  kbId: number;
  sourceId: number | null;
  assetId: number | null;
  onScopeChange: (source: number | null, asset: number | null) => void;
  selectedEvidenceId: number | null;
  onSelectEvidence: (id: number | null) => void;
  onCandidatesGenerated: () => void;
};

export function EvidencePanel({ kbId, sourceId, assetId, onScopeChange, selectedEvidenceId, onSelectEvidence, onCandidatesGenerated }: Props) {
  const toast = useToast();
  const sources = useSourcesQuery(kbId);
  const assets = useAllAssetsQuery(kbId);
  const files = (assets.data ?? []).filter((asset) => !sourceId || asset.source_id === sourceId);
  const filesById = new Map(files.map((asset) => [asset.id, asset]));
  const file = assetId ? filesById.get(assetId) : undefined;
  const source = sources.data?.find((entry) => entry.id === (file?.source_id ?? sourceId));
  const bound = source?.binding_id != null;
  const scope: Scope | null = assetId ? { kind: "asset", id: assetId } : sourceId ? { kind: "source", id: sourceId } : null;
  const scopePath = assetId ? file?.asset_path : source?.source_path;
  const [vectorStatus, setVectorStatus] = useState("");
  const [evidenceType, setEvidenceType] = useState("");
  const filters = {
    source_id: sourceId,
    asset_id: assetId,
    vector_status: vectorStatus || null,
    evidence_type: evidenceType.trim() || null,
  };
  const evidence = useEvidenceQuery(kbId, filters);
  const filtered = Boolean(vectorStatus || evidenceType);
  const hasEvidence = Boolean(evidence.data?.length) && !evidence.isError;
  const build = useBuildEvidenceMutation(kbId);
  const generate = useGenerateCandidatesMutation(kbId);
  const reindex = useReindexUnitsMutation(kbId);

  async function runBuild() {
    if (!scope || !scopePath || !source || bound) return;
    try {
      const result = await build.mutateAsync(scope);
      toast.success(`已生成 ${result.built_evidence_count} 条资料片段（处理 ${result.processed_asset_count} 个文件，跳过 ${result.skipped_asset_count}${result.failed_asset_ids?.length ? `，失败 ${result.failed_asset_ids.length}` : ""}）`);
    } catch (cause) {
      toast.error(messageFor(cause, "生成资料片段失败"));
    }
  }

  async function runGenerate() {
    if (!scope || !scopePath) return;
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
        <ScopePicker sources={sources.data ?? []} assets={files} sourceId={sourceId} assetId={assetId} onChange={onScopeChange} />
        <div className="actions">
          <button type="button" className={hasEvidence ? "primary-button" : "outline-button"} onClick={() => void runGenerate()} disabled={!scopePath || !hasEvidence || generate.isPending || build.isPending}>
            {generate.isPending ? "生成中…" : "生成候选"}
          </button>
          {bound && scopePath ? (
            <Link className="text-link" to={`/knowledge/${kbId}/assets?tab=bindings`}>去绑定页更新导入</Link>
          ) : (
            <button type="button" className={hasEvidence || filtered ? "outline-button" : "primary-button"} onClick={() => void runBuild()} disabled={!scopePath || !source || build.isPending || generate.isPending || evidence.isLoading}>
              {build.isPending ? "生成中…" : "生成资料片段"}
            </button>
          )}
        </div>
      </div>
      {sources.isError ? <ErrorState error={sources.error} fallback="加载来源失败" onRetry={() => void sources.refetch()} /> : null}
      {assets.isError ? <ErrorState error={assets.error} fallback="加载文件失败" onRetry={() => void assets.refetch()} /> : null}
      {scopePath ? (
        <p className="scope-hint">将从{assetId ? "整个文件" : "所选来源"} <strong>{scopePath}</strong> 的全部片段生成候选，列表筛选不改变生成范围。审核后才能发布。</p>
      ) : !sources.isLoading && !assets.isLoading ? (
        <p className="muted">{scope ? "当前知识库找不到所选范围，请重新选择来源或文件。" : "选择一个来源或文件后，即可生成候选。"}</p>
      ) : null}
      <div className="toolbar">
        <select aria-label="索引状态" value={vectorStatus} onChange={(event) => setVectorStatus(event.target.value)}>
          <option value="">全部索引状态</option>
          <option value="pending">待索引</option>
          <option value="indexed">已索引</option>
          <option value="failed">索引失败</option>
        </select>
        <select aria-label="片段类型" value={evidenceType} onChange={(event) => setEvidenceType(event.target.value)}>
          <option value="">全部片段类型</option>
          {Object.entries(EVIDENCE_TYPE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        {filtered ? <button type="button" className="text-link as-button" onClick={() => { setEvidenceType(""); setVectorStatus(""); }}>清除筛选</button> : null}
      </div>
      {evidence.isLoading ? <LoadingState /> : null}
      {evidence.isError ? <ErrorState error={evidence.error} fallback="加载资料片段失败" onRetry={() => void evidence.refetch()} /> : null}
      {evidence.data ? (
        <DataTable
          rows={evidence.data}
          rowKey={(unit) => unit.id}
          selectedKey={selectedEvidenceId}
          onRowClick={(unit) => onSelectEvidence(unit.id)}
          empty={filtered ? <EmptyState title="没有符合筛选条件的片段" description="请清除筛选后再查看。" /> : <EmptyState title="还没有资料片段" description="绑定并导入资料后会自动生成片段。手动添加的来源需要先扫描，再选择来源或文件生成片段。" />}
          columns={[
            { key: "id", header: "#", width: "70px", render: (unit) => unit.id },
            { key: "type", header: "类型", width: "110px", render: (unit) => evidenceTypeLabel(unit.evidence_type) },
            { key: "text", header: "内容", render: (unit) => <span title={unit.text}>{excerpt(unit.text)}</span> },
            { key: "asset", header: "来源文件", width: "150px", render: (unit) => {
              const asset = filesById.get(unit.asset_id);
              return <span className="ellipsis" title={asset?.asset_path}>{asset?.asset_name ?? `文件 #${unit.asset_id}`}</span>;
            } },
            { key: "vector", header: "索引状态", width: "100px", render: (unit) => <Badge status={unit.vector_status} /> },
            { key: "created", header: "创建", width: "160px", render: (unit) => formatDateTime(unit.created_at) },
          ]}
        />
      ) : null}
      <EvidenceDrawer kbId={kbId} evidenceId={selectedEvidenceId} onClose={() => onSelectEvidence(null)} />
    </section>
  );
}
