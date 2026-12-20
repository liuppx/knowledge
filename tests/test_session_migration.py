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
    manifest = export_bundle(output, codex_db, tmp_path / "claude" / "projects", include_tool_output=False)

    assert manifest["session_counts"] == {"codex": 1, "claude": 1}
    documents = list((output / "sessions").glob("**/*.md"))
    assert len(documents) == 2
    text = "\n".join(path.read_text(encoding="utf-8") for path in documents)
    assert "[REDACTED_SECRET]" in text or "[REDACTED_TOKEN]" in text
    assert "[REDACTED_EMAIL]" in text
    assert (output / "manifest.json").exists()
    assert (output / "checksums.sha256").exists()
