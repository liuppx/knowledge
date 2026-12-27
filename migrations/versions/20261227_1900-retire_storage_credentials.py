"""Retire account-wide storage credentials without discarding existing user data."""

import sqlalchemy as sa
from alembic import op

revision = "20261227_retire_storage"
down_revision = "20261227_analysis_scope"
branch_labels = None
depends_on = None

ARCHIVE = "knowledge_retired_20261227"
TABLES = ("warehouse_access_credentials", "warehouse_tool_credentials")


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    tables = [name for name in TABLES if inspector.has_table(name)]
    has_column = any(col["name"] == "credential_id" for col in inspector.get_columns("source_bindings"))
    populated = any(connection.scalar(sa.text(f"SELECT 1 FROM {name} LIMIT 1")) for name in tables)
    if has_column and connection.scalar(sa.text("SELECT 1 FROM source_bindings WHERE credential_id IS NOT NULL LIMIT 1")):
        populated = True

    # Never make a legacy key into a directory grant. Keep nonempty installations
    # recoverable by the DBA, outside the application's search path and metadata.
    if populated:
        op.execute(f"CREATE SCHEMA {ARCHIVE}")
        op.execute(f"REVOKE ALL ON SCHEMA {ARCHIVE} FROM PUBLIC")
        if has_column:
            op.execute(f"CREATE TABLE {ARCHIVE}.binding_keys AS "
                       "SELECT id, kb_id, source_path, credential_id FROM source_bindings WHERE credential_id IS NOT NULL")
    if has_column:
        op.drop_column("source_bindings", "credential_id")
    for table in tables:
        if populated:
            op.execute(f"ALTER TABLE {table} SET SCHEMA {ARCHIVE}")
        else:
            op.drop_table(table)


def downgrade() -> None:
    # Automatically restoring credentials would reactivate access revoked by
    # the cutover and could associate an old key with a newly rebound path.
    raise RuntimeError("Restore a pre-upgrade database backup to roll back the storage cutover")
