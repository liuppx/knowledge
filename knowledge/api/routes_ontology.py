from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status, Path
from sqlalchemy.orm import Session

from knowledge.api.deps import get_current_wallet
from knowledge.core.settings import get_settings
from knowledge.db.session import get_db
from knowledge.schemas.ontology import (
    AssertionStatusValue,
    OntologyAssertionCreate,
    OntologyAssertionRead,
    OntologyAssertionReviewCreate,
    OntologyRelationTypeCreate,
    OntologyRelationTypeRead,
    OntologyReleaseSnapshotRead,
    OntologyConflictAdjudicate,
    OntologyConflictRead,
    OntologyConflictReportCreate,
    OntologyCrosswalkCreate,
    OntologyCrosswalkRead,
    OntologyEvidenceCreate,
    OntologyEvidenceRead,
    OntologyIdentifierCreate,
    OntologyIdentifierRead,
    OntologyObjectCreate,
    OntologyObjectRead,
    OntologyReviewCreate,
    OntologyReviewRead,
)
from knowledge.services.ontology import OntologyError, OntologyService
from knowledge.services.ontology_assertions import OntologyAssertionService
from knowledge.services.ontology_releases import OntologyReleaseService


settings = get_settings()


def require_ontology_enabled() -> None:
    if not settings.ontology_identity_enabled:
        raise HTTPException(status_code=404, detail="ontology identity endpoints are disabled")


router = APIRouter(
    prefix="/api/v2/public/knowledge/{kbid}/ontology",
    tags=["ontology"],
    dependencies=[Depends(require_ontology_enabled)],
)
ontology_service = OntologyService()
ontology_assertion_service = OntologyAssertionService()
ontology_release_service = OntologyReleaseService()


