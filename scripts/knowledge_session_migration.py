#!/usr/bin/env python3
"""Export and upload Codex and Claude session archives.

The export command is deliberately read-only. It keeps only user and assistant
messages plus safe operational metadata by default. Command output, reasoning,
API request blobs and environment snapshots are excluded unless explicitly
requested. Upload uses the dedicated Knowledge migration API key, so a wallet
access token is needed only for the one-time ``bootstrap-key`` command.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Iterable
from urllib import error, request


MIGRATION_SERVICE_ID = "knowledge-session-migration"
DEFAULT_CODEX_DB = Path.home() / ".codex" / "thread_history_1.sqlite"
DEFAULT_CLAUDE_ROOT = Path.home() / ".claude" / "projects"
DEFAULT_WAREHOUSE_ROOT = "/apps/knowledge.yeying.pub/agent-sessions"

PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
    re.DOTALL,
)
BEARER_PATTERN = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]+")
JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
TOKEN_PATTERN = re.compile(r"\b(?:sk|ghp|gho|ghs|github_pat|AKIA|svc|xox[baprs]|npm)[A-Za-z0-9_\-]{12,}\b")
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
SECRET_LINE_PATTERN = re.compile(
    r"(?im)^(\s*[\"']?(?:(?:[A-Za-z][A-Za-z0-9_.-]*(?:SECRET|TOKEN|PASSWORD|API[_-]?KEY|PRIVATE[_-]?KEY))|SECRET|TOKEN|PASSWORD|API[_-]?KEY|PRIVATE[_-]?KEY)[\"']?\s*[=:]\s*).+$"
)
INLINE_SECRET_PATTERN = re.compile(
    r"(?i)(\b(?:secret|token|password|api[_-]?key|private[_-]?key)\s*[=:]\s*)([^\s&,'\"`)]+)"
)


@dataclass
class SessionDocument:
    provider: str
    session_id: str
    relative_path: str
    content: str
    started_at: str | None
    ended_at: str | None
    metadata: dict[str, Any]


def utc_iso(milliseconds: int | float | None) -> str | None:
    if milliseconds is None:
        return None
    try:
        return datetime.fromtimestamp(float(milliseconds) / 1000, timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def redact_text(value: str) -> str:
    text = str(value or "")
    text = PRIVATE_KEY_PATTERN.sub("[REDACTED_PRIVATE_KEY]", text)
    text = BEARER_PATTERN.sub(r"\1[REDACTED_TOKEN]", text)
    text = JWT_PATTERN.sub("[REDACTED_JWT]", text)
    text = TOKEN_PATTERN.sub("[REDACTED_TOKEN]", text)
    text = SECRET_LINE_PATTERN.sub(r"\1[REDACTED_SECRET]", text)
    text = INLINE_SECRET_PATTERN.sub(r"\1[REDACTED_SECRET]", text)
    text = EMAIL_PATTERN.sub("[REDACTED_EMAIL]", text)
    return text


def extract_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in {"text", "input_text", "output_text"}:
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(part.strip() for part in parts if part.strip()).strip()
    if isinstance(value, dict):
        return extract_text(value.get("text") or value.get("content") or "")
    return ""


def markdown_section(title: str, text: str) -> str:
    cleaned = text.strip()
    return f"## {title}\n\n{cleaned}\n" if cleaned else ""


def make_document(
    *,
    provider: str,
    session_id: str,
    relative_path: str,
    metadata: dict[str, Any],
    events: list[tuple[str, str]],
    started_at: str | None,
    ended_at: str | None,
) -> SessionDocument:
    front_matter = {
        "provider": provider,
        "session_id": session_id,
        "started_at": started_at,
        "ended_at": ended_at,
        "redaction": "default-v1",
        **metadata,
    }
    lines = ["---", *[f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in front_matter.items()], "---", ""]
    lines.append(f"# {provider.title()} session {session_id}")
    lines.append("")
    for title, text in events:
        section = markdown_section(title, redact_text(text))
        if section:
            lines.append(section.rstrip())
            lines.append("")
    if len(lines) <= 8:
        lines.extend(["## Session metadata", "", "No user or assistant messages were available.", ""])
    return SessionDocument(
        provider=provider,
        session_id=session_id,
        relative_path=relative_path,
        content="\n".join(lines).rstrip() + "\n",
        started_at=started_at,
        ended_at=ended_at,
        metadata=front_matter,
    )


def codex_documents(database: Path, include_tool_output: bool = False) -> list[SessionDocument]:
    if not database.exists():
        return []
    connection = sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            """
            SELECT thread_id, item_type, created_at_ms, item_json
            FROM thread_items
            ORDER BY thread_id, created_at_ms, rollout_ordinal
            """
        )
        grouped: dict[str, list[tuple[str, int, dict[str, Any]]]] = {}
        for thread_id, item_type, created_at_ms, item_json in rows:
            try:
                payload = json.loads(item_json)
            except (TypeError, ValueError):
                continue
            grouped.setdefault(str(thread_id), []).append((str(item_type or ""), int(created_at_ms or 0), payload))
    finally:
        connection.close()

    documents: list[SessionDocument] = []
    for session_id, items in grouped.items():
        events: list[tuple[str, str]] = []
        cwd = ""
        for item_type, _created_at_ms, payload in items:
            if item_type == "userMessage":
                text = extract_text(payload.get("content"))
                if text:
                    events.append(("User message", text))
            elif item_type == "agentMessage":
                text = extract_text(payload.get("text") or payload.get("content"))
                if text:
                    events.append(("Assistant message", text))
            elif item_type == "commandExecution":
                command = extract_text(payload.get("command"))
                if command:
                    output = extract_text(payload.get("aggregatedOutput")) if include_tool_output else ""
                    events.append(("Command", command + (f"\n\nOutput:\n{output}" if output else "")))
            elif item_type == "fileChange":
                changes = payload.get("changes") or []
                summary: list[str] = []
                for change in changes:
                    if not isinstance(change, dict):
                        continue
                    path = change.get("path") or change.get("move_path") or ""
                    kind = change.get("kind") or "update"
                    if path:
                        summary.append(f"- {kind}: {path}")
                if summary:
                    events.append(("File changes", "\n".join(summary)))
            if isinstance(payload.get("cwd"), str) and payload["cwd"]:
                cwd = payload["cwd"]

        timestamps = [created for _kind, created, _payload in items if created]
        ended = utc_iso(max(timestamps)) if timestamps else None
        started = utc_iso(min(timestamps)) if timestamps else None
        month = (ended or started or "unknown")[:7].replace("-", "/")
        metadata = {
            "source_database": str(database),
            "working_directory": cwd,
            "item_count": len(items),
            "included_item_types": sorted({item_type for item_type, _created, _payload in items}),
        }
        documents.append(
            make_document(
                provider="codex",
                session_id=session_id,
                relative_path=f"sessions/codex/{month}/{session_id}.md",
                metadata=metadata,
                events=events,
                started_at=started,
                ended_at=ended,
            )
        )
    return documents


def claude_documents(root: Path, include_tool_output: bool = False) -> list[SessionDocument]:
    if not root.exists():
        return []
    documents: list[SessionDocument] = []
    for path in sorted(root.glob("**/*.jsonl")):
        if "subagents" in path.parts:
            continue
        events: list[tuple[str, str]] = []
        timestamps: list[str] = []
        cwd = ""
        project = path.parent.name
        session_id = path.stem
        item_types: set[str] = set()
        item_count = 0
        try:
            handle = path.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                try:
                    payload = json.loads(line)
                except (TypeError, ValueError):
                    continue
                item_type = str(payload.get("type") or "")
                item_types.add(item_type)
                item_count += 1
                timestamp = payload.get("timestamp")
                if isinstance(timestamp, str):
                    timestamps.append(timestamp)
                cwd = cwd or str(payload.get("cwd") or "")
                if item_type == "user":
                    text = extract_text((payload.get("message") or {}).get("content"))
                    if text:
                        events.append(("User message", text))
                elif item_type == "assistant":
                    content = (payload.get("message") or {}).get("content")
                    text_parts: list[str] = []
                    if isinstance(content, list):
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "text":
                                text = extract_text(block.get("text"))
                                if text:
                                    text_parts.append(text)
                    else:
                        text_parts.append(extract_text(content))
                    text = "\n".join(part for part in text_parts if part)
                    if text:
                        events.append(("Assistant message", text))
                elif item_type == "pr-link":
                    url = payload.get("prUrl") or payload.get("pr_url")
                    if url:
                        events.append(("Pull request", str(url)))
                elif item_type == "file-history-delta":
                    tracking_path = payload.get("trackingPath")
                    if tracking_path:
                        events.append(("File history", f"- {tracking_path}"))
                elif include_tool_output and item_type == "tools-used":
                    tools = payload.get("tools")
                    if tools:
                        events.append(("Tools used", ", ".join(str(tool) for tool in tools)))
        ended = max(timestamps) if timestamps else None
        started = min(timestamps) if timestamps else None
        month = (ended or started or "unknown")[:7].replace("-", "/")
        metadata = {
            "source_file": str(path),
            "project_key": project,
            "working_directory": cwd,
            "item_count": item_count,
            "included_item_types": sorted(item_types),
        }
        documents.append(
            make_document(
                provider="claude",
                session_id=session_id,
                relative_path=f"sessions/claude/{month}/{session_id}.md",
                metadata=metadata,
                events=events,
                started_at=started,
                ended_at=ended,
            )
        )
    return documents


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def export_bundle(output: Path, codex_db: Path, claude_root: Path, include_tool_output: bool) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    documents = codex_documents(codex_db, include_tool_output) + claude_documents(claude_root, include_tool_output)
    manifest_files: list[dict[str, Any]] = []
    provider_counts: dict[str, int] = {}
    for document in documents:
        target = output / document.relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(document.content, encoding="utf-8")
        digest = sha256_file(target)
        manifest_files.append({"path": document.relative_path, "sha256": digest, "size": target.stat().st_size})
        provider_counts[document.provider] = provider_counts.get(document.provider, 0) + 1

    manifest = {
        "schema": "knowledge-session-export.v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "redaction_policy": "default-v1",
        "include_tool_output": include_tool_output,
        "sources": {
            "codex_database": str(codex_db),
            "claude_projects": str(claude_root),
        },
        "session_counts": provider_counts,
        "files": manifest_files,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    checksum_lines = [f"{item['sha256']}  {item['path']}" for item in manifest_files]
    (output / "checksums.sha256").write_text("\n".join(checksum_lines) + ("\n" if checksum_lines else ""), encoding="utf-8")
    return manifest


class KnowledgeApi:
    def __init__(self, base_url: str, *, api_key: str = "", jwt: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.jwt = jwt.strip()

    def request(self, method: str, path: str, *, body: bytes | None = None, content_type: str | None = None) -> Any:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Service-Api-Key"] = self.api_key
        if self.jwt:
            headers["Authorization"] = f"Bearer {self.jwt}"
        if content_type:
            headers["Content-Type"] = content_type
        req = request.Request(f"{self.base_url}{path}", data=body, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=120) as response:  # noqa: S310 - configured Knowledge URL
                payload = response.read()
                return json.loads(payload.decode("utf-8")) if payload else None
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Knowledge API {exc.code} {method} {path}: {detail}") from exc

    def json(self, method: str, path: str, payload: dict[str, Any]) -> Any:
        return self.request(
            method,
            path,
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            content_type="application/json",
        )

    def multipart_upload(self, path: str, file_path: Path, target_dir: str) -> Any:
        boundary = "----KnowledgeMigrationBoundary"
        content = file_path.read_bytes()
        filename = file_path.name
        body = b"".join(
            [
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"target_dir\"\r\n\r\n{target_dir}\r\n".encode(),
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\nContent-Type: text/markdown\r\n\r\n".encode(),
                content,
                f"\r\n--{boundary}--\r\n".encode(),
            ]
        )
        return self.request("POST", path, body=body, content_type=f"multipart/form-data; boundary={boundary}")


def bootstrap_key(args: argparse.Namespace) -> int:
    api = KnowledgeApi(args.base_url, jwt=args.jwt or os.environ.get("KNOWLEDGE_BOOTSTRAP_JWT", ""))
    if not api.jwt:
        raise SystemExit("bootstrap-key requires --jwt or KNOWLEDGE_BOOTSTRAP_JWT")
    payload = api.json(
        "POST",
        "/service-principals",
        {
            "service_id": MIGRATION_SERVICE_ID,
            "display_name": "Knowledge Session Migration",
            "identity_type": "api_key",
        },
    )
    api_key = str(payload.get("api_key") or "").strip()
    if not api_key:
        raise RuntimeError("Knowledge did not return an API key")
    if args.key_file:
        target = Path(args.key_file).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(api_key + "\n", encoding="utf-8")
        target.chmod(0o600)
        print(f"migration API key written to {target}")
    else:
        print(api_key)
    return 0


def upload_bundle(args: argparse.Namespace) -> int:
    api_key = args.api_key or os.environ.get("KNOWLEDGE_API_KEY", "")
    if not api_key:
        raise SystemExit("upload requires --api-key or KNOWLEDGE_API_KEY")
    bundle = Path(args.bundle).expanduser().resolve()
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    api = KnowledgeApi(args.base_url, api_key=api_key)
    if args.kb_id:
        kb_id = int(args.kb_id)
    else:
        kb = api.json(
            "POST",
            "/api/v1/internal/migrations/kbs",
            {
                "name": args.kb_name,
                "description": "脱敏的 Codex 和 Claude 会话归档",
            },
        )
        kb_id = int(kb["id"])
    uploaded = 0
    for item in manifest.get("files", []):
        relative_path = str(item["path"])
        if not relative_path.startswith("sessions/") or not relative_path.endswith(".md"):
            continue
        source = bundle / relative_path
        parts = Path(relative_path).parts
        provider = parts[1] if len(parts) > 1 else "unknown"
        target_dir = f"{args.warehouse_root.rstrip('/')}/{provider}"
        api.multipart_upload(f"/api/v1/internal/migrations/kbs/{kb_id}/sessions/upload", source, target_dir)
        uploaded += 1
        print(f"uploaded {relative_path}")
    api.json(
        "POST",
        f"/api/v1/internal/migrations/kbs/{kb_id}/bindings",
        {"source_path": args.warehouse_root, "scope_type": "directory"},
    )
    task = api.json(
        "POST",
        f"/api/v1/internal/migrations/kbs/{kb_id}/tasks:importfrombindings",
        {"binding_ids": []},
    )
    print(json.dumps({"kb_id": kb_id, "uploaded": uploaded, "task_id": task.get("id")}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export and migrate local Codex and Claude sessions to Knowledge.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    bootstrap = subparsers.add_parser("bootstrap-key", help="create the dedicated migration API key with a wallet JWT")
    bootstrap.add_argument("--base-url", default=os.environ.get("KNOWLEDGE_BASE_URL", "http://127.0.0.1:8002"))
    bootstrap.add_argument("--jwt", default="")
    bootstrap.add_argument("--key-file", default="")
    bootstrap.set_defaults(handler=bootstrap_key)

    export = subparsers.add_parser("export", help="read local session stores and produce a redacted bundle")
    export.add_argument("--output", required=True)
    export.add_argument("--codex-db", type=Path, default=DEFAULT_CODEX_DB)
    export.add_argument("--claude-root", type=Path, default=DEFAULT_CLAUDE_ROOT)
    export.add_argument("--include-tool-output", action="store_true")
    export.set_defaults(handler=lambda args: (print(json.dumps(export_bundle(Path(args.output), args.codex_db, args.claude_root, args.include_tool_output), ensure_ascii=False, indent=2)) or 0))

    upload = subparsers.add_parser("upload", help="upload an exported bundle using the migration API key")
    upload.add_argument("--bundle", required=True)
    upload.add_argument("--base-url", default=os.environ.get("KNOWLEDGE_BASE_URL", "http://127.0.0.1:8002"))
    upload.add_argument("--api-key", default="")
    upload.add_argument("--kb-id", type=int)
    upload.add_argument("--kb-name", default="Agent 会话归档")
    upload.add_argument("--warehouse-root", default=DEFAULT_WAREHOUSE_ROOT)
    upload.set_defaults(handler=upload_bundle)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    return int(args.handler(args))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
