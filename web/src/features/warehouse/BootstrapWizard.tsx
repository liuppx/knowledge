import { useState } from "react";

import { messageFor } from "../../api/client";
import type { BootstrapInitializeRequest, BootstrapInitializeResponse } from "../../api/endpoints/warehouse";
import { warehouseApi } from "../../api/endpoints/warehouse";
import { useWarehouseStatusQuery, warehouseKeys } from "../../api/queries/warehouse";
import { readSession } from "../auth/session";
import { Badge, ConfirmDialog, useToast } from "../../ui";
import { signChallengeWithWallet } from "./walletSign";
import { useQueryClient } from "@tanstack/react-query";

type Mode = BootstrapInitializeRequest["mode"];
type Stage = "idle" | "requesting_challenge" | "signing_challenge" | "initializing" | "ready" | "failed";

const MODES: { value: Mode; label: string; description: string }[] = [
  { value: "uploads_bundle", label: "uploads 读写凭证（推荐）", description: "仅限 uploads 目录。创建一把可读取、创建和更新的写凭证，以及一把只读凭证。" },
  { value: "app_root_write", label: "应用根目录访问凭证", description: "覆盖整个应用目录，权限为读取、创建和更新。仅在需要跨目录写入时选择。" },
];

const STAGE_LABELS: Record<Stage, string> = {
  idle: "",
  requesting_challenge: "正在向 Knowledge 请求 Warehouse challenge…",
  signing_challenge: "请在钱包中签名 Warehouse challenge…",
  initializing: "Knowledge 正在代为完成 Warehouse 初始化…",
  ready: "初始化完成",
  failed: "初始化失败",
};

type Props = { hasWriteCredential: boolean };

/** One-click Warehouse credential bootstrap: challenge → wallet signature → initialize. */
export function BootstrapWizard({ hasWriteCredential }: Props) {
  const toast = useToast();
  const client = useQueryClient();
  const status = useWarehouseStatusQuery();
  const [mode, setMode] = useState<Mode>("uploads_bundle");
  const [stage, setStage] = useState<Stage>("idle");
  const [error, setError] = useState("");
  const [result, setResult] = useState<BootstrapInitializeResponse | null>(null);
  const [confirming, setConfirming] = useState(false);

  const busy = stage === "requesting_challenge" || stage === "signing_challenge" || stage === "initializing";

  async function run() {
    setError("");
    setResult(null);
    try {
      setStage("requesting_challenge");
      const challenge = await warehouseApi.bootstrapChallenge();
      setStage("signing_challenge");
      const expected = readSession()?.walletAddress ?? challenge.wallet_address;
      const { signature } = await signChallengeWithWallet(challenge.challenge, expected);
      setStage("initializing");
      const response = await warehouseApi.bootstrapInitialize({ mode, signature });
      setResult(response);
      setStage("ready");
      await Promise.all([
        client.invalidateQueries({ queryKey: warehouseKeys.status }),
        client.invalidateQueries({ queryKey: warehouseKeys.readCredentials }),
        client.invalidateQueries({ queryKey: warehouseKeys.writeCredential }),
      ]);
      toast.success(`${response.mode_label} 初始化完成`);
    } catch (cause) {
      setStage("failed");
      setError(messageFor(cause, "Warehouse 初始化失败，请稍后重试。"));
    }
  }

  function start() {
    setConfirming(true);
  }

  const targetPath = mode === "app_root_write" ? status.data?.current_app_root : status.data?.current_app_upload_dir;

  return (
    <section className="panel">
      <div className="panel-heading">
        <h2>一键初始化凭证</h2>
        {stage !== "idle" ? <Badge status={stage === "ready" ? "ok" : stage === "failed" ? "failed" : "running"}>{STAGE_LABELS[stage]}</Badge> : null}
      </div>
      <p className="muted">
        Knowledge 登录与 Warehouse 认证彼此独立。请使用与 Knowledge 登录相同的钱包，在浏览器钱包中签署 Warehouse 发来的单次 challenge。
        Knowledge 会把签名提交给 Warehouse 以创建访问凭证，钱包私钥始终留在钱包中。
      </p>
      <div className="mode-grid">
        {MODES.map((item) => (
          <label key={item.value} className={`mode-option${mode === item.value ? " selected" : ""}`}>
            <input type="radio" name="bootstrap-mode" value={item.value} checked={mode === item.value} onChange={() => setMode(item.value)} disabled={busy} />
            <div>
              <strong>{item.label}</strong>
              <p className="muted">{item.description}</p>
            </div>
          </label>
        ))}
      </div>
      <div className="actions">
        <button type="button" className="primary-button" onClick={start} disabled={busy}>
          {busy ? STAGE_LABELS[stage] : "用钱包签名并创建凭证"}
        </button>
        <span className="muted mono">目标路径：{targetPath ?? "—"}</span>
      </div>
      {error ? (
        <p className="alert" role="alert">
          {error}
        </p>
      ) : null}
      {result ? (
        <dl className="detail-grid" style={{ marginTop: 12 }}>
          <div>
            <dt>模式</dt>
            <dd>{result.mode_label}</dd>
          </div>
          <div>
            <dt>目标路径</dt>
            <dd className="mono">{result.target_path}</dd>
          </div>
          <div>
            <dt>写凭证 Key</dt>
            <dd className="mono">{result.write_key_id}</dd>
          </div>
          <div>
            <dt>读凭证 Key</dt>
            <dd className="mono">{result.read_key_id ?? "—"}</dd>
          </div>
        </dl>
      ) : null}
      <ConfirmDialog
        open={confirming}
        title={hasWriteCredential ? "在 Warehouse 创建凭证并替换当前写凭证？" : "在 Warehouse 创建访问凭证？"}
        description={mode === "uploads_bundle"
          ? `将为 ${targetPath ?? "当前应用 uploads 目录"} 创建两把 Warehouse 凭证。写凭证具有读取、创建和更新权限，读凭证只有读取权限。凭证不设置过期时间，Knowledge 会加密保存 Secret 供后续上传、浏览和导入使用。${hasWriteCredential ? " Knowledge 中现有的写凭证会被替换。" : ""} 将新增一把读凭证，已有读凭证会保留。此操作不会上传文件，也不会自动吊销 Warehouse 中之前创建的凭证。`
          : `将为 ${targetPath ?? "当前应用根目录"} 创建一把具有读取、创建和更新权限的 Warehouse 凭证。凭证不设置过期时间，Knowledge 会加密保存 Secret。此路径覆盖整个应用目录，权限范围大于 uploads 模式。${hasWriteCredential ? " Knowledge 中现有的写凭证会被替换。" : ""} 此操作不会自动吊销 Warehouse 中之前创建的凭证。`}
        confirmLabel="继续签名并创建"
        onConfirm={() => {
          setConfirming(false);
          void run();
        }}
        onCancel={() => setConfirming(false)}
      />
    </section>
  );
}
