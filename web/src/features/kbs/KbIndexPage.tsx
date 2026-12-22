import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { messageFor } from "../../api/client";
import type { KnowledgeBase } from "../../api/endpoints/kbs";
import { useCreateKbMutation, useKbsQuery } from "../../api/queries/kbs";
import { Badge, DataTable, ErrorState, LoadingState, formatDateTime, useToast } from "../../ui";
import { KbManageDialogs } from "./KbManageDialogs";

export function KbIndexPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const kbs = useKbsQuery();
  const create = useCreateKbMutation();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [editing, setEditing] = useState<KnowledgeBase | null>(null);
  const [deleting, setDeleting] = useState<KnowledgeBase | null>(null);
  const hasKbs = Boolean(kbs.data?.length);
  const [creating, setCreating] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() || create.isPending) return;
    try {
      const kb = await create.mutateAsync({ name: name.trim(), description: description.trim() });
      setName("");
      setDescription("");
      toast.success(`知识库「${kb.name}」已创建`);
      navigate(`/knowledge/${kb.id}/overview`);
    } catch (cause) {
      toast.error(messageFor(cause, "创建知识库失败"));
    }
  }

  return (
    <>
      <header className="page-header">
        <div>
          <h1>知识库</h1>
          {hasKbs ? <p className="muted">打开一个知识库，继续整理资料或检索知识。</p> : null}
        </div>
        {hasKbs && !creating ? (
          <button type="button" className="primary-button" onClick={() => setCreating(true)}>新建知识库</button>
        ) : null}
      </header>
      {kbs.isPending ? <LoadingState label="正在读取知识库…" /> : null}
      {kbs.isError ? <ErrorState error={kbs.error} fallback="加载知识库失败" onRetry={() => void kbs.refetch()} /> : null}
      {kbs.data && (!hasKbs || creating) ? (
        <section className="panel kb-start" aria-labelledby="create-kb-heading">
          <h2 id="create-kb-heading">{hasKbs ? "新建知识库" : "创建第一个知识库"}</h2>
          {!hasKbs ? <p>给一组需要一起整理和检索的资料建一个知识库，例如「社区协作手册」。</p> : null}
          <form className="kb-create-form" onSubmit={submit} aria-labelledby="create-kb-heading">
            <label className="field">
              <span>知识库名称</span>
              <input value={name} onChange={(event) => setName(event.target.value)} placeholder="例如 社区协作手册" required maxLength={255} />
            </label>
            <label className="field">
              <span>描述（可选）</span>
              <input value={description} onChange={(event) => setDescription(event.target.value)} />
            </label>
            <div className="actions">
              <button type="submit" className="primary-button" disabled={!name.trim() || create.isPending}>
                {create.isPending ? "正在创建…" : "创建知识库"}
              </button>
              {hasKbs ? <button type="button" onClick={() => setCreating(false)} disabled={create.isPending}>取消</button> : null}
            </div>
          </form>
        </section>
      ) : null}
      {kbs.data && hasKbs ? (
        <section className="panel" aria-label="全部知识库">
          <DataTable
            rows={kbs.data}
            rowKey={(kb) => kb.id}
            onRowClick={(kb) => navigate(`/knowledge/${kb.id}/overview`)}
            columns={[
              { key: "name", header: "名称", render: (kb) => <Link to={`/knowledge/${kb.id}/overview`} className="text-link" onClick={(event) => event.stopPropagation()}><strong>{kb.name}</strong></Link> },
              { key: "description", header: "描述", render: (kb) => <span className="muted">{kb.description || "—"}</span> },
              { key: "status", header: "状态", render: (kb) => <Badge status={kb.status} />, width: "110px" },
              { key: "updated", header: "更新时间", render: (kb) => formatDateTime(kb.updated_at), width: "180px" },
              {
                key: "actions",
                header: "",
                width: "150px",
                align: "right",
                render: (kb) => (
                  <div className="actions" onClick={(event) => event.stopPropagation()}>
                    <button type="button" className="outline-button" onClick={() => setEditing(kb)} aria-label={`编辑 ${kb.name}`}>
                      编辑
                    </button>
                    <button type="button" className="outline-button" onClick={() => setDeleting(kb)} aria-label={`删除 ${kb.name}`}>
                      删除
                    </button>
                  </div>
                ),
              },
            ]}
          />
        </section>
      ) : null}
      <KbManageDialogs
        editing={editing}
        deleting={deleting}
        onClose={() => {
          setEditing(null);
          setDeleting(null);
        }}
      />
    </>
  );
}
