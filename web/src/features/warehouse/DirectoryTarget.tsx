import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { FolderOpen } from "lucide-react";

import { useKbsQuery } from "../../api/queries/kbs";
import { parseKbId } from "../../app/kbRoute";
import { ErrorState, LoadingState } from "../../ui";

type Props = { analysis?: boolean; children: (kbId: number) => ReactNode };

export function DirectoryTarget({ analysis, children }: Props) {
  const [params, setParams] = useSearchParams();
  const kbs = useKbsQuery();
  const items = kbs.data ?? [];
  const requested = parseKbId(params.get("kb") ?? undefined);
  const selected = !params.has("kb") && items.length === 1 ? items[0] : items.find((kb) => kb.id === requested);

  return (
    <>
      {kbs.isPending ? <LoadingState label="正在读取知识库…" /> :
        kbs.isError ? <ErrorState error={kbs.error} onRetry={() => void kbs.refetch()} /> :
        !items.length ? (
          <section className="panel warehouse-start">
            <FolderOpen size={26} aria-hidden />
            <h2>先创建一个知识库</h2>
            <p className="muted">创建后就可以连接 Warehouse 目录。</p>
            <Link className="primary-button" to="/knowledge">创建知识库</Link>
          </section>
        ) : (
          <>
            <label className="warehouse-target">
              {analysis ? "知识库" : "导入到"}
              <select aria-label="目标知识库" value={selected?.id ?? ""} onChange={(event) => setParams({ kb: event.target.value })}>
                {!selected ? <option value="" disabled>选择知识库</option> : null}
                {items.map((kb) => <option key={kb.id} value={kb.id}>{kb.name}</option>)}
              </select>
            </label>
            {selected ? children(selected.id) : <p className="muted">选好知识库后，就可以连接 Warehouse 目录或查看已有授权。</p>}
          </>
        )}
    </>
  );
}
