"""Persist scoped Warehouse authorizations for each Knowledge base.

Revision ID: 20261223_wh_authorizations
Revises: 20261219_schema_repair
Create Date: 2026-12-23 12:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "20261223_wh_authorizations"
down_revision: Union[str, None] = "20261219_schema_repair"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_index(inspector: sa.Inspector, table_name: str, index_name: str) -> bool:
    return any(index.get("name") == index_name for index in inspector.get_indexes(table_name))


def _has_foreign_key(
    inspector: sa.Inspector,
    table_name: str,
    constrained_column: str,
    referred_table: str,
    referred_column: str,
) -> bool:
    return any(
        foreign_key.get("constrained_columns") == [constrained_column]
        and foreign_key.get("referred_table") == referred_table
        and foreign_key.get("referred_columns") == [referred_column]
        for foreign_key in inspector.get_foreign_keys(table_name)
    )


def _has_unique_constraint(
    inspector: sa.Inspector,
    table_name: str,
    constraint_name: str,
    columns: tuple[str, ...],
) -> bool:
    constraints = inspector.get_unique_constraints(table_name)
    if any(constraint.get("name") == constraint_name for constraint in constraints):
        return True
    # Preserve any existing uniqueness guarantee rather than trying to create
    # a second object over the same columns.
    if any(tuple(constraint.get("column_names") or ()) == columns for constraint in constraints):
        return True
    return any(
        index.get("unique") and tuple(index.get("column_names") or ()) == columns
        for index in inspector.get_indexes(table_name)
    )


def _create_unique_constraint_if_missing(
    inspector: sa.Inspector,
    table_name: str,
    constraint_name: str,
    columns: tuple[str, ...],
) -> None:
    if _has_unique_constraint(inspector, table_name, constraint_name, columns):
        return
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite cannot add a table constraint with ALTER TABLE. A unique
        # index provides the same constraint for the test and development
        # dialects while PostgreSQL keeps the named constraint.
        op.create_index(constraint_name, table_name, list(columns), unique=True)
    else:
        op.create_unique_constraint(constraint_name, table_name, list(columns))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("warehouse_authorizations"):
        op.create_table(
            "warehouse_authorizations",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column(
                "owner_wallet_address",
                sa.String(length=64),
                sa.ForeignKey("wallet_users.wallet_address", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("kb_id", sa.Integer(), sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False),
            sa.Column("warehouse_authorization_id", sa.String(length=64), nullable=True),
            sa.Column("warehouse_request_id", sa.String(length=128), nullable=False),
            sa.Column("warehouse_credential_id", sa.String(length=64), nullable=True),
            sa.Column("authorization_url", sa.Text(), nullable=False, server_default=""),
            sa.Column("encrypted_secret", sa.Text(), nullable=False, server_default=""),
            sa.Column("requested_scopes", sa.JSON(), nullable=False),
            sa.Column("scopes", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("path_prefixes", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("requested_expires_in", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("state_hash", sa.String(length=64), nullable=False),
            sa.Column("encrypted_state", sa.Text(), nullable=False),
            sa.Column("encrypted_code_verifier", sa.Text(), nullable=False),
            sa.Column("complete_idempotency_key", sa.String(length=128), nullable=False),
            sa.Column("complete_idempotency_hash", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("create_idempotency_hash", sa.String(length=64), nullable=False),
            sa.Column("request_expires_at", sa.DateTime(), nullable=False),
            sa.Column("max_expires_at", sa.DateTime(), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            sa.Column("last_verified_at", sa.DateTime(), nullable=True),
            sa.Column("last_used_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint(
                "owner_wallet_address",
                "kb_id",
                "create_idempotency_hash",
                name="uq_warehouse_authorization_owner_kb_idempotency",
            ),
            sa.UniqueConstraint("warehouse_authorization_id", name="uq_warehouse_authorization_remote_id"),
            sa.UniqueConstraint("warehouse_request_id", name="uq_warehouse_authorization_request_id"),
        )

    inspector = sa.inspect(bind)
    for index_name, columns, unique in (
        ("ix_warehouse_authorizations_owner_wallet_address", ("owner_wallet_address",), False),
        ("ix_warehouse_authorizations_kb_id", ("kb_id",), False),
        ("ix_warehouse_authorizations_owner_kb_status", ("owner_wallet_address", "kb_id", "status"), False),
        ("ix_warehouse_authorizations_state_hash", ("state_hash",), True),
    ):
        if not _has_index(inspector, "warehouse_authorizations", index_name):
            if unique and _has_unique_constraint(inspector, "warehouse_authorizations", index_name, columns):
                continue
            op.create_index(index_name, "warehouse_authorizations", list(columns), unique=unique)
            inspector = sa.inspect(bind)

    _create_unique_constraint_if_missing(
        inspector,
        "warehouse_authorizations",
        "uq_warehouse_authorization_owner_kb_idempotency",
        ("owner_wallet_address", "kb_id", "create_idempotency_hash"),
    )
    inspector = sa.inspect(bind)
    _create_unique_constraint_if_missing(
        inspector,
        "warehouse_authorizations",
        "uq_warehouse_authorization_remote_id",
        ("warehouse_authorization_id",),
    )
    inspector = sa.inspect(bind)
    _create_unique_constraint_if_missing(
        inspector,
        "warehouse_authorizations",
        "uq_warehouse_authorization_request_id",
        ("warehouse_request_id",),
    )
    for table_name, index_name, foreign_key_name in (
        ("sources", "ix_sources_warehouse_authorization_id", "fk_sources_warehouse_authorization_id"),
        (
            "source_bindings",
            "ix_source_bindings_warehouse_authorization_id",
            "fk_source_bindings_warehouse_authorization_id",
        ),
    ):
        inspector = sa.inspect(bind)
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        if "warehouse_authorization_id" not in columns:
            op.add_column(table_name, sa.Column("warehouse_authorization_id", sa.String(length=64), nullable=True))
        inspector = sa.inspect(bind)
        if not _has_index(inspector, table_name, index_name):
            op.create_index(index_name, table_name, ["warehouse_authorization_id"])
        inspector = sa.inspect(bind)
        if not _has_foreign_key(inspector, table_name, "warehouse_authorization_id", "warehouse_authorizations", "id"):
            op.create_foreign_key(
                foreign_key_name,
                table_name,
                "warehouse_authorizations",
                ["warehouse_authorization_id"],
                ["id"],
                ondelete="SET NULL",
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table_name, foreign_key_name, index_name in (
        (
            "source_bindings",
            "fk_source_bindings_warehouse_authorization_id",
            "ix_source_bindings_warehouse_authorization_id",
        ),
        ("sources", "fk_sources_warehouse_authorization_id", "ix_sources_warehouse_authorization_id"),
    ):
        if not inspector.has_table(table_name):
            continue
        if any(item.get("name") == foreign_key_name for item in inspector.get_foreign_keys(table_name)):
            op.drop_constraint(foreign_key_name, table_name, type_="foreignkey")
        inspector = sa.inspect(bind)
        if _has_index(inspector, table_name, index_name):
            op.drop_index(index_name, table_name=table_name)
        inspector = sa.inspect(bind)
        if "warehouse_authorization_id" in {column["name"] for column in inspector.get_columns(table_name)}:
            op.drop_column(table_name, "warehouse_authorization_id")
        inspector = sa.inspect(bind)
    if inspector.has_table("warehouse_authorizations"):
        for index_name in (
            "ix_warehouse_authorizations_state_hash",
            "ix_warehouse_authorizations_owner_kb_status",
            "ix_warehouse_authorizations_kb_id",
            "ix_warehouse_authorizations_owner_wallet_address",
        ):
            if _has_index(inspector, "warehouse_authorizations", index_name):
                op.drop_index(index_name, table_name="warehouse_authorizations")
                inspector = sa.inspect(bind)
        op.drop_table("warehouse_authorizations")
