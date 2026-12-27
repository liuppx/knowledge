import { FormEvent, useRef, useState } from "react";

import { messageFor } from "../../api/client";
import { useUploadMutation } from "../../api/queries/warehouse";
import type { DirectoryAccess } from "../../api/endpoints/warehouse";
import { useToast } from "../../ui";

type BatchResult = { uploaded: string[]; failed: { name: string; error: string }[] };

type Props = { targetDir: string; access: DirectoryAccess; spreadsheetsOnly: boolean };

export function UploadsPanel({ targetDir, access, spreadsheetsOnly }: Props) {
  const toast = useToast();
  const upload = useUploadMutation(access);
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [progress, setProgress] = useState<string>("");
  const [batch, setBatch] = useState<BatchResult | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!files.length || progress) return;
    const result: BatchResult = { uploaded: [], failed: [] };
    for (const [index, file] of files.entries()) {
      setProgress(`正在上传 ${index + 1} / ${files.length}：${file.name}`);
      try {
        if (file.size > 5 * 1024 * 1024) throw new Error("文件超过 5 MiB");
        if (spreadsheetsOnly && !/\.(csv|xlsx)$/i.test(file.name)) throw new Error("请选择 CSV 或 XLSX 文件");
        const response = await upload.mutateAsync({ file, targetDir });
        result.uploaded.push(response.warehouse_path);
      } catch (cause) {
        result.failed.push({ name: file.name, error: messageFor(cause, "上传失败") });
      }
    }
    setProgress("");
    setBatch(result);
    setFiles([]);
    if (input.current) input.current.value = "";
    if (result.uploaded.length) {
      toast.success(`已上传 ${result.uploaded.length} 个文件${result.failed.length ? `，失败 ${result.failed.length} 个` : ""}`);
    } else if (result.failed.length) {
      toast.error(`${result.failed.length} 个文件上传失败`);
    }
  }

  return (
    <div className="directory-upload">
      <form className="warehouse-upload" onSubmit={submit} aria-label="上传文件">
        <input ref={input} type="file" multiple disabled={!!progress} accept={spreadsheetsOnly ? ".csv,.xlsx" : undefined}
          onChange={(event) => { setBatch(null); setFiles(Array.from(event.target.files ?? [])); }} aria-label="选择文件" />
        <button type="submit" className="outline-button" disabled={!files.length || !!progress}>
          {progress ? "上传中…" : `上传${files.length ? ` ${files.length} 个文件` : "到当前目录"}`}
        </button>
      </form>
      <span className="muted">每个文件最多 5 MiB，同名文件不会被覆盖。</span>
      {progress ? <p className="muted">{progress}</p> : null}
      {batch ? (
        <div className={batch.failed.length ? "alert" : "notice"} role="status">
          <span>
            已上传 {batch.uploaded.length} 个文件
            {batch.failed.length ? `，失败 ${batch.failed.length} 个：${batch.failed.map((item) => `${item.name}（${item.error}）`).join("；")}` : ""}
          </span>
        </div>
      ) : null}
    </div>
  );
}
