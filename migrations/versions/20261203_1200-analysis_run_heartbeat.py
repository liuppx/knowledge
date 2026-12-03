"""Track spreadsheet analysis worker claims and heartbeats.

Revision ID: 20261203_analysis_heartbeat
Revises: 20261129_ontology_assertions
Create Date: 2026-12-03 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20261203_analysis_heartbeat"
down_revision = "20261129_ontology_assertions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("claimed_by", sa.String(length=128), nullable=True))
    op.add_column("agent_runs", sa.Column("heartbeat_at", sa.DateTime(), nullable=True))
    op.create_index(
        "ix_agent_runs_type_status_heartbeat", "agent_runs", ["run_type", "status", "heartbeat_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_agent_runs_type_status_heartbeat", table_name="agent_runs")
    op.drop_column("agent_runs", "heartbeat_at")
    op.drop_column("agent_runs", "claimed_by")
