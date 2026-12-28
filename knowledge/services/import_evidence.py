"""Build searchable, citable evidence from an import without a second Warehouse read."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.models import (
    EmbeddingRecord, EvidenceUnit, ImportedChunk, ImportedDocument,
    Source, SourceAsset, SourceBinding,
)
from knowledge.services.evidence_pipeline import EvidencePipelineService, retire_evidence
from knowledge.services.filetypes import infer_file_type
from knowledge.services.unit_retrieval import UnitEmbeddingIndexer
from knowledge.services.warehouse_scope import authorized_path_root
from knowledge.utils.time import utc_now


def binding_source(db: Session, binding: SourceBinding) -> Source:
    source = db.scalar(select(Source).where(
        Source.kb_id == binding.kb_id, Source.source_path == binding.source_path,
    ).with_for_update())
    if source is None:
        source = Source(kb_id=binding.kb_id, source_type="warehouse", source_path=binding.source_path)
        db.add(source)
    elif source.source_type != "warehouse" or (
        source.binding_id != binding.id and source.warehouse_authorization_id not in (None, binding.warehouse_authorization_id)
    ):
        raise ValueError("该路径已有其他来源或授权，请先核对资料来源")
    source.binding_id = binding.id
    source.warehouse_authorization_id = binding.warehouse_authorization_id
    source.scope_type = binding.scope_type
    source.enabled = binding.enabled
    source.sync_status = "synced"
    source.last_seen_at = source.last_synced_at = utc_now()
    db.flush()
    return source


def sync_document(
    db: Session, source: Source, document: ImportedDocument, indexer: UnitEmbeddingIndexer | None,
    *, model: str, offline: bool = False,
) -> int:
    """Called with a validated binding and its matching document, inside the task transaction."""
    kb_id = document.kb_id
    if source.kb_id != kb_id or not source.enabled or not authorized_path_root(document.source_path, [source.source_path]):
        raise ValueError("Document is outside the bound source")
    if source.scope_type != "directory" and document.source_path != source.source_path:
        raise ValueError("Document does not match the bound file")
    rows = db.execute(
        select(ImportedChunk, EmbeddingRecord)
        # Keyword-only imports have no vectors. If hybrid retrieval is later
        # enabled the unit indexer can embed these same chunks on demand.
        .outerjoin(EmbeddingRecord, EmbeddingRecord.chunk_id == ImportedChunk.id)
        .where(
            ImportedChunk.document_id == document.id, ImportedChunk.kb_id == kb_id,
            ImportedChunk.owner_wallet_address == document.owner_wallet_address,
            EmbeddingRecord.id.is_(None) | (
                (EmbeddingRecord.kb_id == kb_id)
                & (EmbeddingRecord.owner_wallet_address == document.owner_wallet_address)
                & (EmbeddingRecord.index_status == "indexed")
            ),
        ).order_by(ImportedChunk.chunk_index)
    ).all()
    if not rows or len(rows) != document.chunk_count:
        raise ValueError("文档分块或索引不完整，请重建索引")

    asset = db.scalar(select(SourceAsset).where(
        SourceAsset.kb_id == kb_id, SourceAsset.source_id == source.id,
        SourceAsset.asset_path == document.source_path,
    ))
    if asset is None:
        asset = SourceAsset(kb_id=kb_id, source_id=source.id, asset_path=document.source_path)
        db.add(asset)
    asset.asset_name = document.source_file_name
    asset.asset_type = infer_file_type(asset.asset_name)
    asset.source_version = document.source_etag_or_mtime
    asset.last_ingested_at = document.last_indexed_at
    asset.availability_status = "available"
    db.flush()

    previous = list(db.scalars(select(EvidenceUnit).where(
        EvidenceUnit.kb_id == kb_id, EvidenceUnit.asset_id == asset.id,
        EvidenceUnit.vector_status != "superseded",
    )))
    # Keep stable IDs (including candidate and release references) on retries.
    by_chunk = {
        (unit.source_locator.get("chunk_index"), unit.text): unit for unit in previous
        if unit.source_locator.get("source_version") == asset.source_version
    }
    units = []
    for chunk, _ in rows:
        locator = EvidencePipelineService._build_source_locator(
            asset=asset, file_type=asset.asset_type, chunk_index=chunk.chunk_index, metadata=chunk.metadata_json,
        )
        locator["imported_document_id"] = document.id
        unit = by_chunk.pop((chunk.chunk_index, chunk.text), None)
        if unit is None:
            unit = EvidenceUnit(kb_id=kb_id, asset_id=asset.id, text=chunk.text)
            db.add(unit)
        unit.evidence_type = EvidencePipelineService._map_evidence_type(asset.asset_type)
        unit.source_locator = locator
        unit.metadata_json = dict(chunk.metadata_json)
        unit.vector_status = "indexed"
        units.append(unit)
    retained = set(units)
    retire_evidence(db, kb_id, [unit for unit in previous if unit not in retained])
    db.flush()
    if indexer is None:
        return len(units)
    indexer.index_evidence(
        db, kb_id, document.owner_wallet_address, [(unit.id, unit.text) for unit in units], model,
        vectors_by_id={
            unit.id: vector.vector_json for unit, (_, vector) in zip(units, rows, strict=True)
            if vector is not None and vector.embedding_model == model and vector.vector_json
        },
        offline=offline,
    )
    return len(units)


def retire_imported_documents(db: Session, kb_id: int, paths: set[str]) -> None:
    if not paths:
        return
    assets = list(db.scalars(
        select(SourceAsset).join(Source, Source.id == SourceAsset.source_id)
        .where(SourceAsset.kb_id == kb_id, Source.kb_id == kb_id, Source.source_type == "warehouse",
               SourceAsset.asset_path.in_(paths))
    ))
    for asset in assets:
        units = list(db.scalars(select(EvidenceUnit).where(
            EvidenceUnit.kb_id == kb_id, EvidenceUnit.asset_id == asset.id,
            EvidenceUnit.vector_status != "superseded",
        )))
        retire_evidence(db, kb_id, units)
        asset.availability_status = "discovered"
        asset.last_ingested_at = None


def remove_document_evidence(db: Session, document: ImportedDocument) -> None:
    retire_imported_documents(db, document.kb_id, {document.source_path})
