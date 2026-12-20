import { useState } from "react";

import { messageFor } from "../../api/client";
import { grantsApi, type ServicePrincipal } from "../../api/endpoints/grants";
import { usePrincipalsQuery } from "../../api/queries/grants";
import { Badge, DataTable, EmptyState, ErrorState, LoadingState, useToast } from "../../ui";

function makeServiceId(name: string) {
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 32) || "machine";
  return `session-migration-${slug}-${crypto.randomUUID().slice(0, 8)}`;
}

export function MigrationKeyPage() {
  const toast = useToast();
  const principals = usePrincipalsQuery();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [revealed, setRevealed] = useState<{ principal: ServicePrincipal; key: string } | null>(null);
  const migrationPrincipals = (principals.data ?? []).filter((principal) => principal.identity_type === "migration_key");

  async function createKey() {
    const displayName = name.trim();
    if (!displayName || busy) return;
    setBusy(true);
    try {
      const result = await grantsApi.principals.create({
        service_id: makeServiceId(displayName),
        display_name: displayName,
        identity_type: "migration_key",
      });
      setRevealed({ principal: result.principal, key: result.api_key });
      setName("");
      await principals.refetch();
    } catch (cause) {
      toast.error(messageFor(cause, "创建 API 密钥失败"));
    } finally {
      setBusy(false);
    }
  }

  async function revoke(principal: ServicePrincipal) {
    if (!window.confirm(`吊销“${principal.display_name}”的迁移 API 密钥？已保存该密钥的机器将立即无法继续访问。`)) return;
    try {
      await grantsApi.principals.update(principal.id, { principal_status: "revoked" });
      if (revealed?.principal.id === principal.id) setRevealed(null);
      await principals.refetch();
      toast.success("API 密钥已吊销");
    } catch (cause) {
      toast.error(messageFor(cause, "吊销 API 密钥失败"));
    }
  }

  return (
    <>
      <header className="page-header">
        <div>
          <p className="eyebrow">Session migration</p>
          <h1>API 密钥</h1>
          <p className="muted">为 Codex 或 Claude 会话迁移签发专用密钥。密钥仅允许访问会话迁移接口，可随时吊销。</p>
        </div>
      </header>
      <section className="panel">
        <h2>创建迁移密钥</h2>
        <p className="muted">为将要使用的电脑填写一个名称。密钥只显示一次，请保存到本机权限受限的文件中。</p>
        <form className="form-row" onSubmit={(event) => { event.preventDefault(); void createKey(); }}>
          <input value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：工作笔记本" aria-label="电脑名称" />
          <button type="submit" className="primary-button" disabled={!name.trim() || busy}>{busy ? "正在创建…" : "创建 API 密钥"}</button>
        </form>
        {revealed ? (
          <div className="reveal-box" role="status">
            <strong>{revealed.principal.display_name} 的 API 密钥（仅显示一次）</strong>
            <code className="mono">{revealed.key}</code>
            <button type="button" className="outline-button" onClick={() => void navigator.clipboard?.writeText(revealed.key)}>复制</button>
            <button type="button" className="outline-button" onClick={() => setRevealed(null)}>我已安全保存</button>
          </div>
        ) : null}
      </section>
      <section className="panel">
        <h2>已签发的迁移密钥</h2>
        {principals.isLoading ? <LoadingState /> : null}
        {principals.isError ? <ErrorState error={principals.error} fallback="加载 API 密钥失败" onRetry={() => void principals.refetch()} /> : null}
        {principals.data ? (
          <DataTable
            dense
            rows={migrationPrincipals}
            rowKey={(principal) => principal.id}
            empty={<EmptyState title="还没有迁移密钥" description="创建密钥后，即可在本地导出并上传已审阅的会话归档。" />}
            columns={[
              { key: "name", header: "设备", render: (principal) => <strong>{principal.display_name}</strong> },
              { key: "service", header: "密钥标识", render: (principal) => <span className="mono">{principal.service_id}</span> },
              { key: "status", header: "状态", width: "100px", render: (principal) => <Badge status={principal.principal_status} /> },
              { key: "actions", header: "", width: "100px", align: "right", render: (principal) => principal.principal_status === "revoked" ? null : <button type="button" className="outline-button" onClick={() => void revoke(principal)}>吊销</button> },
            ]}
          />
        ) : null}
      </section>
    </>
  );
}
