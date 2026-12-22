from __future__ import annotations
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Path
from sqlalchemy.orm import Session

from knowledge.api.deps import get_current_wallet
from knowledge.db.session import get_db
from knowledge.schemas.evidence import EvidenceBuildResponse, UnitReindexResponse
from knowledge.schemas.future_domain import EvidenceUnitRead
from knowledge.services.evidence_pipeline import EvidencePipelineService
from knowledge.services.unit_retrieval import UnitEmbeddingIndexer


router = APIRouter(prefix="/api/v2/public/knowledge", tags=["evidence"])
evidence_pipeline_service = EvidencePipelineService()
unit_embedding_indexer = UnitEmbeddingIndexer()


@router.post('/{kbid}/assets/{assetid}:buildevidence', response_model=EvidenceBuildResponse)
def build_evidence_for_asset(
    kb_id: Annotated[int, Path(alias='kbid')],
    asset_id: Annotated[int, Path(alias='assetid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> EvidenceBuildResponse:
    try:
        stats = evidence_pipeline_service.build_for_asset(db, wallet_address, kb_id, asset_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EvidenceBuildResponse(
        kb_id=kb_id,
        asset_id=asset_id,
        processed_asset_count=stats.processed_asset_count,
        built_evidence_count=stats.built_evidence_count,
        skipped_asset_count=stats.skipped_asset_count,
        failed_asset_ids=stats.failed_asset_ids,
    )


@router.post('/{kbid}/sources/{sourceid}:buildevidence', response_model=EvidenceBuildResponse)
def build_evidence_for_source(
    kb_id: Annotated[int, Path(alias='kbid')],
    source_id: Annotated[int, Path(alias='sourceid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> EvidenceBuildResponse:
    try:
        stats = evidence_pipeline_service.build_for_source(db, wallet_address, kb_id, source_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EvidenceBuildResponse(
        kb_id=kb_id,
        source_id=source_id,
        processed_asset_count=stats.processed_asset_count,
        built_evidence_count=stats.built_evidence_count,
        skipped_asset_count=stats.skipped_asset_count,
        failed_asset_ids=stats.failed_asset_ids,
    )


@router.post('/{kbid}/units:reindex', response_model=UnitReindexResponse)
def reindex_units(
    kb_id: Annotated[int, Path(alias='kbid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> UnitReindexResponse:
    """(Re)embed the KB's evidence units so hybrid retrieval can widen recall.

    Idempotent: only units whose text changed since the last run are re-embedded.
    A no-op under the mock provider, where hybrid retrieval stays lexical-only.
    """
    try:
        stats = unit_embedding_indexer.reindex_kb(db, wallet_address=wallet_address, kb_id=kb_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return UnitReindexResponse(**stats)


@router.get('/{kbid}/evidence', response_model=list[EvidenceUnitRead])
def list_evidence(
    kb_id: Annotated[int, Path(alias='kbid')],
    source_id: int | None = Query(default=None),
    asset_id: int | None = Query(default=None),
    evidence_type: str | None = Query(default=None),
    vector_status: str | None = Query(default=None),
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> list[EvidenceUnitRead]:
    try:
        return evidence_pipeline_service.list_evidence(
            db,
            wallet_address,
            kb_id,
            source_id=source_id,
            asset_id=asset_id,
            evidence_type=evidence_type,
            vector_status=vector_status,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get('/{kbid}/evidence/{evidenceid}', response_model=EvidenceUnitRead)
def get_evidence(
    kb_id: Annotated[int, Path(alias='kbid')],
    evidence_id: Annotated[int, Path(alias='evidenceid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> EvidenceUnitRead:
    try:
        return evidence_pipeline_service.get_evidence_or_404(db, wallet_address, kb_id, evidence_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
