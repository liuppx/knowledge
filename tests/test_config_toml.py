from __future__ import annotations

from pathlib import Path

import pytest
from pydantic_settings import SettingsError

from knowledge.core import settings as settings_module
from knowledge.core.settings import ProductionConfigError, Settings, TomlSettingsSource, get_settings


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolated config directory; the repo's config/ files are not read."""
    monkeypatch.setenv("KNOWLEDGE_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("KNOWLEDGE_CONFIG_FILE", raising=False)
    for name in (
        "APP_NAME",
        "DEBUG",
        "APP_ENV",
        "JWT_SECRET",
        "TOKEN_ENCRYPTION_SECRET",
        "WAREHOUSE_APP_ID",
        "CHUNK_SIZE",
    ):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def _write(config_dir: Path, name: str, body: str) -> Path:
    path = config_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_knowledge_toml_overrides_model_defaults(config_dir: Path) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_name = "from-config"\ndebug = false\n')
    settings = Settings()
    assert settings.app_name == "from-config"
    assert settings.debug is False
    assert settings.app_env == "development"


def test_legacy_local_toml_is_read_for_upgrade_compatibility(config_dir: Path) -> None:
    _write(config_dir, "local.toml", '[application]\napp_name = "from-legacy-config"\n')
    assert Settings().app_name == "from-legacy-config"


def test_new_knowledge_toml_precedes_legacy_local_toml(config_dir: Path) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_name = "from-current-config"\n')
    _write(config_dir, "local.toml", '[application]\napp_name = "from-legacy-config"\n')
    assert Settings().app_name == "from-current-config"


def test_environment_overrides_config_file(config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_name = "from-config"\n')
    monkeypatch.setenv("APP_NAME", "from-env")
    assert Settings().app_name == "from-env"


def test_dotenv_overrides_toml_but_not_process_env(config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_name = "from-config"\n')
    env_file = _write(config_dir, "test.env", "APP_NAME=from-dotenv\n")
    monkeypatch.setenv("KNOWLEDGE_ENV_FILE", str(env_file))
    assert Settings(_env_file=env_file).app_name == "from-dotenv"
    monkeypatch.setenv("APP_NAME", "from-env")
    assert Settings(_env_file=env_file).app_name == "from-env"


def test_tables_are_flattened_and_other_fields_keep_model_defaults(config_dir: Path) -> None:
    _write(
        config_dir,
        "knowledge.toml",
        '[application]\napp_name = "x"\n[warehouse]\nwarehouse_app_id = "y"\n[retrieval]\nchunk_size = 123\n',
    )
    settings = Settings()
    assert settings.app_name == "x"
    assert settings.warehouse_app_id == "y"
    assert settings.chunk_size == 123
    assert settings.app_env == "development"
    assert settings.worker_run_lease_ttl_seconds == 120


def test_missing_files_fall_back_to_model_defaults(config_dir: Path) -> None:
    settings = Settings()
    assert settings.app_name == "knowledge"
    assert settings.vector_store_mode == "db"


def test_malformed_toml_names_the_file(config_dir: Path) -> None:
    _write(config_dir, "knowledge.toml", "[application\nnot valid")
    with pytest.raises(SettingsError, match="knowledge.toml"):
        Settings()


def test_unknown_key_fails_fast(config_dir: Path) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_nmae = "typo"\n')
    with pytest.raises(SettingsError, match="app_nmae"):
        Settings()


def test_removed_identity_trust_dir_is_ignored_from_legacy_toml(config_dir: Path) -> None:
    _write(
        config_dir,
        "knowledge.toml",
        '[application]\napp_name = "current"\nidentity_trust_dir = "/old/node/trust"\n',
    )
    settings = Settings()
    assert settings.app_name == "current"
    assert "identity_trust_dir" not in Settings.model_fields
    assert "identity_trust_dir" not in TomlSettingsSource(Settings, config_dir / "knowledge.toml")()


def test_settings_sources_put_env_before_toml() -> None:
    sources = Settings.settings_customise_sources(
        Settings,
        init_settings=None,
        env_settings="env",
        dotenv_settings="dotenv",
        file_secret_settings="secrets",
    )  # type: ignore[arg-type]
    toml_sources = [source for source in sources if isinstance(source, TomlSettingsSource)]
    assert sources[1] == "env" and sources[2] == "dotenv"
    assert [source.file_path.name for source in toml_sources] == ["knowledge.toml", "local.toml"]


def test_config_path_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_CONFIG_DIR", "/custom/path")
    assert settings_module.config_path() == Path("/custom/path/knowledge.toml")
    assert settings_module.legacy_config_dir() == Path("/custom/path")
    monkeypatch.delenv("KNOWLEDGE_CONFIG_DIR")
    assert settings_module.config_path() == settings_module._PROJECT_ROOT / "knowledge.toml"
    assert settings_module.legacy_config_dir() == settings_module._PROJECT_ROOT / "config"


def test_config_file_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_CONFIG_FILE", "/etc/knowledge/knowledge.toml")
    assert settings_module.config_path() == Path("/etc/knowledge/knowledge.toml")


def test_shipped_toml_template_declares_all_settings() -> None:
    template = settings_module._PROJECT_ROOT / "knowledge.toml.template"
    declared = TomlSettingsSource(Settings, template)()
    assert set(declared) == set(Settings.model_fields)
    intentional_template_values = {
        "jwt_secret": "replace-with-a-random-secret",
        "warehouse_mock_root": ".mock_warehouse",
        "local_file_connector_root": ".local_source_files",
    }
    for key, value in declared.items():
        if key in intentional_template_values:
            assert value == intentional_template_values[key]
        else:
            assert value == Settings.model_fields[key].default, key
    settings = Settings(_env_file=None, **declared)
    assert settings.app_env == "development"
    assert settings.debug is True


def test_production_guard_sees_config_file_values(config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MODEL_PROVIDER_MODE", "openai_compatible")
    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://router.test/v1")
    monkeypatch.setenv("WAREHOUSE_GATEWAY_MODE", "")
    _write(
        config_dir,
        "knowledge.toml",
        '[application]\ndebug = false\njwt_secret = "change-me-in-production"\ntoken_encryption_secret = "real-secret"\n',
    )
    with pytest.raises(ProductionConfigError, match="JWT_SECRET"):
        get_settings()

    get_settings.cache_clear()
    _write(
        config_dir,
        "knowledge.toml",
        '[application]\ndebug = false\njwt_secret = "a-real-long-random-secret"\ntoken_encryption_secret = "real-secret"\n',
    )
    settings = get_settings()
    assert settings.app_env == "production"
    assert settings.debug is False
    assert settings.model_provider_mode == "openai_compatible"
