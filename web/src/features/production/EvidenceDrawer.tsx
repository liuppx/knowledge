import { Link } from "react-router-dom";

import { evidenceTypeLabel, type Evidence } from "../../api/endpoints/production";
import { useEvidenceDetailQuery } from "../../api/queries/production";
import { Badge, Drawer, ErrorState, LoadingState, formatDateTime } from "../../ui";

type Props = { kbId: number; evidenceId: number | null; onClose: () => void; fromSearch?: boolean };

export function EvidenceDrawer({ kbId, evidenceId, onClose, fromSearch }: Props) {
  const detail = useEvidenceDetailQuery(kbId, evidenceId);
  return (
    <Drawer open={evidenceId !== null} title="查看原文" onClose={onClose} width={720}>
      {detail.isLoading ? <LoadingState /> : null}
      {detail.isError ? <ErrorState error={detail.error} fallback="加载资料片段失败" onRetry={() => void detail.refetch()} /> : null}
      {detail.data && !detail.isError ? <Excerpt unit={detail.data} fromSearch={fromSearch} /> : null}
    </Drawer>
  );
}

function sectionLabel(value: unknown): string {
  if (typeof value === "string") return value;
  if (!value || typeof value !== "object") return "";
  return Object.values(value).filter((part) => typeof part === "string" && part.trim()).join(" / ");
}

function Excerpt({ unit, fromSearch }: { unit: Evidence; fromSearch?: boolean }) {
  const locator: Record<string, unknown> = unit.source_locator ?? {};
  const path = typeof locator.asset_path === "string" ? locator.asset_path : "";
  const section = sectionLabel(locator.section_path);
  const index = locator.chunk_index;
  const historical = unit.vector_status === "superseded";

  return (
    <div className="excerpt">
      <div className="toolbar">
        <Badge status={unit.vector_status} />
        <span className="muted">{evidenceTypeLabel(unit.evidence_type)} · 资料片段 #{unit.id}</span>
      </div>
      {historical ? <p role="note">这是历史片段。文件已更新或移除，请先核对最新来源。</p> : null}
      <dl>
        <dt>来源文件</dt>
        <dd>{path || `文件 #${unit.asset_id}`}</dd>
        {section ? <><dt>章节</dt><dd>{section}</dd></> : null}
        {typeof index === "number" && Number.isInteger(index) && index >= 0 ? <><dt>位置</dt><dd>第 {index + 1} 个片段</dd></> : null}
        <dt>生成时间</dt>
        <dd>{formatDateTime(unit.created_at)}</dd>
      </dl>
      <h3>导入时的原文</h3>
      <p className="evidence-text">{unit.text}</p>
      {fromSearch ? (
        <div className="toolbar">
          {!historical ? <Link className="primary-button kb-action-link" to={`/knowledge/${unit.kb_id}/production?tab=evidence&asset=${unit.asset_id}`}>整理此文件的知识</Link> : null}
          <Link className="text-link" to={`/knowledge/${unit.kb_id}/production?evidence=${unit.id}`}>打开片段详情</Link>
        </div>
      ) : null}
      <details>
        <summary>技术详情</summary>
        <pre className="pre-json">{JSON.stringify({ source_locator: locator, metadata: unit.metadata_json }, null, 2)}</pre>
      </details>
    </div>
  );
}
