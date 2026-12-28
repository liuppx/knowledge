import { Link } from "react-router-dom";

import type { SearchHit } from "../../api/endpoints/search";
import { evidenceTypeLabel, ITEM_TYPE_LABELS } from "../../api/endpoints/production";
import { Badge } from "../../ui";

function highlight(text: string, query: string) {
  const needle = query.trim();
  if (!needle) return text;
  const index = text.toLowerCase().indexOf(needle.toLowerCase());
  if (index < 0) return text;
  return (
    <>
      {text.slice(0, index)}
      <mark>{text.slice(index, index + needle.length)}</mark>
      {text.slice(index + needle.length)}
    </>
  );
}

type Props = { hit: SearchHit; kbId: number; query: string; onOpen: (id: number) => void };

export function HitCard({ hit, kbId, query, onOpen }: Props) {
  const isFormal = hit.result_kind === "formal" || hit.knowledge_item_id != null;
  const body = isFormal ? hit.statement : hit.text;
  const evidenceId = hit.evidence_id;
  const path = hit.source_refs?.[0] || hit.source_health_details?.[0]?.asset_path;

  return (
    <article className="hit">
      <header className="hit-header">
        <Badge tone={isFormal ? "info" : "neutral"}>{isFormal ? "正式知识" : "资料片段"}</Badge>
        {hit.content_health_status !== "healthy" ? <Badge status={hit.content_health_status} title="内容健康" /> : null}
        {hit.source_health_summary && hit.source_health_summary !== hit.content_health_status ? <Badge status={hit.source_health_summary} title="来源健康" /> : null}
      </header>
      {isFormal ? (
        <h3>
          <Link to={`/knowledge/${kbId}/production?item=${hit.knowledge_item_id}`}>{hit.title || `知识项 #${hit.knowledge_item_id}`}</Link>
          {hit.item_type ? <span className="muted"> · {ITEM_TYPE_LABELS[hit.item_type] ?? hit.item_type}</span> : null}
        </h3>
      ) : (
        <h3>
          {path?.split("/").pop() || `资料片段 #${hit.evidence_id}`}
          {hit.evidence_type ? <span className="muted"> · {evidenceTypeLabel(hit.evidence_type)}</span> : null}
        </h3>
      )}
      {body ? <p className="hit-body">{highlight(body, query)}</p> : null}
      {hit.evidence_summaries?.length ? (
        <ul className="hit-evidence">
          {hit.evidence_summaries.map((summary) => (
            <li key={summary.evidence_id}>
              <button type="button" className="text-link as-button" onClick={() => onOpen(summary.evidence_id)}>
                查看原文 · {summary.source_ref?.split("/").pop() || `片段 #${summary.evidence_id}`}
              </button>
              <div>{summary.text_excerpt}</div>
            </li>
          ))}
        </ul>
      ) : null}
      {hit.source_health_details?.length ? (
        <ul className="hit-health">
          {hit.source_health_details.map((detail, index) => (
            <li key={`${detail.asset_path}-${index}`}>
              <Badge status={detail.availability_status} />
              <span>{detail.asset_path}</span>
              {detail.availability_status !== "available" ? (
                <Link className="text-link" to={`/knowledge/${kbId}/assets?tab=sources`}>检查来源</Link>
              ) : null}
            </li>
          ))}
        </ul>
      ) : hit.source_refs?.length ? (
        <p className="muted hit-sources">{hit.source_refs.join(" · ")}</p>
      ) : null}
      <div className="hit-actions">
        {evidenceId != null ? (
          <button type="button" className="text-link as-button" onClick={() => onOpen(evidenceId)}>查看原文</button>
        ) : null}
        <details>
          <summary>排序依据</summary>
          <p className="muted">相关度得分 {hit.score.toFixed(3)}</p>
          {hit.audit_info && Object.keys(hit.audit_info).length ? <pre className="pre-json">{JSON.stringify(hit.audit_info, null, 2)}</pre> : null}
        </details>
      </div>
    </article>
  );
}
