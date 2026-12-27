"""Link imported sources to bindings and reuse existing authorized document vectors."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.orm import Session

revision = "20261227_binding_evidence"
down_revision = "20261227_retire_storage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    if "binding_id" not in {c["name"] for c in sa.inspect(conn).get_columns("sources")}:
        op.add_column("sources", sa.Column("binding_id", sa.Integer(), nullable=True))
        op.create_foreign_key("fk_sources_binding_id", "sources", "source_bindings",
                              ["binding_id"], ["id"], ondelete="SET NULL")
    with Session(bind=conn, join_transaction_mode="create_savepoint") as db, db.begin():
        _backfill(db)


def _backfill(db: Session) -> None:
    # No Warehouse, model, or vector service calls during upgrade. Only recover
    # completed binding imports pinned to the same owner, KB, path and grant.
    from knowledge.models import (
        EmbeddingRecord, ImportedChunk, ImportedDocument, ImportTask, ImportTaskItem,
        KnowledgeBase, Source, SourceAsset, SourceBinding, WarehouseAuthorization,
    )
    from knowledge.services.import_evidence import binding_source, sync_document
    from knowledge.services.unit_retrieval import UnitEmbeddingIndexer
    from knowledge.services.warehouse_scope import authorized_path_root
    from knowledge.utils.time import utc_now

    bindings = db.execute(
        sa.select(SourceBinding, WarehouseAuthorization)
        .join(KnowledgeBase, KnowledgeBase.id == SourceBinding.kb_id)
        .join(WarehouseAuthorization, WarehouseAuthorization.id == SourceBinding.warehouse_authorization_id)
        .where(
            SourceBinding.enabled.is_(True), SourceBinding.source_type == "warehouse",
            WarehouseAuthorization.kb_id == SourceBinding.kb_id,
            WarehouseAuthorization.owner_wallet_address == KnowledgeBase.owner_wallet_address,
            WarehouseAuthorization.status == "active", WarehouseAuthorization.expires_at > utc_now(),
            ~sa.exists().where(Source.kb_id == SourceBinding.kb_id, Source.source_path == SourceBinding.source_path),
        ).order_by(sa.func.length(SourceBinding.source_path).desc())
    ).all()
    for binding, grant in bindings:
        root = binding.source_path
        if "asset:read" not in grant.scopes or not authorized_path_root(root, grant.path_prefixes):
            continue
        path = ImportedDocument.source_path
        scope = path.startswith(root + "/", autoescape=True) if binding.scope_type == "directory" else path == root
        documents = db.scalars(sa.select(ImportedDocument).where(
            ImportedDocument.kb_id == binding.kb_id, ImportedDocument.owner_wallet_address == grant.owner_wallet_address,
            scope, ImportedDocument.chunk_count > 0, ImportedDocument.parse_status == "parsed",
            ~sa.exists().where(SourceAsset.kb_id == binding.kb_id, SourceAsset.asset_path == path),
        ).order_by(ImportedDocument.id))
        source = None
        for doc in documents:
            if not authorized_path_root(doc.source_path, [root]):
                continue
            stats = db.scalar(sa.select(ImportTask.stats_json)
                .join(ImportTaskItem, ImportTaskItem.task_id == ImportTask.id)
                .where(
                    ImportTask.kb_id == binding.kb_id, ImportTask.owner_wallet_address == grant.owner_wallet_address,
                    ImportTask.status.in_(("succeeded", "partial_success")), ImportTaskItem.status == "indexed",
                    ImportTaskItem.source_path == doc.source_path, ImportTask.finished_at >= doc.last_indexed_at,
                ).order_by(ImportTaskItem.id.desc()).limit(1)) or {}
            if binding.id not in stats.get("binding_ids", []) or stats.get("path_grants", {}).get(root) != grant.id:
                continue
            vectors = db.execute(sa.select(EmbeddingRecord.embedding_model, sa.func.json_array_length(EmbeddingRecord.vector_json))
                .join(ImportedChunk, ImportedChunk.id == EmbeddingRecord.chunk_id)
                .where(ImportedChunk.document_id == doc.id, ImportedChunk.kb_id == doc.kb_id,
                       ImportedChunk.owner_wallet_address == doc.owner_wallet_address, EmbeddingRecord.kb_id == doc.kb_id,
                       EmbeddingRecord.owner_wallet_address == doc.owner_wallet_address, EmbeddingRecord.index_status == "indexed")
            ).all()
            if len(vectors) != doc.chunk_count or len({row[0] for row in vectors}) != 1 or not all(row[1] for row in vectors):
                continue
            source = source or binding_source(db, binding)
            sync_document(db, source, doc, UnitEmbeddingIndexer(), model=vectors[0][0], offline=True)


def downgrade() -> None:
    # Retain evidence and review references created after the upgrade.
    op.drop_column("sources", "binding_id")
