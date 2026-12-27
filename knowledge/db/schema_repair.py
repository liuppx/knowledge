"""Repair additive schema drift in databases adopted from the legacy setup."""

from __future__ import annotations

import knowledge.models  # noqa: F401  Ensures all ORM tables are registered.
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.engine import Connection

from knowledge.db.base import Base


_MISSING_COLUMNS: tuple[tuple[str, sa.Column], ...] = (
    ("sources", sa.Column("binding_id", sa.Integer(), nullable=True)),
    ("agent_runs", sa.Column("retry_of_run_id", sa.String(length=64), nullable=True)),
    ("agent_runs", sa.Column("attempt", sa.Integer(), nullable=False, server_default="1")),
    ("agent_runs", sa.Column("claimed_by", sa.String(length=128), nullable=True)),
    ("agent_runs", sa.Column("warehouse_kb_id", sa.Integer(), nullable=True)),
    ("agent_runs", sa.Column("warehouse_authorization_id", sa.String(length=64), nullable=True)),
    ("agent_runs", sa.Column("heartbeat_at", sa.DateTime(), nullable=True)),
    ("wallet_users", sa.Column("identity_did", sa.String(length=255), nullable=True)),
    ("knowledge_items", sa.Column("kdg_domain", sa.Integer(), nullable=True)),
    ("knowledge_items", sa.Column("kdg_layer", sa.String(length=32), nullable=True)),
    (
        "knowledge_item_revisions",
        sa.Column("language", sa.String(length=16), nullable=False, server_default="zh"),
    ),
    (
        "knowledge_item_revisions",
        sa.Column("generated_by_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    ),
    ("passport_login_sessions", sa.Column("state", sa.String(length=128), nullable=True)),
    ("passport_login_sessions", sa.Column("audience", sa.String(length=1024), nullable=True)),
    ("passport_login_sessions", sa.Column("nonce", sa.String(length=255), nullable=True)),
    ("passport_login_sessions", sa.Column("identity_did", sa.String(length=255), nullable=True)),
    (
        "passport_login_sessions",
        sa.Column("scopes", sa.JSON(), nullable=False, server_default="[]"),
    ),
    (
        "memories_long_term",
        sa.Column("content_hash", sa.String(length=64), nullable=False, server_default=""),
    ),
    (
        "memories_long_term",
        sa.Column("memory_type", sa.String(length=32), nullable=False, server_default="unclassified"),
    ),
    (
        "memories_long_term",
        sa.Column("applicability_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    ),
    (
        "memories_long_term",
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
    ),
    (
        "memories_long_term",
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    ),
    ("memories_long_term", sa.Column("last_recalled_at", sa.DateTime(), nullable=True)),
)

_MISSING_INDEXES: tuple[tuple[str, str, tuple[str, ...], bool], ...] = (
    ("wallet_users", "ix_wallet_users_identity_did", ("identity_did",), True),
    ("passport_login_sessions", "ix_passport_login_sessions_state", ("state",), True),
    ("passport_login_sessions", "ix_passport_login_sessions_identity_did", ("identity_did",), False),
    (
        "agent_runs",
        "ix_agent_runs_type_status_heartbeat",
        ("run_type", "status", "heartbeat_at"),
        False,
    ),
    ("memories_long_term", "ix_memories_long_term_content_hash", ("content_hash",), False),
    ("memories_long_term", "ix_memories_long_term_status", ("status",), False),
)

_REQUIRED_UNIQUE_KEYS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "knowledge_bases",
        "uq_knowledge_bases_id_owner_wallet",
        ("id", "owner_wallet_address"),
    ),
    ("kb_releases", "uq_kb_releases_id_kb", ("id", "kb_id")),
)


def repair_adopted_schema(connection: Connection) -> None:
    """Create model tables absent from an adopted database and add known columns.

    ``create_all`` is used only as an additive table repair. Existing tables
    are never dropped or rewritten. Columns are explicitly enumerated so a
    legacy schema is not marked current while known model fields are missing.
    """
    operations = Operations(MigrationContext.configure(connection))
    inspector = sa.inspect(connection)

    # ``create_all(checkfirst=True)`` does not add constraints to existing
    # tables. Add the composite keys before creating ontology tables whose
    # foreign keys reference them.
    for table_name, key_name, columns in _REQUIRED_UNIQUE_KEYS:
        if not inspector.has_table(table_name):
            continue
        table_columns = {item["name"] for item in inspector.get_columns(table_name)}
        if not set(columns) <= table_columns:
            continue
        has_unique_key = any(
            tuple(item.get("column_names") or ()) == columns
            for item in inspector.get_unique_constraints(table_name)
        ) or any(
            tuple(item.get("column_names") or ()) == columns and item.get("unique")
            for item in inspector.get_indexes(table_name)
        )
        if not has_unique_key:
            if connection.dialect.name == "postgresql":
                operations.create_unique_constraint(key_name, table_name, list(columns))
            else:
                # SQLite cannot ALTER TABLE to add a constraint. A unique
                # index provides the same referenced-key guarantee for tests.
                operations.create_index(key_name, table_name, list(columns), unique=True)
            inspector = sa.inspect(connection)

    Base.metadata.create_all(bind=connection, checkfirst=True)
    inspector = sa.inspect(connection)

    for table_name, column in _MISSING_COLUMNS:
        if not inspector.has_table(table_name):
            continue
        existing = {item["name"] for item in inspector.get_columns(table_name)}
        if column.name not in existing:
            operations.add_column(
                table_name,
                sa.Column(
                    column.name,
                    column.type,
                    nullable=column.nullable,
                    server_default=column.server_default,
                ),
            )
            inspector = sa.inspect(connection)

    if connection.dialect.name == "postgresql" and not any(
        fk["constrained_columns"] == ["binding_id"] for fk in inspector.get_foreign_keys("sources")
    ):
        operations.create_foreign_key("fk_sources_binding_id", "sources", "source_bindings",
                                      ["binding_id"], ["id"], ondelete="SET NULL")

    for table_name, index_name, columns, unique in _MISSING_INDEXES:
        if not inspector.has_table(table_name):
            continue
        table_columns = {item["name"] for item in inspector.get_columns(table_name)}
        if not set(columns) <= table_columns:
            continue
        existing_indexes = inspector.get_indexes(table_name)
        existing_constraints = inspector.get_unique_constraints(table_name)
        index_exists = any(
            tuple(item.get("column_names") or ()) == columns and bool(item.get("unique")) == unique
            for item in existing_indexes
        )
        constraint_exists = unique and any(
            tuple(item.get("column_names") or ()) == columns for item in existing_constraints
        )
        if not index_exists and not constraint_exists:
            operations.create_index(index_name, table_name, list(columns), unique=unique)
            inspector = sa.inspect(connection)

    if connection.dialect.name == "postgresql" and inspector.has_table("agent_runs"):
        foreign_keys = inspector.get_foreign_keys("agent_runs")
        if not any(
            item.get("constrained_columns") == ["retry_of_run_id"]
            and item.get("referred_table") == "agent_runs"
            for item in foreign_keys
        ):
            operations.create_foreign_key(
                "fk_agent_runs_retry_of_run_id",
                "agent_runs",
                "agent_runs",
                ["retry_of_run_id"],
                ["id"],
            )

        unique_constraints = inspector.get_unique_constraints("agent_runs")
        if not any(item.get("column_names") == ["retry_of_run_id"] for item in unique_constraints):
            operations.create_unique_constraint(
                "uq_agent_runs_retry_of_run_id",
                "agent_runs",
                ["retry_of_run_id"],
            )
