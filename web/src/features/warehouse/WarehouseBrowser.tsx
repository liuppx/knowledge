import { useState } from "react";
import { Link } from "react-router-dom";
import { File as FileIcon, Folder, FolderUp } from "lucide-react";

import { withinDirectory, type DirectoryAccess } from "../../api/endpoints/warehouse";
import { useBrowseQuery, usePreviewQuery } from "../../api/queries/warehouse";
import { Drawer, ErrorState, LoadingState, formatBytes, formatDateTime } from "../../ui";
import { UploadsPanel } from "./UploadsPanel";

type Props = {
  access: DirectoryAccess;
  root: string;
  writable: boolean;
  onSelect?: (path: string) => void;
};

export function WarehouseBrowser({ access, root, writable, onSelect }: Props) {
  const [path, setPath] = useState(root);
  const [previewPath, setPreviewPath] = useState<string | null>(null);
  const browse = useBrowseQuery(path, access);
  const preview = usePreviewQuery(previewPath, access);
  const entries = (browse.data?.entries ?? []).filter((entry) => withinDirectory(entry.path, root) &&
    (!onSelect || entry.entry_type === "directory" || /\.(csv|xlsx)$/i.test(entry.name)));

  return (
    <div className="browser">
      <div className="directory-options">
        {path !== root && <button type="button" className="warehouse-more" onClick={() => setPath(path.slice(0, path.lastIndexOf("/")))}>
          <FolderUp size={16} />上一级
        </button>}
        <strong className="directory-path">{path}</strong>
      </div>
      {writable && <UploadsPanel key={path} targetDir={path} access={access} spreadsheetsOnly={!!onSelect} />}
      {browse.isLoading && <LoadingState />}
      {browse.isError && <ErrorState error={browse.error} fallback="浏览失败" onRetry={() => void browse.refetch()} />}
      {browse.isSuccess && (
        <ul className="entry-list">
          {entries.map((entry) => {
            const folder = entry.entry_type === "directory";
            return (
              <li key={entry.path}>
                <button type="button" className="entry" onClick={() => {
                  if (folder) setPath(entry.path);
                  else if (onSelect) onSelect(entry.path);
                  else setPreviewPath(entry.path);
                }}>
                  {folder ? <Folder size={16} /> : <FileIcon size={16} />}
                  <span className="ellipsis">{entry.name}</span>
                  <span className="muted">{folder ? "" : formatBytes(entry.size)}</span>
                  <span className="muted">{formatDateTime(entry.modified_at)}</span>
                </button>
                {!onSelect && writable && !folder && /\.(csv|xlsx)$/i.test(entry.name) && (
                  <Link className="warehouse-more" to={`/runs?kb=${access.kbId}`}
                    state={{ grantId: access.grantId, path: entry.path, root }}>分析</Link>
                )}
              </li>
            );
          })}
          {!entries.length && <li className="muted state-row">{onSelect ? "没有表格，可上传 CSV 或 XLSX 文件。" : "空目录"}</li>}
        </ul>
      )}
      <Drawer open={previewPath !== null} title={previewPath ?? ""} onClose={() => setPreviewPath(null)} width={720}>
        {preview.isLoading && <LoadingState />}
        {preview.isError && <ErrorState error={preview.error} fallback="预览失败" />}
        {preview.data && <pre className="preview">{preview.data.preview || "（无可预览文本）"}</pre>}
      </Drawer>
    </div>
  );
}
