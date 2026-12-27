from __future__ import annotations

from uuid import uuid4

import knowledge.models
from sqlalchemy import MetaData, UniqueConstraint, create_engine, inspect, text

from knowledge.db.base import Base
from knowledge.db.schema_repair import repair_adopted_schema


def test_schema_repair_restores_missing_tables_and_additive_columns() -> None:
    engine = create_engine("sqlite://")
    expected_tables = {
        "warehouse_tool_credentials",
        "passport_subjects",
        "ontology_evidence_references",
        "ontology_objects",
        "ontology_relation_types",
        "unit_embeddings",
        "knowledge_item_relations",
        "ontology_assertions",
        "ontology_crosswalks",
        "ontology_external_identifiers",
        "ontology_identifier_conflicts",
        "ontology_identity_reviews",
        "ontology_release_records",
        "kdg_publications",
        "ontology_assertion_reviews",
        "ontology_conflict_resolutions",
        "ontology_identifier_conflict_reports",
    }
    with engine.begin() as connection:
        # Simulate the old create_all database adoption path, where the core
        # tables exist but were created before later migration columns existed.
        connection.execute(text("CREATE TABLE agent_runs (id VARCHAR(64) PRIMARY KEY, run_type VARCHAR(32), status VARCHAR(32))"))
        connection.execute(text("CREATE TABLE knowledge_items (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE knowledge_item_revisions (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE passport_login_sessions (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE memories_long_term (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE wallet_users (wallet_address VARCHAR(64) PRIMARY KEY)"))
        # Adopted databases can be stamped at head while missing the composite
        # key needed by ontology tables that were introduced later.
        connection.execute(
            text(
                "CREATE TABLE knowledge_bases ("
                "id INTEGER PRIMARY KEY, owner_wallet_address VARCHAR(64) NOT NULL)"
            )
        )
        connection.execute(
            text("CREATE TABLE kb_releases (id INTEGER PRIMARY KEY, kb_id INTEGER NOT NULL)")
        )

    with engine.begin() as connection:
        repair_adopted_schema(connection)
        repair_adopted_schema(connection)

    inspector = inspect(engine)
    for table in expected_tables:
        assert inspector.has_table(table)

    expected_columns = {
        "agent_runs": {"retry_of_run_id", "attempt", "claimed_by", "heartbeat_at", "warehouse_kb_id", "warehouse_authorization_id"},
        "knowledge_items": {"kdg_domain", "kdg_layer"},
        "knowledge_item_revisions": {"language", "generated_by_json"},
        "passport_login_sessions": {"state", "audience", "nonce", "scopes", "identity_did"},
        "memories_long_term": {
            "content_hash", "memory_type", "applicability_json", "status", "updated_at", "last_recalled_at"
        },
    }
    for table, expected in expected_columns.items():
        present = {column["name"] for column in inspector.get_columns(table)}
        assert expected <= present

    assert any(
        index["name"] == "ix_agent_runs_type_status_heartbeat"
        for index in inspector.get_indexes("agent_runs")
    )
    assert any(
        index["unique"] and index["column_names"] == ["state"]
        for index in inspector.get_indexes("passport_login_sessions")
    )
    assert any(
        not index["unique"] and index["column_names"] == ["identity_did"]
        for index in inspector.get_indexes("passport_login_sessions")
    )
    assert any(
        index["unique"] and index["column_names"] == ["identity_did"]
        for index in inspector.get_indexes("wallet_users")
    )
    assert any(
        index["unique"] and index["column_names"] == ["id", "owner_wallet_address"]
        for index in inspector.get_indexes("knowledge_bases")
    )
    assert any(
        index["unique"] and index["column_names"] == ["id", "kb_id"]
        for index in inspector.get_indexes("kb_releases")
    )

    attempt_column = next(
        column for column in inspector.get_columns("agent_runs") if column["name"] == "attempt"
    )
    assert attempt_column["default"] == "'1'"

    engine.dispose()


def test_postgresql_repair_restores_keys_before_creating_ontology_tables() -> None:
    from knowledge.db.session import engine

    schema = "repair_regression_" + uuid4().hex
    required_keys = {
        "knowledge_bases": ("uq_knowledge_bases_id_owner_wallet", ["id", "owner_wallet_address"]),
        "kb_releases": ("uq_kb_releases_id_kb", ["id", "kb_id"]),
    }
    legacy_metadata = MetaData()
    for name in ("wallet_users", "knowledge_bases", "kb_releases"):
        table = Base.metadata.tables[name].to_metadata(legacy_metadata)
        if name in required_keys:
            key_name, _ = required_keys[name]
            for constraint in list(table.constraints):
                if isinstance(constraint, UniqueConstraint) and constraint.name == key_name:
                    table.constraints.remove(constraint)

    # PostgreSQL enforces referenced unique keys when CREATE TABLE runs.
    # Keep this reproduction isolated from the application's test tables.
    with engine.connect() as connection, connection.begin() as transaction:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        legacy_metadata.create_all(connection)
        inspector = inspect(connection)
        for table_name, (key_name, _) in required_keys.items():
            assert all(
                key["name"] != key_name for key in inspector.get_unique_constraints(table_name)
            )

        repair_adopted_schema(connection)
        repair_adopted_schema(connection)

        inspector = inspect(connection)
        for table_name, (key_name, columns) in required_keys.items():
            assert any(
                key["name"] == key_name and key["column_names"] == columns
                for key in inspector.get_unique_constraints(table_name)
            )
        for table_name, referenced_table, columns in (
            ("ontology_evidence_references", "knowledge_bases", ["kb_id", "owner_wallet_address"]),
            ("ontology_release_records", "kb_releases", ["release_id", "kb_id"]),
        ):
            assert any(
                fk["referred_table"] == referenced_table and fk["constrained_columns"] == columns
                for fk in inspector.get_foreign_keys(table_name)
            )
        assert set(Base.metadata.tables) <= set(inspector.get_table_names())
        transaction.rollback()
