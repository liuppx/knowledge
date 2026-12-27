from __future__ import annotations

from pathlib import Path

import pytest
from pydantic_settings import SettingsError

from knowledge.core import settings as settings_module
from knowledge.core.origins import request_origin
from knowledge.core.settings import (
    ProductionConfigError,
    Settings,
    TomlSettingsSource,
    get_settings,
)


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolated configuration directory for the single supported TOML file."""
    monkeypatch.setattr(settings_module, "_PROJECT_ROOT", tmp_path)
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


def test_local_toml_is_ignored_when_current_config_exists(config_dir: Path) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_name = "from-current-config"\n')
    _write(config_dir, "local.toml", '[application]\napp_name = "from-legacy-config"\n')
    assert Settings().app_name == "from-current-config"


def test_environment_does_not_override_config_file(config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_name = "from-config"\n')
    monkeypatch.setenv("APP_NAME", "from-env")
    assert Settings().app_name == "from-config"


def test_dotenv_is_not_a_settings_source(config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_name = "from-config"\n')
    env_file = _write(config_dir, "test.env", "APP_NAME=from-dotenv\n")
    monkeypatch.setenv("KNOWLEDGE_ENV_FILE", str(env_file))
    assert Settings().app_name == "from-config"
    assert Settings(_env_file=env_file).app_name == "from-config"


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


def test_local_toml_alone_does_not_configure_settings(config_dir: Path) -> None:
    _write(config_dir, "local.toml", '[application]\napp_name = "from-old-config"\n')
    assert Settings().app_name == "knowledge"


def test_malformed_toml_names_the_file(config_dir: Path) -> None:
    _write(config_dir, "knowledge.toml", "[application\nnot valid")
    with pytest.raises(SettingsError, match="knowledge.toml"):
        Settings()


def test_unknown_key_fails_fast(config_dir: Path) -> None:
    _write(config_dir, "knowledge.toml", '[application]\napp_nmae = "typo"\n')
    with pytest.raises(SettingsError, match="app_nmae"):
        Settings()


def test_settings_sources_exclude_environment_and_use_toml() -> None:
    sources = Settings.settings_customise_sources(
        Settings,
        init_settings=None,
        env_settings="env",
        dotenv_settings="dotenv",
        file_secret_settings="secrets",
    )  # type: ignore[arg-type]
    toml_sources = [source for source in sources if isinstance(source, TomlSettingsSource)]
    assert "env" not in sources
    assert "dotenv" not in sources
    assert sources[1] == "secrets"
    assert [source.file_path.name for source in toml_sources] == ["knowledge.toml"]


def test_config_path_is_always_release_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings_module, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("KNOWLEDGE_CONFIG_FILE", "/etc/knowledge/other.toml")
    monkeypatch.setenv("KNOWLEDGE_CONFIG_DIR", "/etc/knowledge")
    assert settings_module.config_path() == tmp_path / "knowledge.toml"


def test_shipped_toml_template_declares_all_settings() -> None:
    template = Path(settings_module.__file__).resolve().parents[2] / "knowledge.toml.template"
    declared = TomlSettingsSource(Settings, template)()
    assert set(declared) == set(Settings.model_fields)
    intentional_template_values = {
        "jwt_secret": "replace-with-a-random-secret",
        "warehouse_base_url": "https://warehouse.example",
        "warehouse_mock_root": ".mock_warehouse",
        "local_file_connector_root": ".local_source_files",
    }
    for key, value in declared.items():
        if key in intentional_template_values:
            assert value == intentional_template_values[key]
        else:
            assert value == Settings.model_fields[key].default, key
    settings = Settings(**declared)
    assert settings.app_env == "development"
    assert settings.debug is True


def test_production_guard_sees_config_file_values(config_dir: Path) -> None:
    _write(
        config_dir,
        "knowledge.toml",
        '[application]\napp_env = "production"\ndebug = false\n'
        'jwt_secret = "change-me-in-production"\ntoken_encryption_secret = "real-secret"\n'
        '[model]\nmodel_provider_mode = "openai_compatible"\n'
        'model_gateway_base_url = "http://router.test/v1"\n',
    )
    with pytest.raises(ProductionConfigError, match="jwt_secret"):
        get_settings()

    get_settings.cache_clear()
    _write(
        config_dir,
        "knowledge.toml",
        '[application]\napp_env = "production"\ndebug = false\n'
        'jwt_secret = "a-real-long-random-secret"\ntoken_encryption_secret = "real-secret"\n'
        '[model]\nmodel_provider_mode = "openai_compatible"\n'
        'model_gateway_base_url = "http://router.test/v1"\n',
    )
    settings = get_settings()
    assert settings.app_env == "production"
    assert settings.debug is False
    assert settings.model_provider_mode == "openai_compatible"


@pytest.mark.parametrize("key", ["warehouse_base_url"])
@pytest.mark.parametrize("origin", [
    "http://remote.example", "https://host/api", "https://host?x", "https://host#x",
    "https://host:65536", "https://user@host", "https://host\\other", "https://host:bad",
])
def test_service_origins_reject_non_origins(config_dir: Path, key: str, origin: str):
    with pytest.raises(ValueError):
        Settings(**{key: origin})


@pytest.mark.parametrize("callback", [
    "http://knowledge.example/auth/passport/callback",
    "https://knowledge.example/auth/passport/callback?x=1",
    "https://user@knowledge.example/auth/passport/callback",
    "https://knowledge.example/auth/passport/callback",
    "https://knowledge.example",
])
def test_identity_callback_rejects_invalid_urls(config_dir: Path, callback: str):
    with pytest.raises(ValueError):
        Settings(identity_redirect_uri=callback)


@pytest.mark.parametrize(("scheme", "host", "expected"), [
    ("https", "knowledge.example", "https://knowledge.example"),
    ("https", "knowledge.example:8443", "https://knowledge.example:8443"),
    ("http", "localhost:8002", "http://localhost:8002"),
])
def test_public_request_origin(scheme: str, host: str, expected: str):
    assert request_origin(scheme, host) == expected


@pytest.mark.parametrize(("scheme", "host"), [
    ("http", "knowledge.example"),
    ("https", "knowledge.example,attacker.example"),
    ("https", " knowledge.example"),
    ("https", "knowledge.example/path"),
])
def test_public_request_origin_rejects_untrusted_values(scheme: str, host: str):
    with pytest.raises(ValueError):
        request_origin(scheme, host)


def test_old_settings_not_accepted_at_runtime(config_dir: Path):
    _write(config_dir, "knowledge.toml", '[warehouse]\nwarehouse_api_base_url = ""\n')
    with pytest.raises(SettingsError, match="warehouse_api_base_url"):
        Settings()


def test_s3_aliases_are_not_runtime_settings(config_dir: Path):
    _write(config_dir, "knowledge.toml", '[warehouse]\ns3_endpoint_url = ""\n')
    with pytest.raises(SettingsError, match="s3_endpoint_url"):
        Settings()
