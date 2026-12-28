from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UPGRADE_SCRIPT = ROOT / "scripts" / "upgrade.sh"


def _release(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def _run_copy_config(current: Path, target: Path) -> subprocess.CompletedProcess[str]:
    _install_config_validator(target)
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
    scripts_dir.mkdir(parents=True, exist_ok=True)
    settings_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "scripts" / "validate_config.py", scripts_dir / "validate_config.py")
    shutil.copy2(ROOT / "knowledge" / "core" / "model_gateway.py", settings_dir / "model_gateway.py")
    shutil.copy2(ROOT / "knowledge" / "core" / "origins.py", settings_dir / "origins.py")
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


@pytest.mark.parametrize(("mode", "url", "problem"), [
    ("openai", "https://router.example", "openai_compatible"),
    ("mock", "", "model_provider_mode"),
    ("openai_compatible", " ", "model_gateway_base_url"),
    ("openai_compatible", "https://router.example/v1?key=do-not-print", "model_gateway_base_url"),
    ("openai_compatible", "https://router.example", ""),
])
def test_upgrade_checks_model_settings_before_copy(tmp_path: Path, mode: str, url: str, problem: str) -> None:
    current = _release(tmp_path / "current")
    target = _release(tmp_path / "target")
    _install_config_validator(target)
    original = (
        '[application]\napp_env = "production"\n[model]\n'
        f'model_provider_mode = "{mode}"\nmodel_gateway_base_url = "{url}"\n'
        'model_gateway_api_key = "do-not-print"\n'
    )
    (current / "knowledge.toml").write_text(original)
    for result in (_run_prepare(current, target), _run_copy_config(current, target)):
        assert "do-not-print" not in result.stderr + result.stdout
        if problem:
            assert result.returncode != 0 and problem in result.stderr
            assert not (target / "knowledge.toml").exists()
        else:
            assert result.returncode == 0, result.stderr
            assert (target / "knowledge.toml").read_text() == original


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


PREVIOUS_CONFIG = """[application]
identity_app_id = "app-a"
identity_redirect_uri = "http://app.example/auth/passport/callback"

[warehouse]
warehouse_base_url = "https://store.example"
warehouse_api_base_url = ""
warehouse_public_base_url = "https://store.example/"
warehouse_oauth_client_id = "app-a"
warehouse_authorization_redirect_uri = "https://app.example/warehouse/authorize/callback"
s3_endpoint_url = ""
s3_region = ""
warehouse_app_id = "existing-folder"
warehouse_webdav_prefix = "/dav"
warehouse_apps_prefix = "/apps"
warehouse_gateway_mode = ""
warehouse_mock_root = ".mock_warehouse"
object_storage_region = "us-east-1"
object_storage_endpoint = "https://s3.example"
token_encryption_secret = "unchanged" # keep this
"""


def test_upgrade_migrates_only_the_target_and_is_repeatable(tmp_path: Path):
    current, target = _release(tmp_path / "current"), _release(tmp_path / "target")
    _install_config_validator(target)
    source = current / "knowledge.toml"
    source.write_text(PREVIOUS_CONFIG)
    source.chmod(0o600)
    assert _run_prepare(current, target).returncode == 0
    assert not (target / "knowledge.toml").exists()
    result = _run_copy_config(current, target)
    assert result.returncode == 0, result.stderr
    assert source.read_text() == PREVIOUS_CONFIG
    migrated = target / "knowledge.toml"
    assert migrated.stat().st_mode & 0o777 == 0o600
    assert "# keep this" in migrated.read_text()
    cfg = tomllib.loads(migrated.read_text())
    assert cfg["application"] == {"identity_app_id": "app-a"}
    assert cfg["warehouse"] == {
        "warehouse_base_url": "https://store.example",
        "token_encryption_secret": "unchanged",
    }
    assert "s3_endpoint_url" not in migrated.read_text()
    assert "s3_region" not in migrated.read_text()
    assert "identity_redirect_uri" not in migrated.read_text()
    next_release = _release(tmp_path / "next")
    assert _run_copy_config(target, next_release).returncode == 0
    assert (next_release / "knowledge.toml").read_bytes() == migrated.read_bytes()


@pytest.mark.parametrize("old, new", [
    ('warehouse_oauth_client_id = "app-a"', 'warehouse_oauth_client_id = "app-b"'),
    ('warehouse_api_base_url = ""', 'warehouse_api_base_url = "https://other.example"'),
    ('/warehouse/authorize/callback', '/wrong'),
    ('warehouse_base_url = "https://store.example"', 'warehouse_base_url = ""'),
    ('[warehouse]', '[warehouse]\nidentity_app_id = "app-b"'),
    (
        'warehouse_authorization_redirect_uri = "https://app.example/warehouse/authorize/callback"',
        'warehouse_authorization_redirect_uri = "http://app.example/warehouse/authorize/callback"',
    ),
])
def test_prepare_rejects_ambiguous_migration(tmp_path: Path, old: str, new: str):
    current, target = _release(tmp_path / "current"), _release(tmp_path / "target")
    _install_config_validator(target)
    (current / "knowledge.toml").write_text(PREVIOUS_CONFIG.replace(old, new))
    assert _run_prepare(current, target).returncode != 0
    assert not (target / "knowledge.toml").exists()


def test_upgrade_handles_only_retired_callback_without_warehouse_config(tmp_path: Path):
    current, target = _release(tmp_path / "current"), _release(tmp_path / "target")
    source = current / "knowledge.toml"
    source.write_text('identity_redirect_uri = "http://app.example/auth/passport/callback"\n[auth]\nidentity_app_id = "a"\n')
    result = _run_copy_config(current, target)
    assert result.returncode == 0, result.stderr
    assert tomllib.loads((target / "knowledge.toml").read_text()) == {"auth": {"identity_app_id": "a"}}


def test_migration_rejects_changes_to_unrelated_multiline_values(tmp_path: Path):
    current, target = _release(tmp_path / "current"), _release(tmp_path / "target")
    source = current / "knowledge.toml"
    source.write_text(PREVIOUS_CONFIG + 'app_name = """example\ns3_region = other\n"""\n')
    result = _run_copy_config(current, target)
    assert result.returncode != 0
    assert not (target / "knowledge.toml").exists()
