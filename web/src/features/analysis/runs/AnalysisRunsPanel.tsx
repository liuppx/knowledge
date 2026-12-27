import { useEffect, useState } from "react";

import { request } from "../../../api/client";
import { formatDateTime, statusLabel } from "../../../ui";
import { DirectoryTarget } from "../../warehouse/DirectoryTarget";
import { AnalysisForm } from "./AnalysisForm";

export type Run = {
  id: string;
  status: string;
  created_at: string;
  finished_at: string | null;
  error_summary: string;
  input_manifest_json?: { warehousePath?: string }[];
  metadata_json?: { intent?: string };
};

type RunEvent = {
  sequence: number;
  event_type: string;
  stage: string;
  progress: number;
  message: string;
};

type Artifact = {
  id: number;
  artifact_key: string;
  file_name: string;
  status: string;
};

async function downloadArtifact(runId: string, artifact: Artifact) {
  const accessToken = localStorage.getItem("knowledge:access-token");
  const response = await fetch(`/api/v2/public/analyses/${runId}/artifacts/${artifact.id}:download`, {
    headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
  });
  if (!response.ok) throw new Error(`下载分析结果失败: ${response.status} ${response.statusText}`);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = artifact.file_name;
  link.click();
  URL.revokeObjectURL(url);
}

function messageFor(cause: unknown, fallback: string) {
  return cause instanceof Error ? cause.message : fallback;
}

export function AnalysisRunsPanel() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Run | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [cancellingRunId, setCancellingRunId] = useState<string | null>(null);
  const [retryingRunId, setRetryingRunId] = useState<string | null>(null);

  const refresh = async () => {
    try {
      const nextRuns = await request<Run[]>("/api/v2/public/analyses");
      setRuns(nextRuns);
      setSelected((current) => current ? nextRuns.find((run) => run.id === current.id) ?? null : null);
    } catch (cause) {
      setError(messageFor(cause, "加载分析任务失败"));
    }
  };

  const loadArtifacts = async (runId: string, signal: AbortSignal) => {
    const nextArtifacts = await request<Artifact[]>(`/api/v2/public/analyses/${runId}/artifacts`, { signal });
    if (!signal.aborted) setArtifacts(nextArtifacts);
  };

  useEffect(() => {
    void refresh();
  }, []);

  useEffect(() => {
    if (!selected) return;

    const controller = new AbortController();
    const token = localStorage.getItem("knowledge:access-token") || "";
    const runId = selected.id;
    setIsLoadingDetail(true);
    setError("");

    const addEvent = (event: RunEvent) => {
      setEvents((current) => current.some((item) => item.sequence === event.sequence) ? current : [...current, event]);
    };

    const stream = async () => {
      try {
        await loadArtifacts(runId, controller.signal);
        const response = await fetch(`/api/v2/public/analyses/${runId}/events:stream`, {
          headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
          signal: controller.signal,
        });
        if (!response.ok) throw new Error(`加载任务事件失败: ${response.status} ${response.statusText}`);
        if (!response.body) throw new Error("任务事件流不可用");

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (true) {
          const next = await reader.read();
          if (next.done) break;
          buffer += decoder.decode(next.value, { stream: true });
          const blocks = buffer.split("\n\n");
          buffer = blocks.pop() || "";
          for (const block of blocks) {
            const line = block.split("\n").find((value) => value.startsWith("data: "));
            if (!line) continue;
            try {
              addEvent(JSON.parse(line.slice(6)) as RunEvent);
            } catch {
              setError("无法读取任务事件");
            }
          }
        }
        if (!controller.signal.aborted) {
          await Promise.all([loadArtifacts(runId, controller.signal), refresh()]);
        }
      } catch (cause) {
        if (!controller.signal.aborted) setError(messageFor(cause, "加载任务详情失败"));
      } finally {
        if (!controller.signal.aborted) setIsLoadingDetail(false);
      }
    };

    void stream();
    return () => controller.abort();
  }, [selected?.id]);

  async function cancel(runId: string) {
    setCancellingRunId(runId);
    setError("");
    try {
      const updated = await request<Run>(`/api/v2/public/analyses/${encodeURIComponent(runId)}:cancel`, { method: "POST" });
      setSelected(updated);
      await refresh();
    } catch (cause) {
      setError(messageFor(cause, "取消分析任务失败"));
    } finally {
      setCancellingRunId(null);
    }
  }

  async function retry(runId: string) {
    setRetryingRunId(runId);
    setError("");
    try {
      const updated = await request<Run>(`/api/v2/public/analyses/${encodeURIComponent(runId)}:retry`, { method: "POST" });
      await refresh();
      setEvents([]);
      setArtifacts([]);
      setSelected(updated);
    } catch (cause) {
      setError(messageFor(cause, "重试分析任务失败"));
    } finally {
      setRetryingRunId(null);
    }
  }

  return <>
    <section className="panel">
      <h2>分析表格</h2>
      <DirectoryTarget analysis>{(kbId) => <AnalysisForm key={kbId} kbId={kbId} onCreated={(run) => {
        setRuns((current) => [run, ...current.filter((item) => item.id !== run.id)]);
        setEvents([]);
        setArtifacts([]);
        setSelected(run);
      }} />}</DirectoryTarget>
    </section>
    <section className="panel">
      <h2>我的分析任务</h2>
      {error && <p className="alert">{error}</p>}
      {runs.length ? runs.map((run) => <article className="evidence" key={run.id}>
        <button className="item-row" onClick={() => {
          if (selected?.id === run.id) return;
          setEvents([]); setArtifacts([]); setSelected(run);
        }}>
          <strong className="directory-path">{statusLabel(run.status)} · {run.input_manifest_json?.[0]?.warehousePath?.split("/").pop() || run.id}</strong>
          {run.metadata_json?.intent && <span>{run.metadata_json.intent}</span>}
          <span>创建于 {formatDateTime(run.created_at)}{run.error_summary ? ` · ${run.error_summary}` : ""}</span>
        </button>
        {["queued", "running"].includes(run.status) && <button
          className="outline-button"
          onClick={() => void cancel(run.id)}
          disabled={cancellingRunId === run.id}
        >{cancellingRunId === run.id ? "正在取消" : "取消任务"}</button>}
        {["failed", "cancelled"].includes(run.status) && <button
          className="outline-button"
          onClick={() => void retry(run.id)}
          disabled={retryingRunId === run.id}
        >{retryingRunId === run.id ? "正在重试" : "重试分析"}</button>}
      </article>) : <p className="muted">当前没有可查看的分析任务。</p>}
      {selected && <div className="item-detail">
        <h3>任务详情</h3>
        <p className="muted">{statusLabel(selected.status)}{isLoadingDetail ? " · 正在同步" : ""}</p>
        <h3>任务事件</h3>
        {events.length ? events.map((event) => <p className="muted" key={event.sequence}>#{event.sequence} · {event.stage || event.event_type} · {event.progress}% · {event.message}</p>) : <p className="muted">尚未收到任务事件。</p>}
        <h3>分析结果</h3>
        {artifacts.length ? artifacts.map((artifact) => <p className="muted" key={artifact.id}>{artifact.file_name} <button onClick={() => void downloadArtifact(selected.id, artifact).catch((cause) => setError(messageFor(cause, "下载分析结果失败")))}>下载</button></p>) : <p className="muted">尚未生成分析结果。</p>}
      </div>}
    </section>
  </>;
}
