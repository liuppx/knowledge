import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";

import { AVAILABILITY_MODES, RESULT_VIEWS, SEARCH_MODES, type ServiceSearchResponse } from "../../api/endpoints/search";
import { useCompareMutation, useRetrievalLogQuery, useRetrievalLogsQuery, useSourceGovernanceQuery } from "../../api/queries/search";
import { useKbId } from "../../app/kbRoute";
import { Badge, DataTable, Drawer, EmptyState, ErrorState, LoadingState, formatDateTime } from "../../ui";
import { EvidenceDrawer } from "../production/EvidenceDrawer";
import { HitCard } from "./HitCard";
import { TraceView, collectSignals, signalTone } from "./TraceView";

export function SearchPage() {
  const kbId = useKbId();
  return <KbSearch key={kbId} kbId={kbId} />;
}

function KbSearch({ kbId }: { kbId: number }) {
  const compare = useCompareMutation(kbId);
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [resultView, setResultView] = useState<string>("audit");
  const [availability, setAvailability] = useState<string>("allow_all");
  const [showComparison, setShowComparison] = useState(false);
  const [showDiagnostics, setShowDiagnostics] = useState(false);
  const [evidenceId, setEvidenceId] = useState<number | null>(null);
  const [logId, setLogId] = useState<number | null>(null);
  const result = compare.data;
  const hits = result?.formal_first.hits ?? [];

  function run(event: FormEvent) {
    event.preventDefault();
    if (!query.trim() || compare.isPending) return;
    compare.mutate({ query: query.trim(), top_k: topK, result_view: resultView, availability_mode: availability });
  }

  return (
    <>
      <header className="page-header">
        <div>
          <p className="eyebrow">Search</p>
          <h1>检索台</h1>
          <p className="muted">输入问题或关键词，优先查找已发布知识，再从导入的资料中补充相关原文。</p>
        </div>
      </header>

      <section className="panel">
        <form onSubmit={run} aria-label="检索">
          <div className="search-form">
            <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="输入问题或原文中的关键词" aria-label="查询" />
            <button type="submit" className="primary-button" disabled={!query.trim() || compare.isPending}>
              {compare.isPending ? "检索中…" : "检索"}
            </button>
          </div>
          <details className="search-options">
            <summary>检索选项</summary>
            <div className="toolbar">
              <label className="field">
                <span>最多返回条数</span>
                <input type="number" min={1} max={50} value={topK} onChange={(event) => setTopK(Math.min(50, Math.max(1, Number(event.target.value) || 1)))} aria-label="最多返回条数" />
              </label>
              <label className="field">
                <span>结果视图</span>
                <select value={resultView} onChange={(event) => setResultView(event.target.value)} aria-label="结果视图">
                  {RESULT_VIEWS.map((view) => (
                    <option key={view.value} value={view.value}>
                      {view.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>可用性</span>
                <select value={availability} onChange={(event) => setAvailability(event.target.value)} aria-label="可用性">
                  {AVAILABILITY_MODES.map((mode) => (
                    <option key={mode.value} value={mode.value}>
                      {mode.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </details>
        </form>
        {compare.isError ? <ErrorState error={compare.error} fallback="检索失败，请重试" /> : null}
      </section>

      {result ? (
        <>
          <div className="toolbar search-summary">
            <strong role="status">“{result.query}”{showComparison ? "的检索对比" : ` · ${hits.length} 条结果`}</strong>
            {result.current_release ? (
              <Badge status={result.current_release.status}>{result.current_release.version}</Badge>
            ) : (
              <Badge tone="info">当前仅检索原文</Badge>
            )}
            <button type="button" className="text-link as-button" onClick={() => setShowComparison(!showComparison)}>
              {showComparison ? "返回检索结果" : "对比三种检索方式"}
            </button>
            {result.retrieval_log_id ? (
              <button type="button" className="text-link as-button" onClick={() => setLogId(result.retrieval_log_id ?? null)}>
                检索日志 #{result.retrieval_log_id}
              </button>
            ) : null}
          </div>
          {showComparison ? (
            <div className="search-grid">
              {SEARCH_MODES.map((mode) => (
                <section key={mode.key} className="panel mode-column">
                  <div className="panel-heading">
                    <h2>{mode.label}</h2>
                    <span className="muted">{result[mode.key].hits?.length ?? 0} 条</span>
                  </div>
                  <p className="muted">{mode.description}</p>
                  <HitList kbId={kbId} query={result.query} response={result[mode.key]} onOpen={setEvidenceId} />
                </section>
              ))}
            </div>
          ) : (
            <section className="panel" aria-label="检索结果">
              {hits.length ? (
                <HitList kbId={kbId} query={result.query} response={result.formal_first} onOpen={setEvidenceId} />
              ) : (
                <EmptyState
                  title="没有找到相关内容"
                  description="导入成功后即可检索原文，无需发布。请尝试文档中的关键词，或检查导入任务和检索选项。"
                  action={
                    <div className="actions">
                      <Link className="outline-button" to={`/knowledge/${kbId}/assets`}>去导入</Link>
                      <Link className="primary-button" to={`/knowledge/${kbId}/assets?tab=tasks`}>查看导入任务</Link>
                    </div>
                  }
                />
              )}
            </section>
          )}
        </>
      ) : null}

      <details className="search-diagnostics" onToggle={(event) => setShowDiagnostics(event.currentTarget.open)}>
        <summary>检索日志与来源健康</summary>
        {showDiagnostics ? (
          <div className="two-column">
            <RetrievalLogsPanel kbId={kbId} onOpen={setLogId} />
            <SourceGovernancePanel kbId={kbId} />
          </div>
        ) : null}
      </details>
      <EvidenceDrawer kbId={kbId} evidenceId={evidenceId} onClose={() => setEvidenceId(null)} fromSearch />
      <LogDrawer kbId={kbId} logId={logId} onClose={() => setLogId(null)} />
    </>
  );
}

function HitList({ kbId, query, response, onOpen }: { kbId: number; query: string; response: ServiceSearchResponse; onOpen: (id: number) => void }) {
  if (!response.hits?.length) return <p className="muted state-row">无结果</p>;
  return response.hits.map((hit) => (
    <HitCard key={`${hit.result_kind}-${hit.knowledge_item_id ?? hit.evidence_id}`} hit={hit} kbId={kbId} query={query} onOpen={onOpen} />
  ));
}

function RetrievalLogsPanel({ kbId, onOpen }: { kbId: number; onOpen: (logId: number) => void }) {
  const logs = useRetrievalLogsQuery(kbId, 30);
  return (
    <section className="panel">
      <h2>检索日志</h2>
      <p className="muted">查看最近的检索记录，了解向量检索和重排是否生效。</p>
      {logs.isLoading ? <LoadingState /> : null}
      {logs.isError ? <ErrorState error={logs.error} fallback="加载检索日志失败" onRetry={() => void logs.refetch()} /> : null}
      {logs.data ? (
        <DataTable
          dense
          rows={logs.data}
          rowKey={(log) => log.id}
          onRowClick={(log) => onOpen(log.id)}
          empty={<EmptyState title="还没有检索日志" description="检索一次后，日志会出现在这里。" />}
          columns={[
            { key: "at", header: "时间", width: "150px", render: (log) => formatDateTime(log.created_at) },
            { key: "query", header: "查询", render: (log) => <span className="ellipsis" title={log.query}>{log.query}</span> },
            { key: "mode", header: "模式", width: "140px", render: (log) => <span className="mono">{log.query_mode}</span> },
            {
              key: "signals",
              header: "信号",
              width: "150px",
              render: (log) => {
                const signals = collectSignals(log.trace_json);
                const worst = signals.find((signal) => signal.value.startsWith("degraded")) ?? signals.find((signal) => signal.value !== "active") ?? signals[0];
                return worst ? <Badge tone={signalTone(worst.value)}>{worst.value.startsWith("degraded") ? "降级" : worst.value === "active" ? "混合生效" : worst.value}</Badge> : <span className="muted">—</span>;
              },
            },
          ]}
        />
      ) : null}
    </section>
  );
}

const SOURCE_COUNTS: Record<string, string> = {
  sources_total: "来源", assets_total: "文件", evidence_total: "资料片段",
  source_missing: "来源缺失", sources_failed: "同步失败", assets_missing: "文件缺失",
  assets_missing_unconfirmed: "待确认缺失", stale: "文件变更",
  evidence_missing_impacted: "文件缺失影响的片段", evidence_missing_unconfirmed_impacted: "待确认缺失影响的片段",
  evidence_stale_impacted: "文件变更影响的片段",
};

function SourceGovernancePanel({ kbId }: { kbId: number }) {
  const governance = useSourceGovernanceQuery(kbId);
  const counts: Record<string, number> = governance.data?.status_counts ?? {};
  return (
    <section className="panel">
      <div className="panel-heading">
        <h2>来源健康</h2>
        <Link className="text-link" to={`/knowledge/${kbId}/assets?tab=sources`}>
          资产与导入 →
        </Link>
      </div>
      <p className="muted">来源文件缺失或已变更时，已导入内容可能与当前文件不同。可以按可用性筛选来源，并在「资产与导入」中重新导入。</p>
      {governance.isLoading ? <LoadingState /> : null}
      {governance.isError ? <ErrorState error={governance.error} fallback="加载来源健康失败" onRetry={() => void governance.refetch()} /> : null}
      {governance.data ? (
        <>
          <div className="chip-row">
            {Object.entries(counts).filter(([key, count]) => SOURCE_COUNTS[key] && (count || key.endsWith("_total"))).map(([status, count]) => (
              <span key={status}>
                {SOURCE_COUNTS[status]} {count}
              </span>
            ))}
            {!Object.keys(counts).length ? <span>暂无统计</span> : null}
          </div>
          <DataTable
            dense
            rows={(governance.data.assets ?? []).filter((asset) => asset.availability_status !== "available")}
            rowKey={(asset) => asset.asset_id}
            empty={<p className="muted state-row">{counts.assets_total ? "暂未发现缺失或变更的文件。" : "尚未导入文件。"}</p>}
            columns={[
              { key: "path", header: "来源文件", render: (asset) => <span className="mono ellipsis" title={asset.asset_path}>{asset.asset_path}</span> },
              { key: "status", header: "可用性", width: "110px", render: (asset) => <Badge status={asset.availability_status} /> },
              { key: "evidence", header: "资料片段", width: "90px", align: "right", render: (asset) => asset.evidence_count ?? 0 },
            ]}
          />
        </>
      ) : null}
    </section>
  );
}

function LogDrawer({ kbId, logId, onClose }: { kbId: number; logId: number | null; onClose: () => void }) {
  const log = useRetrievalLogQuery(kbId, logId);
  return (
    <Drawer open={logId !== null} title={`检索日志 #${logId ?? ""}`} onClose={onClose} width={720}>
      {log.isLoading ? <LoadingState /> : null}
      {log.isError ? <ErrorState error={log.error} fallback="加载日志失败" /> : null}
      {log.data ? (
        <>
          <dl className="detail-grid">
            <div>
              <dt>查询</dt>
              <dd>{log.data.query}</dd>
            </div>
            <div>
              <dt>模式 / 发布</dt>
              <dd>
                <span className="mono">{log.data.query_mode}</span> · {log.data.release_id ? `release #${log.data.release_id}` : "workspace"}
              </dd>
            </div>
            <div>
              <dt>时间</dt>
              <dd>{formatDateTime(log.data.created_at)}</dd>
            </div>
            <div>
              <dt>调用方</dt>
              <dd>{log.data.service_principal_id ? `principal #${log.data.service_principal_id} · grant #${log.data.service_grant_id}` : "控制台"}</dd>
            </div>
          </dl>
          <h3 style={{ margin: "14px 0 6px" }}>检索信号</h3>
          <TraceView trace={log.data.trace_json} />
          <h3 style={{ margin: "14px 0 6px" }}>结果摘要</h3>
          <pre className="pre-json">{JSON.stringify(log.data.result_summary_json ?? {}, null, 2)}</pre>
        </>
      ) : null}
    </Drawer>
  );
}
