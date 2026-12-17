from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from knowledge.api.deps import get_current_wallet
from knowledge.db.session import get_db
from knowledge.schemas.memory import (
    LongTermMemoryCreateRequest,
    MemoryIngestionEventResponse,
    MemoryIngestionRequest,
    MemoryIngestionResponse,
    LongTermMemoryResponse,
    LongTermMemoryUpdateRequest,
    ShortTermMemoryCreateRequest,
    ShortTermMemoryResponse,
    ProjectMemorySearchRequest,
    ProjectMemorySearchResponse,
    ProjectMemorySearchHit,
    ProjectMemoryWriteRequest,
    ProjectMemoryWriteResponse,
)
from knowledge.services.conversation import build_memory_session_key, parse_memory_session_key
from knowledge.services.memory_ingestion import MemoryIngestionService
from knowledge.services.memory import MemoryService
from knowledge.services.project_memory import ProjectMemoryService
from knowledge.services.service_principals import ServicePrincipalService
from knowledge.services.service_grants import ServiceGrantService
from fastapi import Header
from knowledge.models import LongTermMemory
from sqlalchemy import select


router = APIRouter(prefix="/memory", tags=["memory"])
service_router = APIRouter(prefix="/service", tags=["memory"])
owner_project_memory_router = APIRouter(tags=["memory"])
service = MemoryService()
ingestion_service = MemoryIngestionService()
project_memory_service = ProjectMemoryService()
principal_service = ServicePrincipalService()
grant_service = ServiceGrantService(principal_service=principal_service)


def _authorized_project_memory(kb_id: int, api_key: str, db: Session):
    try:
        principal = principal_service.verify_api_key(db, api_key)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="service principal not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    grants = grant_service.list_grants_for_principal(db, principal.id)
    grant = next((item for item in grants if item.kb_id == kb_id and item.grant_status == "active"), None)
    if grant is None:
        raise HTTPException(status_code=404, detail="service grant not found for knowledge base")
    try:
        kb = project_memory_service._get_kb(db, grant.owner_wallet_address, kb_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="knowledge base not found") from exc
    grant_service.mark_grant_used(db, grant)
    return grant.owner_wallet_address, kb


