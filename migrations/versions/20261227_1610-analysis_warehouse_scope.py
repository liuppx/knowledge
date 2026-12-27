"""Pin owner analyses to the selected knowledge base and Warehouse grant."""

import sqlalchemy as sa
from alembic import op


revision = "20261227_analysis_scope"
down_revision = "20261223_wh_authorizations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Initial installations may have already created the table from current models.
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("agent_runs")}
    if "warehouse_kb_id" not in columns:
        op.add_column("agent_runs", sa.Column("warehouse_kb_id", sa.Integer(), nullable=True))
    if "warehouse_authorization_id" not in columns:
        op.add_column("agent_runs", sa.Column("warehouse_authorization_id", sa.String(64), nullable=True))


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT 1 FROM agent_runs WHERE warehouse_authorization_id IS NOT NULL OR warehouse_kb_id IS NOT NULL LIMIT 1"
    )):
        raise RuntimeError("Cannot discard Warehouse permissions from existing analysis runs")
    op.drop_column("agent_runs", "warehouse_authorization_id")
    op.drop_column("agent_runs", "warehouse_kb_id")
