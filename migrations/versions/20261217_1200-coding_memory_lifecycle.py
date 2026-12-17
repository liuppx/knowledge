"""Add lifecycle and retrieval metadata for Knowledge-owned project memory."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20261217_coding_memory"
down_revision = "20261203_analysis_heartbeat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("memories_long_term", sa.Column("content_hash", sa.String(length=64), nullable=False, server_default=""))
    op.add_column("memories_long_term", sa.Column("memory_type", sa.String(length=32), nullable=False, server_default="unclassified"))
    op.add_column("memories_long_term", sa.Column("applicability_json", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("memories_long_term", sa.Column("status", sa.String(length=24), nullable=False, server_default="active"))
    op.add_column("memories_long_term", sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.add_column("memories_long_term", sa.Column("last_recalled_at", sa.DateTime(), nullable=True))
    op.create_index("ix_memories_long_term_content_hash", "memories_long_term", ["content_hash"])
    op.create_index("ix_memories_long_term_status", "memories_long_term", ["status"])


def downgrade() -> None:
    op.drop_index("ix_memories_long_term_status", table_name="memories_long_term")
    op.drop_index("ix_memories_long_term_content_hash", table_name="memories_long_term")
    op.drop_column("memories_long_term", "last_recalled_at")
    op.drop_column("memories_long_term", "updated_at")
    op.drop_column("memories_long_term", "status")
    op.drop_column("memories_long_term", "applicability_json")
    op.drop_column("memories_long_term", "memory_type")
    op.drop_column("memories_long_term", "content_hash")
