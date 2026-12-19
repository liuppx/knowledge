from __future__ import annotations

import runpy
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations/versions/20261219_1200-wallet_identity_schema_repair.py"


def _upgrade_on_sqlite(engine) -> None:
    migration = runpy.run_path(str(MIGRATION))
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration["upgrade"]()


def test_wallet_identity_migration_adds_missing_column_and_unique_index():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE wallet_users (wallet_address VARCHAR(64) PRIMARY KEY, created_at DATETIME NOT NULL)"
        ))

    _upgrade_on_sqlite(engine)

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("wallet_users")}
    indexes = inspector.get_indexes("wallet_users")
    assert "identity_did" in columns
    assert any(
        index["name"] == "ix_wallet_users_identity_did"
        and index["unique"]
        and index["column_names"] == ["identity_did"]
        for index in indexes
    )


def test_wallet_identity_migration_repairs_index_without_replacing_column():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE wallet_users (wallet_address VARCHAR(64) PRIMARY KEY, identity_did VARCHAR(255))"
        ))
        connection.execute(text(
            "INSERT INTO wallet_users (wallet_address, identity_did) VALUES ('0xexisting', 'did:yeying:wid_existing')"
        ))

    _upgrade_on_sqlite(engine)

    inspector = inspect(engine)
    assert [column["name"] for column in inspector.get_columns("wallet_users")].count("identity_did") == 1
    assert any(index["unique"] and index["column_names"] == ["identity_did"] for index in inspector.get_indexes("wallet_users"))
    with engine.connect() as connection:
        assert connection.execute(text("SELECT identity_did FROM wallet_users WHERE wallet_address='0xexisting'")).scalar_one() == "did:yeying:wid_existing"
