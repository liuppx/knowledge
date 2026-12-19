"""Ensure Wallet Identity DID storage exists on previously adopted databases.

Revision ID: 20261219_wallet_identity_fix
Revises: 20261217_coding_memory
Create Date: 2026-12-19 12:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261219_wallet_identity_fix"
down_revision: Union[str, None] = "20261217_coding_memory"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("wallet_users")}

    if "identity_did" not in columns:
        op.add_column("wallet_users", sa.Column("identity_did", sa.String(length=255), nullable=True))

    inspector = sa.inspect(bind)
    has_unique_identity_index = any(
        index.get("unique")
        and set(index.get("column_names") or ()) == {"identity_did"}
        for index in inspector.get_indexes("wallet_users")
    )
    has_unique_identity_constraint = any(
        set(constraint.get("column_names") or ()) == {"identity_did"}
        for constraint in inspector.get_unique_constraints("wallet_users")
    )
    if not has_unique_identity_index and not has_unique_identity_constraint:
        op.create_index("ix_wallet_users_identity_did", "wallet_users", ["identity_did"], unique=True)


def downgrade() -> None:
    # Keep the identity mapping when rolling back application code. The column
    # contains persistent authentication data and was already owned by the
    # original Wallet Identity migration.
    pass
