from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text

# Isolate every test from developer configuration and configure test-only
# dependencies through the same TOML file the application uses.
from knowledge.core import settings as settings_module

_test_config_tempdir = tempfile.TemporaryDirectory(prefix="knowledge-tests-")
_test_config_root = Path(_test_config_tempdir.name)
settings_module._PROJECT_ROOT = _test_config_root
database_url = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://knowledge:knowledge@127.0.0.1:5432/knowledge_test?gssencmode=disable"
)
(_test_config_root / "knowledge.toml").write_text(
    "[application]\n"
    f"database_url = {json.dumps(database_url)}\n"
    "[vector_store]\n"
    'vector_store_mode = "db"\n'
    "[model]\n"
    'model_provider_mode = "mock"\n',
    encoding="utf-8",
)


def pytest_sessionstart(session: pytest.Session) -> None:
    import knowledge.models  # noqa: F401
    from knowledge.db.base import Base
    from knowledge.db.migrations import stamp_head
    from knowledge.db.schema import ensure_runtime_schema
    from knowledge.db.session import engine

    with engine.begin() as connection:
        schema_name = connection.execute(text("SELECT current_schema()")).scalar_one()
        if not schema_name:
            raise RuntimeError("TEST_DATABASE_URL must resolve to a current PostgreSQL schema")
        quoted_schema = connection.dialect.identifier_preparer.quote(schema_name)
        connection.exec_driver_sql(f"DROP SCHEMA {quoted_schema} CASCADE")
        connection.exec_driver_sql(f"CREATE SCHEMA {quoted_schema}")
    Base.metadata.create_all(bind=engine)
    ensure_runtime_schema(engine)
    # Build the schema directly from the models for speed, then mark it at head so
    # the app lifespan's upgrade_to_head() is a no-op during tests.
    stamp_head()


@pytest.fixture(autouse=True)
def reset_api_rate_limiter():
    from knowledge.api.rate_limit import rate_limiter

    rate_limiter.clear()
    yield
    rate_limiter.clear()


@pytest.fixture
def warehouse_files(monkeypatch):
    """In-memory Warehouse Tool, isolated by the actual grant used on each call."""
    import base64

    from knowledge.adapters.warehouse_tool import WarehouseToolAssetStore
    from knowledge.ports.storage import AssetStoreError

    objects = {}

    def call(self, context, name, arguments):
        token = self._token(context)
        assert not hasattr(context, "fallback_authorization")
        path = arguments.get("path") or arguments["prefix"]
        assert path.startswith(context.credential_root + "/")
        files = objects.setdefault("wauth_" + token, {})
        if name == "warehouse.object.put":
            if path in files and not arguments.get("overwrite"):
                raise AssetStoreError("conflict")
            data = arguments["content"]
            files[path] = base64.b64decode(data) if arguments["encoding"] == "base64" else data.encode()
            return {"path": path, "size": len(files[path])}
        if name == "warehouse.object.list":
            return {"objects": [{"path": key, "size": len(value)} for key, value in files.items() if key.startswith(path)]}
        if name == "warehouse.object.read":
            if path not in files:
                raise AssetStoreError("not_found")
            return {"encoding": "base64", "content": base64.b64encode(files[path]).decode()}
        raise AssertionError(name)

    monkeypatch.setattr(WarehouseToolAssetStore, "_call", call)
    return objects

@pytest.fixture
def directory_store(monkeypatch, tmp_path):
    from knowledge.adapters.warehouse_tool import WarehouseToolAssetStore
    from tests import helpers

    monkeypatch.setattr(helpers, "store_root", tmp_path, raising=False)
    monkeypatch.setattr(WarehouseToolAssetStore, "_call", helpers.directory_call)
