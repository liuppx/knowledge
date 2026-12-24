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


def upgrade() -> None:
    op.create_table(
        "warehouse_authorizations",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("owner_wallet_address", sa.String(length=64), sa.ForeignKey("wallet_users.wallet_address", ondelete="CASCADE"), nullable=False),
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
        sa.UniqueConstraint("owner_wallet_address", "kb_id", "create_idempotency_hash", name="uq_warehouse_authorization_owner_kb_idempotency"),
        sa.UniqueConstraint("warehouse_authorization_id", name="uq_warehouse_authorization_remote_id"),
        sa.UniqueConstraint("warehouse_request_id", name="uq_warehouse_authorization_request_id"),
    )
    op.create_index("ix_warehouse_authorizations_owner_wallet_address", "warehouse_authorizations", ["owner_wallet_address"])
    op.create_index("ix_warehouse_authorizations_kb_id", "warehouse_authorizations", ["kb_id"])
    op.create_index("ix_warehouse_authorizations_owner_kb_status", "warehouse_authorizations", ["owner_wallet_address", "kb_id", "status"])
    op.create_index("ix_warehouse_authorizations_state_hash", "warehouse_authorizations", ["state_hash"], unique=True)
    op.add_column("sources", sa.Column("warehouse_authorization_id", sa.String(length=64), nullable=True))
    op.create_index("ix_sources_warehouse_authorization_id", "sources", ["warehouse_authorization_id"])
    op.create_foreign_key("fk_sources_warehouse_authorization_id", "sources", "warehouse_authorizations", ["warehouse_authorization_id"], ["id"], ondelete="SET NULL")
    op.add_column("source_bindings", sa.Column("warehouse_authorization_id", sa.String(length=64), nullable=True))
    op.create_index("ix_source_bindings_warehouse_authorization_id", "source_bindings", ["warehouse_authorization_id"])
    op.create_foreign_key("fk_source_bindings_warehouse_authorization_id", "source_bindings", "warehouse_authorizations", ["warehouse_authorization_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_source_bindings_warehouse_authorization_id", "source_bindings", type_="foreignkey")
    op.drop_index("ix_source_bindings_warehouse_authorization_id", table_name="source_bindings")
    op.drop_column("source_bindings", "warehouse_authorization_id")
    op.drop_constraint("fk_sources_warehouse_authorization_id", "sources", type_="foreignkey")
    op.drop_index("ix_sources_warehouse_authorization_id", table_name="sources")
    op.drop_column("sources", "warehouse_authorization_id")
    op.drop_index("ix_warehouse_authorizations_state_hash", table_name="warehouse_authorizations")
    op.drop_index("ix_warehouse_authorizations_owner_kb_status", table_name="warehouse_authorizations")
    op.drop_index("ix_warehouse_authorizations_kb_id", table_name="warehouse_authorizations")
    op.drop_index("ix_warehouse_authorizations_owner_wallet_address", table_name="warehouse_authorizations")
    op.drop_table("warehouse_authorizations")
