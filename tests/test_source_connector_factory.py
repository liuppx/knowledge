from __future__ import annotations

import pytest

from knowledge.adapters.connectors import GitHubRepositoryConnector, LocalFileConnector
from knowledge.core.settings import get_settings
from knowledge.services.source_connectors import (
    build_source_connector,
    build_source_connector_for_type,
)


def test_source_connector_factory_defaults_to_warehouse(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "source_connector_mode", "warehouse")

    assert build_source_connector() is None


def test_source_connector_factory_can_select_local_file(monkeypatch, tmp_path) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "source_connector_mode", "local_file")
    monkeypatch.setattr(settings, "local_file_connector_root", str(tmp_path))

    connector = build_source_connector()

    assert isinstance(connector, LocalFileConnector)
    assert connector.health()["base_dir"] == str(tmp_path.resolve())


def test_source_connector_factory_can_select_github_repository(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "source_connector_mode", "github_repository")
    monkeypatch.setattr(settings, "github_connector_access_token", "token")

    connector = build_source_connector()

    assert isinstance(connector, GitHubRepositoryConnector)
    assert connector.health()["authenticated"] is True
    assert isinstance(build_source_connector_for_type("github_repository"), GitHubRepositoryConnector)


def test_source_connector_factory_rejects_unknown_mode(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "source_connector_mode", "unknown")

    with pytest.raises(ValueError, match="unsupported"):
        build_source_connector()
