import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ChevronDown, FolderOpen, Settings2 } from "lucide-react";

import { useKbsQuery } from "../../api/queries/kbs";
import { useWarehouseStatusQuery, useWriteCredentialQuery } from "../../api/queries/warehouse";
import { parseKbId } from "../../app/kbRoute";
import { ErrorState, LoadingState } from "../../ui";
import { BindingsPanel } from "../assets/BindingsPanel";
import { ReadCredentialsPanel, WriteCredentialPanel } from "./CredentialsPanels";
import { ToolCredentialPanel } from "./ToolCredentialPanel";
import { UploadsPanel } from "./UploadsPanel";
import { WarehouseBrowser } from "./WarehouseBrowser";

export function WarehousePage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const kbs = useKbsQuery();
  const [advanced, setAdvanced] = useState(false);
  const items = kbs.data ?? [];
  const requested = parseKbId(params.get("kb") ?? undefined);
  const selected = !params.has("kb") && items.length === 1 ? items[0] : items.find((kb) => kb.id === requested);

  return (
    <div className="warehouse-page">
      <header className="page-header">
        <h1>从 Warehouse 导入</h1>
        <button type="button" className="warehouse-more" aria-expanded={advanced} onClick={() => setAdvanced(!advanced)}>
          <Settings2 size={16} />高级工具<ChevronDown size={14} />
        </button>
      </header>
      {advanced ? <AdvancedTools /> : null}
      {kbs.isPending ? <LoadingState label="正在读取知识库…" /> :
        kbs.isError ? <ErrorState error={kbs.error} onRetry={() => void kbs.refetch()} /> :
        !items.length ? (
          <section className="panel warehouse-start">
            <FolderOpen size={26} aria-hidden />
            <h2>先创建一个知识库</h2>
            <p className="muted">创建后就可以选择 Warehouse 目录，把文件导入知识库。</p>
            <Link className="primary-button" to="/knowledge">创建知识库</Link>
          </section>
        ) : (
          <>
            <label className="warehouse-target">
              导入到
              <select aria-label="目标知识库" value={selected?.id ?? ""} onChange={(event) => setParams({ kb: event.target.value })}>
                {!selected ? <option value="" disabled>选择知识库</option> : null}
                {items.map((kb) => <option key={kb.id} value={kb.id}>{kb.name}</option>)}
              </select>
            </label>
            {selected ? (
              <BindingsPanel key={selected.id} kbId={selected.id}
                onTaskCreated={(taskId) => navigate(`/knowledge/${selected.id}/assets?task=${taskId}`)} />
            ) : <p className="muted">选好知识库后，就可以连接 Warehouse 目录或查看已有授权。</p>}
          </>
        )}
    </div>
  );
}

// Direct S3 access and agent runs have separate permissions. Fetch them only on demand.
function AdvancedTools() {
  const [tool, setTool] = useState("files");
  const status = useWarehouseStatusQuery();
  if (status.isPending) return <LoadingState />;
  if (status.isError) return <ErrorState error={status.error} onRetry={() => void status.refetch()} />;
  const root = status.data.current_app_root ?? "/apps/knowledge.yeying.pub";
  return (
    <section aria-label="高级工具" className="warehouse-tools">
      <p className="muted">这些工具面向当前账户。导入已授权目录无需配置。</p>
      <nav className="tabs" aria-label="工具类型">
        {[["files", "上传与浏览"], ["storage", "存储设置"], ["agent", "分析运行"]].map(([id, label]) => (
          <button type="button" className={tool === id ? "tab active" : "tab"} aria-pressed={tool === id} key={id} onClick={() => setTool(id)}>{label}</button>
        ))}
      </nav>
      {tool === "files" ? <FileTools root={root} uploadDir={status.data.current_app_upload_dir ?? `${root}/uploads`} /> : null}
      {tool === "storage" ? (
        <div className="two-column">
          <WriteCredentialPanel defaultRootPath={root} />
          <ReadCredentialsPanel defaultRootPath={root} />
        </div>
      ) : null}
      {tool === "agent" ? <ToolCredentialPanel baseUrl={status.data.warehouse_base_url ?? ""} /> : null}
    </section>
  );
}

function FileTools({ root, uploadDir }: { root: string; uploadDir: string }) {
  const write = useWriteCredentialQuery();
  return (
    <>
      <UploadsPanel defaultTargetDir={uploadDir} canUpload={Boolean(write.data?.credential)} />
      <section className="panel">
        <h2>浏览目录</h2>
        <WarehouseBrowser initialPath={root} />
      </section>
    </>
  );
}