@service_router.post("/kbs/{kb_id}/memory/search", response_model=ProjectMemorySearchResponse)
def search_project_memory(
    kb_id: int,
    payload: ProjectMemorySearchRequest,
    x_service_api_key: str = Header(alias="X-Service-Api-Key"),
    db: Session = Depends(get_db),
):
    owner, _kb = _authorized_project_memory(kb_id, x_service_api_key, db)
    try:
        results, strategy = project_memory_service.search(
            db,
            wallet_address=owner,
            kb_id=kb_id,
            query=payload.query,
            top_k=payload.top_k,
            memory_types=payload.memory_types,
            applicability=payload.applicability,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProjectMemorySearchResponse(
        kb_id=kb_id,
        query=payload.query,
        strategy=strategy,
        hits=[ProjectMemorySearchHit(
            id=memory.id,
            content=memory.content,
            category=memory.category,
            memory_type=memory.memory_type,
            applicability=memory.applicability_json or {},
            score=score,
            created_at=memory.created_at,
            updated_at=memory.updated_at,
        ) for memory, score in results],
    )


@service_router.post("/kbs/{kb_id}/memory/writeback", response_model=ProjectMemoryWriteResponse)
def write_project_memory(
    kb_id: int,
    payload: ProjectMemoryWriteRequest,
    x_service_api_key: str = Header(alias="X-Service-Api-Key"),
    db: Session = Depends(get_db),
):
    owner, _kb = _authorized_project_memory(kb_id, x_service_api_key, db)
    try:
        memory, deduplicated = project_memory_service.write_turn(
            db,
            wallet_address=owner,
            kb_id=kb_id,
            session_id=payload.session_id,
            event_id=payload.event_id,
            user_text=payload.user_text,
            assistant_text=payload.assistant_text,
            source=payload.source,
            memory_type=payload.memory_type,
            applicability=payload.applicability,
            occurred_at=payload.timestamp,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="knowledge base not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProjectMemoryWriteResponse(
        id=memory.id,
        kb_id=kb_id,
        status=memory.status,
        memory_type=memory.memory_type,
        deduplicated=deduplicated,
    )


@service_router.delete("/kbs/{kb_id}/memory/{memory_id}")
def forget_project_memory(
    kb_id: int,
    memory_id: int,
    x_service_api_key: str = Header(alias="X-Service-Api-Key"),
    db: Session = Depends(get_db),
):
    owner, _kb = _authorized_project_memory(kb_id, x_service_api_key, db)
    try:
        service.delete_project_memory(db, owner, kb_id, memory_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="memory not found") from exc
    return {"ok": True}


@owner_project_memory_router.delete("/kbs/{kb_id}/project-memories/{memory_id}")
def forget_project_memory_as_owner(
    kb_id: int,
    memory_id: int,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
):
    try:
        project_memory_service._get_kb(db, wallet_address, kb_id)
        service.delete_project_memory(db, wallet_address, kb_id, memory_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="knowledge base not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="memory not found") from exc
    return {"ok": True}


@owner_project_memory_router.get("/kbs/{kb_id}/project-memories", response_model=list[LongTermMemoryResponse])
def list_project_memories_as_owner(
    kb_id: int,
    limit: int = 100,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
):
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    try:
        project_memory_service._get_kb(db, wallet_address, kb_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="knowledge base not found") from exc
    return list(db.scalars(
        select(LongTermMemory)
        .where(LongTermMemory.owner_wallet_address == wallet_address)
        .where(LongTermMemory.kb_id == kb_id)
        .where(LongTermMemory.status == "active")
        .order_by(LongTermMemory.updated_at.desc(), LongTermMemory.id.desc())
        .limit(limit)
    ).all())


def _serialize_short_term(memory) -> dict:
    memory_namespace, session_id = parse_memory_session_key(memory.session_id)
    return {
        "id": memory.id,
        "owner_wallet_address": memory.owner_wallet_address,
        "session_id": session_id or "",
        "memory_namespace": memory_namespace,
        "memory_type": memory.memory_type,
        "content": memory.content,
        "ttl_or_expire_at": memory.ttl_or_expire_at,
        "created_at": memory.created_at,
    }


@router.get("/long-term", response_model=list[LongTermMemoryResponse])
def list_long_term(wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)):
    return service.list_long_term(db, wallet_address)


@router.post("/long-term", response_model=LongTermMemoryResponse)
def create_long_term(payload: LongTermMemoryCreateRequest, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)):
    return service.create_long_term(db, wallet_address, payload.model_dump())


@router.patch("/long-term/{memory_id}", response_model=LongTermMemoryResponse)
def update_long_term(
    memory_id: int,
    payload: LongTermMemoryUpdateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
):
    try:
        return service.update_long_term(db, wallet_address, memory_id, payload.model_dump(exclude_none=True))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/long-term/{memory_id}")
def delete_long_term(memory_id: int, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)):
    try:
        service.delete_long_term(db, wallet_address, memory_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/short-term", response_model=list[ShortTermMemoryResponse])
def list_short_term(
    session_id: str | None = None,
    memory_namespace: str | None = None,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
):
    internal_session_id = build_memory_session_key(session_id=session_id, memory_namespace=memory_namespace) if session_id else None
    return [_serialize_short_term(memory) for memory in service.list_short_term(db, wallet_address, session_id=internal_session_id)]


@router.post("/short-term", response_model=ShortTermMemoryResponse)
def create_short_term(payload: ShortTermMemoryCreateRequest, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)):
    create_payload = payload.model_dump(exclude={"memory_namespace"})
    create_payload["session_id"] = build_memory_session_key(payload.session_id, payload.memory_namespace) or payload.session_id
    memory = service.create_short_term(db, wallet_address, create_payload)
    return _serialize_short_term(memory)


@router.delete("/short-term/{memory_id}")
def delete_short_term(memory_id: int, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)):
    try:
        service.delete_short_term(db, wallet_address, memory_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/ingestions", response_model=list[MemoryIngestionEventResponse])
def list_ingestions(
    session_id: str | None = None,
    trace_id: str | None = None,
    limit: int = 20,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
):
    return ingestion_service.list_events(db, wallet_address, session_id=session_id, trace_id=trace_id, limit=limit)


@router.post("/ingest", response_model=MemoryIngestionResponse)
def ingest_memory(payload: MemoryIngestionRequest, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)):
    try:
        return ingestion_service.ingest(db, wallet_address, payload.model_dump())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
