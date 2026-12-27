import { useState } from "react";
import { useLocation } from "react-router-dom";

import { messageFor, request } from "../../../api/client";
import { canWriteDirectory, withinDirectory } from "../../../api/endpoints/warehouse";
import { useWarehouseAuthorizations } from "../../../api/queries/warehouse";
import { ErrorState, LoadingState } from "../../../ui";
import { ConnectDirectory } from "../../warehouse/ConnectDirectory";
import { WarehouseBrowser } from "../../warehouse/WarehouseBrowser";
import type { Run } from "./AnalysisRunsPanel";

type Props = { kbId: number; onCreated: (run: Run) => void };

export function AnalysisForm({ kbId, onCreated }: Props) {
  const grants = useWarehouseAuthorizations(kbId);
  const { state } = useLocation();
  const [selected, setSelected] = useState("");
  const [file, setFile] = useState<string>(state?.path ?? "");
  const [intent, setIntent] = useState("");
  const [maxRows, setMaxRows] = useState("");
  const [allowSampling, setAllowSampling] = useState(true);
  const [outputFormats, setOutputFormats] = useState<string[]>(["csv", "xlsx"]);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");

  if (grants.isPending) return <LoadingState />;
  if (grants.isError) return <ErrorState error={grants.error} onRetry={() => void grants.refetch()} />;
  const options = grants.data.filter(canWriteDirectory).flatMap((grant) => grant.path_prefixes.map((root) => ({
    root, grantId: grant.id, key: `${grant.id}:${root}`,
  })));
  const returned = state?.warehouseAuthorizationId ?? state?.grantId;
  const current = selected ? options.find((item) => item.key === selected)
    : returned ? options.find((item) => item.grantId === returned && (!state?.root || item.root === state.root))
    : options.length === 1 ? options[0] : undefined;
  const path = current && withinDirectory(file, current.root) && /\.(xlsx|csv)$/i.test(file) ? file : "";

  async function create() {
    if (!path || !current || !intent.trim() || creating) return;
    setCreating(true);
    setError("");
    try {
      const run = await request<Run>("/api/v2/public/analyses", {
        method: "POST",
        json: {
          kb_id: kbId, warehouse_authorization_id: current.grantId, warehouse_path: path,
          intent: intent.trim(),
          constraints: {
            allow_sampling: allowSampling, output_formats: outputFormats,
            ...(Number(maxRows) > 0 ? { max_rows: Number(maxRows) } : {}),
          },
        },
      });
      setIntent("");
      onCreated(run);
    } catch (cause) {
      setError(messageFor(cause, "创建分析任务失败"));
    } finally {
      setCreating(false);
    }
  }

  return (
    <>
      <div className="directory-options">
        {options.length > 0 && <select aria-label="分析目录" value={current?.key ?? ""} disabled={creating}
          onChange={(event) => { setSelected(event.target.value); setFile(""); setError(""); }}>
          {!current && <option disabled value="">选择读写目录</option>}
          {options.map((item) => <option key={item.key} value={item.key}>{item.root}</option>)}
        </select>}
        <ConnectDirectory kbId={kbId} mode="analysis" more={!!options.length} disabled={creating} />
      </div>
      {!current ? <p className="muted">{options.length ? "请选择一个已授权的读写目录。" :
          "分析需要读取表格并保存结果。请在 Warehouse 同时勾选「读取目录和文件」和「向目录写入文件」。"}</p> : (
        <>
          <p className="muted directory-path">{!path && "请选择 CSV 或 XLSX 文件。"}分析结果将保存在 {current.root}/runs/ 下的独立任务目录。</p>
          {!path ? <WarehouseBrowser key={current.key} root={current.root}
            access={{ kbId, grantId: current.grantId }} writable onSelect={setFile} /> : (
            <form className="analysis-form" onSubmit={(event) => { event.preventDefault(); void create(); }}>
              <div className="directory-options">
                <strong className="directory-path">{path}</strong>
                <button type="button" className="warehouse-more" disabled={creating} onClick={() => setFile("")}>更换文件</button>
              </div>
              <label className="field">分析目标
                <input required maxLength={4000} value={intent} onChange={(event) => setIntent(event.target.value)} placeholder="例如按地区汇总销售额" />
              </label>
              <details>
                <summary>处理行数与输出格式</summary>
                <div className="analysis-options">
                  <input type="number" min="1" value={maxRows} onChange={(event) => setMaxRows(event.target.value)} placeholder="最大处理行数（可选）" />
                  <label><input type="checkbox" checked={allowSampling} onChange={(event) => setAllowSampling(event.target.checked)} />允许抽样</label>
                  {[["csv", "CSV"], ["xlsx", "XLSX"], ["png", "PNG 图表"]].map(([format, label]) => <label key={format}>
                    <input type="checkbox" checked={outputFormats.includes(format)}
                      onChange={(event) => setOutputFormats(event.target.checked ? [...outputFormats, format] : outputFormats.filter((item) => item !== format))} />
                    {label}
                  </label>)}
                </div>
              </details>
              <button className="primary-button" type="submit" disabled={!intent.trim() || creating}>{creating ? "正在提交…" : "创建分析任务"}</button>
            </form>
          )}
          {error && <p role="alert" className="alert">{error}</p>}
        </>
      )}
    </>
  );
}