def _raise_http_error(exc: OntologyError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/evidence", response_model=OntologyEvidenceRead, status_code=status.HTTP_201_CREATED)
def create_evidence(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: OntologyEvidenceCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyEvidenceRead:
    try:
        return ontology_service.create_evidence(db, wallet_address, kb_id, **payload.model_dump())
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get("/evidence", response_model=list[OntologyEvidenceRead])
def list_evidence(
    kb_id: Annotated[int, Path(alias='kbid')],
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> list[OntologyEvidenceRead]:
    try:
        return ontology_service.list_evidence(db, wallet_address, kb_id, limit=limit, offset=offset)
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get('/evidence/{evidenceid}', response_model=OntologyEvidenceRead)
def get_evidence(
    kb_id: Annotated[int, Path(alias='kbid')],
    evidence_id: Annotated[int, Path(alias='evidenceid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyEvidenceRead:
    try:
        ontology_service._require_kb(db, kb_id, wallet_address)
        return ontology_service._get_evidence(db, kb_id, wallet_address, evidence_id)
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post("/objects", response_model=OntologyObjectRead, status_code=status.HTTP_201_CREATED)
def create_object(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: OntologyObjectCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyObjectRead:
    try:
        return ontology_service.create_object(db, wallet_address, kb_id, **payload.model_dump())
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get("/objects", response_model=list[OntologyObjectRead])
def list_objects(
    kb_id: Annotated[int, Path(alias='kbid')],
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> list[OntologyObjectRead]:
    try:
        return ontology_service.list_objects(db, wallet_address, kb_id, limit=limit, offset=offset)
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get('/objects/{objectid}', response_model=OntologyObjectRead)
def get_object(
    kb_id: Annotated[int, Path(alias='kbid')],
    object_id: Annotated[str, Path(alias='objectid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyObjectRead:
    try:
        return ontology_service.get_object(db, wallet_address, kb_id, object_id)
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post(
    '/objects/{objectid}/identifiers',
    response_model=OntologyIdentifierRead,
    status_code=status.HTTP_201_CREATED,
)
def register_identifier(
    kb_id: Annotated[int, Path(alias='kbid')],
    object_id: Annotated[str, Path(alias='objectid')],
    payload: OntologyIdentifierCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyIdentifierRead:
    try:
        return ontology_service.register_identifier(db, wallet_address, kb_id, object_id, **payload.model_dump())
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post('/objects/{objectid}/reviews', response_model=OntologyReviewRead, status_code=status.HTTP_201_CREATED)
def review_identity(
    kb_id: Annotated[int, Path(alias='kbid')],
    object_id: Annotated[str, Path(alias='objectid')],
    payload: OntologyReviewCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyReviewRead:
    try:
        return ontology_service.review_identity(db, wallet_address, kb_id, object_id, **payload.model_dump())
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post(
    '/objects/{objectid}/crosswalks',
    response_model=OntologyCrosswalkRead,
    status_code=status.HTTP_201_CREATED,
)
def confirm_crosswalk(
    kb_id: Annotated[int, Path(alias='kbid')],
    object_id: Annotated[str, Path(alias='objectid')],
    payload: OntologyCrosswalkCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyCrosswalkRead:
    try:
        result = ontology_service.confirm_crosswalk(db, wallet_address, kb_id, object_id, **payload.model_dump())
        return result["crosswalk"]
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post(
    '/objects/{claimantobjectid}/conflicts',
    response_model=OntologyConflictRead,
    status_code=status.HTTP_201_CREATED,
)
def report_identifier_conflict(
    kb_id: Annotated[int, Path(alias='kbid')],
    claimant_object_id: Annotated[str, Path(alias='claimantobjectid')],
    payload: OntologyConflictReportCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyConflictRead:
    try:
        return ontology_service.report_conflict(
            db, wallet_address, kb_id, claimant_object_id, **payload.model_dump()
        )
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get("/conflicts", response_model=list[OntologyConflictRead])
def list_conflicts(
    kb_id: Annotated[int, Path(alias='kbid')],
    conflict_status: Literal["open", "claim_rejected"] | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> list[OntologyConflictRead]:
    try:
        return ontology_service.list_conflicts(
            db, wallet_address, kb_id, status=conflict_status, limit=limit, offset=offset
        )
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get('/conflicts/{conflictid}', response_model=OntologyConflictRead)
def get_conflict(
    kb_id: Annotated[int, Path(alias='kbid')],
    conflict_id: Annotated[str, Path(alias='conflictid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyConflictRead:
    try:
        return ontology_service.get_conflict(db, wallet_address, kb_id, conflict_id)
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post(
    '/conflicts/{conflictid}/adjudications',
    response_model=OntologyConflictRead,
)
def adjudicate_conflict(
    kb_id: Annotated[int, Path(alias='kbid')],
    conflict_id: Annotated[str, Path(alias='conflictid')],
    payload: OntologyConflictAdjudicate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyConflictRead:
    try:
        return ontology_service.adjudicate_conflict(
            db, wallet_address, kb_id, conflict_id, **payload.model_dump()
        )
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post("/relations", response_model=OntologyRelationTypeRead, status_code=status.HTTP_201_CREATED)
def create_relation_type(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: OntologyRelationTypeCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyRelationTypeRead:
    try:
        return ontology_assertion_service.create_relation_type(
            db, wallet_address, kb_id, **payload.model_dump()
        )
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get("/relations", response_model=list[OntologyRelationTypeRead])
def list_relation_types(
    kb_id: Annotated[int, Path(alias='kbid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> list[OntologyRelationTypeRead]:
    try:
        return ontology_assertion_service.list_relation_types(db, wallet_address, kb_id)
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post(
    '/relations/{relationtypeid}/assertions',
    response_model=OntologyAssertionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_assertion(
    kb_id: Annotated[int, Path(alias='kbid')],
    relation_type_id: Annotated[str, Path(alias='relationtypeid')],
    payload: OntologyAssertionCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyAssertionRead:
    try:
        return ontology_assertion_service.create_assertion(
            db, wallet_address, kb_id, relation_type_id, **payload.model_dump()
        )
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get("/assertions", response_model=list[OntologyAssertionRead])
def list_assertions(
    kb_id: Annotated[int, Path(alias='kbid')],
    assertion_status: AssertionStatusValue | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> list[OntologyAssertionRead]:
    try:
        return ontology_assertion_service.list_assertions(
            db, wallet_address, kb_id, status=assertion_status, limit=limit, offset=offset
        )
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get('/assertions/{assertionid}', response_model=OntologyAssertionRead)
def get_assertion(
    kb_id: Annotated[int, Path(alias='kbid')],
    assertion_id: Annotated[str, Path(alias='assertionid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyAssertionRead:
    try:
        return ontology_assertion_service.get_assertion(db, wallet_address, kb_id, assertion_id)
    except OntologyError as exc:
        _raise_http_error(exc)


@router.post('/assertions/{assertionid}/reviews', response_model=OntologyAssertionRead)
def review_assertion(
    kb_id: Annotated[int, Path(alias='kbid')],
    assertion_id: Annotated[str, Path(alias='assertionid')],
    payload: OntologyAssertionReviewCreate,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyAssertionRead:
    try:
        return ontology_assertion_service.review_assertion(
            db, wallet_address, kb_id, assertion_id, **payload.model_dump()
        )
    except OntologyError as exc:
        _raise_http_error(exc)


@router.get('/releases/{releaseid}', response_model=OntologyReleaseSnapshotRead)
def get_ontology_release_snapshot(
    kb_id: Annotated[int, Path(alias='kbid')],
    release_id: Annotated[int, Path(alias='releaseid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> OntologyReleaseSnapshotRead:
    try:
        return ontology_release_service.get_snapshot(
            db, wallet_address=wallet_address, kb_id=kb_id, release_id=release_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
