from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPGRADE_SCRIPT = ROOT / "scripts" / "upgrade.sh"


def _release(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def _run_copy_config(current: Path, target: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(UPGRADE_SCRIPT), "copy-config", str(current), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env=os.environ.copy(),
    )


def _run_prepare(current: Path, target: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    return subprocess.run(
        ["bash", str(UPGRADE_SCRIPT), "prepare", str(current), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )


def _install_config_validator(target: Path) -> None:
    scripts_dir = target / "scripts"
    settings_dir = target / "knowledge" / "core"
    scripts_dir.mkdir(parents=True)
    settings_dir.mkdir(parents=True)
    shutil.copy2(ROOT / "scripts" / "validate_config.py", scripts_dir / "validate_config.py")
    shutil.copy2(ROOT / "knowledge" / "core" / "settings.py", settings_dir / "settings.py")


def test_copy_config_copies_root_toml_with_permissions_and_ignores_legacy_files(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    (current / "config").mkdir()

    (current / ".env").write_text("DATABASE_URL=postgresql://old/knowledge\n", encoding="utf-8")
    (current / "config" / "local.toml").write_text(
        '[application]\napp_name = "legacy"\n', encoding="utf-8"
    )
    current_toml = current / "knowledge.toml"
    current_toml.write_text('[application]\napp_name = "current"\n', encoding="utf-8")
    current_toml.chmod(0o640)

    result = _run_copy_config(current, target)

    assert result.returncode == 0, result.stderr
    new_toml = target / "knowledge.toml"
    assert new_toml.read_text(encoding="utf-8") == current_toml.read_text(encoding="utf-8")
    assert new_toml.stat().st_mode & 0o777 == 0o640
    assert not (target / ".env").exists()


def test_copy_config_uses_root_toml_and_ignores_legacy_local(tmp_path: Path) -> None:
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
    assert not (target / ".env").exists()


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


def test_prepare_rejects_legacy_only_config_before_service_is_stopped(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    (current / "config").mkdir()
    (current / "config" / "local.toml").write_text(
        '# template only\n[application]\n# app_env = "production"\n', encoding="utf-8"
    )
    (current / ".env").write_text("DATABASE_URL=postgresql://db/knowledge\n", encoding="utf-8")

    _install_config_validator(target)
    result = _run_prepare(current, target)

    assert result.returncode != 0
    assert "No active Knowledge configuration" in result.stderr


def test_external_config_path_does_not_satisfy_upgrade_configuration(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    shared_config = tmp_path / "shared" / "knowledge.toml"
    shared_config.parent.mkdir()
    shared_config.write_text('[application]\napp_name = "external"\n', encoding="utf-8")
    environment = os.environ.copy()
    environment["KNOWLEDGE_CONFIG_FILE"] = str(shared_config)

    result = subprocess.run(
        ["bash", str(UPGRADE_SCRIPT), "prepare", str(current), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert result.returncode != 0
    assert "No active Knowledge configuration" in result.stderr
    assert not (target / "knowledge.toml").exists()


def test_prepare_rejects_removed_settings_before_stopping_current_release(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    _install_config_validator(target)
    (current / "knowledge.toml").write_text(
        '[application]\napp_name = "current"\nidentity_trust_dir = "/old/trust"\n',
        encoding="utf-8",
    )

    result = _run_prepare(current, target)

    assert result.returncode != 0
    assert "Unknown settings" in result.stderr
    assert "identity_trust_dir" in result.stderr


def test_prepare_accepts_current_settings_before_stopping_current_release(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    _install_config_validator(target)
    (current / "knowledge.toml").write_text(
        '[application]\napp_name = "current"\ndebug = false\n', encoding="utf-8"
    )

    result = _run_prepare(current, target)

    assert result.returncode == 0, result.stderr
    assert "configuration is valid" in result.stdout


def test_prepare_rejects_malformed_toml_before_stopping_current_release(tmp_path: Path) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    _install_config_validator(target)
    (current / "knowledge.toml").write_text(
        '[application\napp_name = "current"\n', encoding="utf-8"
    )

    result = _run_prepare(current, target)

    assert result.returncode != 0
    assert "Invalid Knowledge configuration" in result.stderr
