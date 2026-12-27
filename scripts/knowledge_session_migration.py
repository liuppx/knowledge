#!/usr/bin/env python3
"""Export and upload Codex and Claude session archives.

The export command is deliberately read-only. It keeps user and assistant text
and excludes tool calls, command output, environment snapshots and local paths.
Upload uses a dedicated Knowledge migration API key created in the web console.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import getpass
import re
import sqlite3
import sys
from typing import Any, Iterable
from urllib.parse import urlparse
from urllib import error, request


DEFAULT_CODEX_DB = Path.home() / ".codex" / "thread_history_1.sqlite"
DEFAULT_CLAUDE_ROOT = Path.home() / ".claude" / "projects"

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


def safe_session_id(value: str) -> str:
    raw = str(value or "")
    identifier = re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:72].strip("_")
    if not identifier or identifier in {".", ".."}:
        identifier = "session"
    return f"{identifier}-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def safe_month(value: str | None) -> str:
    match = re.match(r"^(\d{4})-(\d{2})", str(value or ""))
    if match is None or not 1 <= int(match.group(2)) <= 12:
        return "unknown"
    return f"{match.group(1)}/{match.group(2)}"


def codex_documents(database: Path) -> list[SessionDocument]:
    if not database.exists():
        return []
    connection = sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True)
    documents: list[SessionDocument] = []
    cursor = connection.execute(
        """
        SELECT thread_id, item_type, created_at_ms, item_json
        FROM thread_items
        WHERE item_type IN ('userMessage', 'agentMessage')
        ORDER BY thread_id, created_at_ms, rollout_ordinal
        """
    )
    session_id: str | None = None
    events: list[tuple[str, str]] = []
    first_timestamp: int | None = None
    last_timestamp: int | None = None
    item_count = 0

    def finish_session() -> None:
        if session_id is None:
            return
        started = utc_iso(first_timestamp)
        ended = utc_iso(last_timestamp)
        month = safe_month(ended or started)
        documents.append(
            make_document(
                provider="codex",
                session_id=session_id,
                relative_path=f"sessions/codex/{month}/{safe_session_id(session_id)}.md",
                metadata={"item_count": item_count, "included_item_types": ["userMessage", "agentMessage"]},
                events=events,
                started_at=started,
                ended_at=ended,
            )
        )

    try:
        for raw_session_id, raw_item_type, created_at_ms, item_json in cursor:
            current_session_id = str(raw_session_id)
            if session_id != current_session_id:
                finish_session()
                session_id = current_session_id
                events = []
                first_timestamp = None
                last_timestamp = None
                item_count = 0
            try:
                payload = json.loads(item_json)
            except (TypeError, ValueError):
                continue
            item_type = str(raw_item_type or "")
            created = int(created_at_ms or 0)
            if created:
                first_timestamp = created if first_timestamp is None else min(first_timestamp, created)
                last_timestamp = created if last_timestamp is None else max(last_timestamp, created)
            item_count += 1
            if item_type == "userMessage":
                text = extract_text(payload.get("content"))
                if text:
                    events.append(("User message", text))
            elif item_type == "agentMessage":
                text = extract_text(payload.get("text") or payload.get("content"))
                if text:
                    events.append(("Assistant message", text))
        finish_session()
    finally:
        connection.close()
    return documents


def claude_documents(root: Path) -> list[SessionDocument]:
    if not root.exists():
        return []
    documents: list[SessionDocument] = []
    for path in sorted(root.glob("**/*.jsonl")):
        if "subagents" in path.parts:
            continue
        events: list[tuple[str, str]] = []
        timestamps: list[str] = []
        session_id = path.stem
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
                item_count += 1
                timestamp = payload.get("timestamp")
                if isinstance(timestamp, str):
                    timestamps.append(timestamp)
                if item_type == "user":
                    if payload.get("isMeta") or payload.get("isSidechain"):
                        continue
                    text = extract_text((payload.get("message") or {}).get("content"))
                    if text:
                        events.append(("User message", text))
                elif item_type == "assistant":
                    if payload.get("isSidechain"):
                        continue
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
        ended = max(timestamps) if timestamps else None
        started = min(timestamps) if timestamps else None
        month = safe_month(ended or started)
        metadata = {
            "item_count": item_count,
            "included_item_types": ["user", "assistant"],
        }
        documents.append(
            make_document(
                provider="claude",
                session_id=session_id,
                relative_path=f"sessions/claude/{month}/{safe_session_id(session_id)}.md",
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


def export_bundle(output: Path, codex_db: Path, claude_root: Path) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    output.chmod(0o700)
    documents = codex_documents(codex_db) + claude_documents(claude_root)
    manifest_files: list[dict[str, Any]] = []
    provider_counts: dict[str, int] = {}
    for document in documents:
        target = output / document.relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(document.content, encoding="utf-8")
        target.chmod(0o600)
        digest = sha256_file(target)
        manifest_files.append({"path": document.relative_path, "sha256": digest, "size": target.stat().st_size})
        provider_counts[document.provider] = provider_counts.get(document.provider, 0) + 1

    manifest = {
        "schema": "knowledge-session-export.v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "redaction_policy": "default-v1",
        "session_counts": provider_counts,
        "files": manifest_files,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "manifest.json").chmod(0o600)
    checksum_lines = [f"{item['sha256']}  {item['path']}" for item in manifest_files]
    (output / "checksums.sha256").write_text("\n".join(checksum_lines) + ("\n" if checksum_lines else ""), encoding="utf-8")
    (output / "checksums.sha256").chmod(0o600)
    return manifest


class KnowledgeApi:
    def __init__(self, base_url: str, *, api_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        parsed = urlparse(self.base_url)
        if parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Knowledge API must use HTTPS outside localhost")
        self.opener = request.build_opener(_NoRedirectHandler())

    def request(self, method: str, path: str, *, body: bytes | None = None, content_type: str | None = None) -> Any:
        headers = {"Accept": "application/json"}
        headers["X-Service-Api-Key"] = self.api_key
        if content_type:
            headers["Content-Type"] = content_type
        req = request.Request(f"{self.base_url}{path}", data=body, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=120) as response:
                payload = response.read()
                return json.loads(payload.decode("utf-8")) if payload else None
        except error.HTTPError as exc:
            raise RuntimeError(f"Knowledge API returned HTTP {exc.code} for {method} {path}") from exc
        except error.URLError as exc:
            raise RuntimeError(f"Knowledge API request failed for {method} {path}: {exc.reason}") from exc

    def json(self, method: str, path: str, payload: dict[str, Any]) -> Any:
        return self.request(
            method,
            path,
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            content_type="application/json",
        )

    def multipart_upload(self, path: str, file_path: Path, target_dir: str, authorization_id: str) -> Any:
        boundary = "----KnowledgeMigrationBoundary" + hashlib.sha256(os.urandom(32)).hexdigest()[:24]
        content = file_path.read_bytes()
        filename = file_path.name
        body = b"".join(
            [
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"warehouse_authorization_id\"\r\n\r\n{authorization_id}\r\n".encode(),
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"target_dir\"\r\n\r\n{target_dir}\r\n".encode(),
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\nContent-Type: text/markdown\r\n\r\n".encode(),
                content,
                f"\r\n--{boundary}--\r\n".encode(),
            ]
        )
        return self.request("POST", path, body=body, content_type=f"multipart/form-data; boundary={boundary}")


class _NoRedirectHandler(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_api_key(key_file: str) -> str:
    key = os.environ.get("KNOWLEDGE_API_KEY", "").strip()
    selected_file = key_file or os.environ.get("KNOWLEDGE_API_KEY_FILE", "")
    if not key and selected_file:
        target = Path(selected_file).expanduser()
        if target.stat().st_mode & 0o077:
            raise SystemExit("API key file permissions are too open. Run chmod 600 on the key file.")
        key = target.read_text(encoding="utf-8").strip()
    if not key:
        key = getpass.getpass("Knowledge migration API key: ").strip()
    if not key:
        raise SystemExit("A migration API key is required")
    return key


def validate_bundle(bundle: Path) -> list[dict[str, Any]]:
    root = bundle.resolve(strict=True)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != "knowledge-session-export.v1":
        raise SystemExit("Unsupported session export manifest")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise SystemExit("Session export contains no files")
    seen: set[str] = set()
    checked: list[dict[str, Any]] = []
    for item in files:
        if not isinstance(item, dict):
            raise SystemExit("Invalid entry in session export manifest")
        relative = str(item.get("path", ""))
        candidate = (root / relative).resolve(strict=True)
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise SystemExit("Session export contains an unsafe path") from exc
        parts = Path(relative).parts
        if (
            len(parts) < 4 or parts[0] != "sessions" or parts[1] not in {"codex", "claude"}
            or not re.fullmatch(r"(?:unknown|[0-9]{4}/(?:0[1-9]|1[0-2]))", "/".join(parts[2:-1]))
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,180}\.md", candidate.name)
        ):
            raise SystemExit("Session export contains an unsupported document path")
        if relative in seen:
            raise SystemExit("Session export contains duplicate file paths")
        seen.add(relative)
        content_size = candidate.stat().st_size
        if content_size > 5 * 1024 * 1024:
            raise SystemExit("单个归档文件不能超过 5 MiB，请先拆分再上传。")
        if content_size != int(item.get("size", -1)):
            raise SystemExit("Session export file size does not match its manifest")
        if sha256_file(candidate) != item.get("sha256"):
            raise SystemExit("Session export checksum does not match its manifest")
        checked.append({**item, "source": candidate})
    return checked


def upload_bundle(args: argparse.Namespace) -> int:
    api_key = read_api_key(args.key_file)
    bundle = Path(args.bundle).expanduser()
    files = validate_bundle(bundle)
    api = KnowledgeApi(args.base_url, api_key=api_key)
    api.request("GET", "/api/v2/internal/migrations/whoami")
    if args.kb_id:
        kb_id = int(args.kb_id)
    else:
        kb = api.json(
            "POST",
            "/api/v2/internal/migrations/knowledge",
            {
                "name": args.kb_name,
                "description": "脱敏的 Codex 和 Claude 会话归档",
            },
        )
        kb_id = int(kb["id"])
    directories = api.request("GET", f"/api/v2/internal/migrations/knowledge/{kb_id}/directories")
    if not directories:
        raise RuntimeError(
            f"请打开 {args.base_url.rstrip('/')}/warehouse?kb={kb_id} 为此知识库连接读写目录，"
            f"然后使用 --kb-id {kb_id} 重新上传。"
        )
    choices = [item for item in directories if (not args.authorization_id or item["warehouse_authorization_id"] == args.authorization_id)
               and (not args.session_root or item["session_root"] == args.session_root.rstrip("/"))]
    if len(choices) != 1:
        raise RuntimeError(f"请使用 --kb-id {kb_id} 和 --authorization-id、--session-root 选择唯一目录："
                           + json.dumps(directories, ensure_ascii=False))
    authorization_id = choices[0]["warehouse_authorization_id"]
    session_root = choices[0]["session_root"]
    uploaded = 0
    for item in files:
        relative_path = str(item["path"])
        parts = Path(relative_path).parts
        target_dir = session_root + "/" + "/".join(parts[1:-1])
        api.multipart_upload(f"/api/v2/internal/migrations/knowledge/{kb_id}/sessions:upload", item["source"], target_dir, authorization_id)
        uploaded += 1
    binding = api.json(
        "POST",
        f"/api/v2/internal/migrations/knowledge/{kb_id}/bindings",
        {
            "source_path": session_root,
            "scope_type": "directory",
            "warehouse_authorization_id": authorization_id,
        },
    )
    task = api.json(
        "POST",
        f"/api/v2/internal/migrations/knowledge/{kb_id}/tasks:importfrombindings",
        {"binding_ids": [int(binding["id"]) ]},
    )
    print(json.dumps({"kb_id": kb_id, "uploaded": uploaded, "binding_id": binding.get("id"), "task_id": task.get("id")}, ensure_ascii=False))
    return 0


def show_task(args: argparse.Namespace) -> int:
    api = KnowledgeApi(args.base_url, api_key=read_api_key(args.key_file))
    task = api.request("GET", f"/api/v2/internal/migrations/tasks/{args.task_id}")
    print(json.dumps(task, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export and migrate local Codex and Claude sessions to Knowledge.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    export = subparsers.add_parser("export", help="read local session stores and produce a redacted bundle")
    export.add_argument("--output", required=True)
    export.add_argument("--codex-db", type=Path, default=DEFAULT_CODEX_DB)
    export.add_argument("--claude-root", type=Path, default=DEFAULT_CLAUDE_ROOT)
    export.set_defaults(handler=lambda args: (print(json.dumps(export_bundle(Path(args.output), args.codex_db, args.claude_root), ensure_ascii=False, indent=2)) or 0))

    upload = subparsers.add_parser("upload", help="upload an exported bundle using the migration API key")
    upload.add_argument("--bundle", required=True)
    upload.add_argument("--base-url", default=os.environ.get("KNOWLEDGE_BASE_URL", "http://127.0.0.1:8002"))
    upload.add_argument("--key-file", default="")
    upload.add_argument("--kb-id", type=int)
    upload.add_argument("--kb-name", default="Agent 会话归档")
    upload.add_argument("--authorization-id", help="Select one knowledge base directory authorization")
    upload.add_argument("--session-root", help="Select one archive root when multiple directories are available")
    upload.set_defaults(handler=upload_bundle)

    status = subparsers.add_parser("status", help="check an import task using the migration API key")
    status.add_argument("--task-id", type=int, required=True)
    status.add_argument("--base-url", default=os.environ.get("KNOWLEDGE_BASE_URL", "http://127.0.0.1:8002"))
    status.add_argument("--key-file", default="")
    status.set_defaults(handler=show_task)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    return int(args.handler(args))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
