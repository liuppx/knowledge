"""Repair tables and columns omitted when legacy schemas were stamped current.

Revision ID: 20261219_schema_repair
Revises: 20261219_wallet_identity_fix
Create Date: 2026-12-19 19:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

from knowledge.db.schema_repair import repair_adopted_schema


revision: str = "20261219_schema_repair"
down_revision: Union[str, None] = "20261219_wallet_identity_fix"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    repair_adopted_schema(op.get_bind())


def downgrade() -> None:
    # This forward-only repair restores application-owned tables and fields.
    # Removing them during rollback could destroy data written after upgrade.
    pass
