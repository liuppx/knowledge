from __future__ import annotations

import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UPGRADE_SCRIPT = ROOT / "scripts" / "upgrade.sh"


def _release(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def _run_copy_config(current: Path, target: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.pop("KNOWLEDGE_CONFIG_DIR", None)
    environment.pop("KNOWLEDGE_CONFIG_FILE", None)
    environment.pop("KNOWLEDGE_ENV_FILE", None)
    return subprocess.run(
        ["bash", str(UPGRADE_SCRIPT), "copy-config", str(current), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )


def test_copy_config_migrates_legacy_env_and_toml_with_permissions(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    (current / "config").mkdir()

    old_env = current / ".env"
    old_env.write_text("DATABASE_URL=postgresql://db/knowledge\n", encoding="utf-8")
    old_env.chmod(0o600)
    old_toml = current / "config" / "local.toml"
    old_toml.write_text('[application]\napp_env = "production"\n', encoding="utf-8")
    old_toml.chmod(0o640)

    result = _run_copy_config(current, target)

    assert result.returncode == 0, result.stderr
    assert (target / ".env").read_text(encoding="utf-8") == old_env.read_text(encoding="utf-8")
    assert (target / ".env").stat().st_mode & 0o777 == 0o600
    new_toml = target / "knowledge.toml"
    assert new_toml.read_text(encoding="utf-8") == old_toml.read_text(encoding="utf-8")
    assert new_toml.stat().st_mode & 0o777 == 0o640


def test_copy_config_prefers_current_toml_filename(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    (current / "config").mkdir()
    (current / "knowledge.toml").write_text(
        '[application]\napp_name = "current"\n', encoding="utf-8"
    )
    (current / "config" / "local.toml").write_text(
        '[application]\napp_name = "legacy"\n', encoding="utf-8"
    )

    result = _run_copy_config(current, target)

    assert result.returncode == 0, result.stderr
    assert (target / "knowledge.toml").read_text(encoding="utf-8") == (
        '[application]\napp_name = "current"\n'
    )


def test_copy_config_does_not_treat_comment_only_template_as_active(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    (current / "config").mkdir()
    (current / "config" / "local.toml").write_text(
        '# local overrides\n[application]\n# app_env = "production"\n', encoding="utf-8"
    )

    result = _run_copy_config(current, target)

    assert result.returncode != 0
    assert "No active Knowledge configuration" in result.stderr


def test_prepare_rejects_missing_config_before_service_is_stopped(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    (current / "config").mkdir()
    (current / "config" / "local.toml").write_text(
        '# template only\n[application]\n# app_env = "production"\n', encoding="utf-8"
    )

    environment = os.environ.copy()
    environment.pop("KNOWLEDGE_CONFIG_DIR", None)
    environment.pop("KNOWLEDGE_CONFIG_FILE", None)
    environment.pop("KNOWLEDGE_ENV_FILE", None)
    result = subprocess.run(
        ["bash", str(UPGRADE_SCRIPT), "prepare", str(current), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert result.returncode != 0
    assert "No active Knowledge configuration" in result.stderr


def test_copy_config_preserves_external_env_file(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    shared_env = tmp_path / "shared.env"
    shared_env.write_text("DATABASE_URL=postgresql://db/knowledge\n", encoding="utf-8")
    environment = os.environ.copy()
    environment["KNOWLEDGE_ENV_FILE"] = str(shared_env)
    environment.pop("KNOWLEDGE_CONFIG_DIR", None)
    environment.pop("KNOWLEDGE_CONFIG_FILE", None)

    result = subprocess.run(
        ["bash", str(UPGRADE_SCRIPT), "copy-config", str(current), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert result.returncode == 0, result.stderr
