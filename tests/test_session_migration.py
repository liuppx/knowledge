from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from scripts.knowledge_session_migration import export_bundle


def _create_codex_fixture(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        """
        CREATE TABLE thread_items (
            thread_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            rollout_ordinal INTEGER NOT NULL,
            created_at_ms INTEGER NOT NULL,
            item_json TEXT NOT NULL,
            item_type TEXT NOT NULL
        )
        """
    )
    rows = [
        (
            "codex-session",
            "turn-1",
            "user-1",
            1,
            1797730000000,
            json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "请检查 token=sk-123456789012345"}]}),
            "userMessage",
        ),
        (
            "codex-session",
            "turn-1",
            "command-1",
            3,
            1797730002000,
            json.dumps({"type": "commandExecution", "command": "print(secret='sk-abcdefghijklmnopqrstuvwx')", "aggregatedOutput": "private tool output"}),
            "commandExecution",
        ),
        (
            "codex-session",
            "turn-1",
            "file-1",
            4,
            1797730003000,
            json.dumps({"type": "fileChange", "changes": [{"path": "/Users/private/repo/file.txt"}]}),
            "fileChange",
        ),
        (
            "codex-session",
            "turn-1",
            "agent-1",
            2,
            1797730001000,
            json.dumps({"type": "agentMessage", "text": "已检查"}),
            "agentMessage",
        ),
    ]
    connection.executemany("INSERT INTO thread_items VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    connection.commit()
    connection.close()


def test_export_bundle_normalizes_and_redacts_both_providers(tmp_path: Path):
    codex_db = tmp_path / "thread_history.sqlite"
    _create_codex_fixture(codex_db)
    claude_root = tmp_path / "claude" / "projects" / "-Users-demo-repo"
    claude_root.mkdir(parents=True)
    (claude_root / "claude-session.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"type": "user", "message": {"content": "邮箱 test@example.com"}, "timestamp": "2026-12-20T00:00:00Z"}),
                json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "已完成"}]}, "timestamp": "2026-12-20T00:01:00Z"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    output = tmp_path / "bundle"
    manifest = export_bundle(output, codex_db, tmp_path / "claude" / "projects")

    assert manifest["session_counts"] == {"codex": 1, "claude": 1}
    documents = list((output / "sessions").glob("**/*.md"))
    assert len(documents) == 2
    text = "\n".join(path.read_text(encoding="utf-8") for path in documents)
    assert "[REDACTED_SECRET]" in text or "[REDACTED_TOKEN]" in text
    assert "[REDACTED_EMAIL]" in text
    assert "private tool output" not in text
    assert "print(secret" not in text
    assert "/Users/private" not in text
    assert (output / "manifest.json").exists()
    assert (output / "checksums.sha256").exists()


def test_export_uses_safe_paths_and_private_file_permissions(tmp_path: Path):
    codex_db = tmp_path / "thread_history.sqlite"
    _create_codex_fixture(codex_db)
    output = tmp_path / "bundle"
    export_bundle(output, codex_db, tmp_path / "missing-claude-root")

    assert output.stat().st_mode & 0o077 == 0
    assert all(file.stat().st_mode & 0o077 == 0 for file in output.rglob("*" ) if file.is_file())
    assert all(".." not in Path(item["path"]).parts for item in json.loads((output / "manifest.json").read_text())["files"])

def test_upload_selects_a_single_archive_and_preserves_month(tmp_path, monkeypatch):
    from argparse import Namespace

    import pytest

    from scripts import knowledge_session_migration as migration

    codex = tmp_path / "test.sqlite"
    _create_codex_fixture(codex)
    bundle = tmp_path / "bundle"
    manifest = export_bundle(bundle, codex, tmp_path / "empty")
    month = "/".join(Path(manifest["files"][0]["path"]).parts[2:-1])
    monkeypatch.setattr(migration, "read_api_key", lambda _: "test")
    args = Namespace(bundle=bundle, base_url="https://knowledge.example", key_file=None, kb_id=7,
                     authorization_id=None, session_root=None)
    directories = []
    uploads = []
    bindings = []

    def send(self, method, path, **kwargs):
        if path.endswith("/whoami"):
            return {}
        if path.endswith("/directories"):
            return directories
        if path.endswith("/sessions:upload"):
            uploads.append(kwargs["body"])
            return {}
        if path.endswith("/bindings"):
            bindings.append(json.loads(kwargs["body"]))
            return {"id": 11}
        assert path.endswith("/tasks:importfrombindings")
        assert json.loads(kwargs["body"]) == {"binding_ids": [11]}
        return {"id": 12}

    monkeypatch.setattr(migration.KnowledgeApi, "request", send)
    with pytest.raises(RuntimeError, match="--kb-id 7"):
        migration.upload_bundle(args)
    directory = {"warehouse_authorization_id": "wauth_test", "session_root": "/personal/demo/agent-sessions/7"}
    directories.extend([directory, {**directory, "session_root": "/services/team/agent-sessions/7"}])
    with pytest.raises(RuntimeError, match="--session-root"):
        migration.upload_bundle(args)
    assert not uploads
    directories.pop()
    assert migration.upload_bundle(args) == 0
    assert len(uploads) == 1
    assert b'name="warehouse_authorization_id"\r\n\r\nwauth_test' in uploads[0]
    assert f"/personal/demo/agent-sessions/7/codex/{month}".encode() in uploads[0]
    assert bindings == [{"source_path": directory["session_root"], "scope_type": "directory",
                         "warehouse_authorization_id": "wauth_test"}]
