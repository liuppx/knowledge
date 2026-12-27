from __future__ import annotations

import runpy
from pathlib import Path

import knowledge.models  # noqa: F401
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect

from knowledge.db.schema_repair import repair_adopted_schema


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations/versions/20261223_1200-warehouse_authorizations.py"


def _upgrade_on_connection(connection) -> None:
    migration = runpy.run_path(str(MIGRATION))
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        migration["upgrade"]()


def test_warehouse_authorization_migration_adopts_tables_created_from_current_metadata():
    engine = create_engine("sqlite://")

    with engine.begin() as connection:
        repair_adopted_schema(connection)
        _upgrade_on_connection(connection)
        # The 20261219 schema-repair migration uses current model metadata. Its
        # create_all call can create these objects before this revision runs.
        # Applying the revision again also proves each DDL operation is guarded.
        _upgrade_on_connection(connection)

    inspector = inspect(engine)
    assert inspector.has_table("warehouse_authorizations")
    assert "warehouse_authorization_id" in {
        column["name"] for column in inspector.get_columns("sources")
    }
    assert "warehouse_authorization_id" in {
        column["name"] for column in inspector.get_columns("source_bindings")
    }
    assert any(
        index["name"] == "ix_warehouse_authorizations_state_hash" and index["unique"]
        for index in inspector.get_indexes("warehouse_authorizations")
    ) or any(
        constraint["column_names"] == ["state_hash"]
        for constraint in inspector.get_unique_constraints("warehouse_authorizations")
    )
    for table_name in ("sources", "source_bindings"):
        assert any(
            foreign_key["constrained_columns"] == ["warehouse_authorization_id"]
            and foreign_key["referred_table"] == "warehouse_authorizations"
            for foreign_key in inspector.get_foreign_keys(table_name)
        )


def test_analysis_scope_preserves_existing_runs_and_cannot_be_discarded_while_in_use():
    import pytest
    from sqlalchemy import text

    migration = runpy.run_path(str(ROOT / "migrations/versions/20261227_1610-analysis_warehouse_scope.py"))
    engine = create_engine("sqlite://")
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        connection.execute(text("CREATE TABLE agent_runs (id VARCHAR(64) PRIMARY KEY)"))
        connection.execute(text("INSERT INTO agent_runs (id) VALUES ('existing')"))
        migration["upgrade"]()
        migration["upgrade"]()
        assert connection.execute(text("SELECT warehouse_kb_id, warehouse_authorization_id FROM agent_runs")).one() == (None, None)
        connection.execute(text("INSERT INTO agent_runs VALUES ('new', 7, 'wauth_test')"))
        with pytest.raises(RuntimeError, match="Cannot discard"):
            migration["downgrade"]()
        connection.execute(text("DELETE FROM agent_runs WHERE id = 'new'"))
        migration["downgrade"]()
        assert connection.execute(text("SELECT * FROM agent_runs")).one() == ("existing",)
