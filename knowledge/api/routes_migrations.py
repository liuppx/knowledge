from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from knowledge.api.deps import get_migration_principal
from knowledge.api.routes_kbs import create_kb
from knowledge.api.routes_memory import _serialize_short_term
from knowledge.api.routes_tasks import create_import_task_from_bindings
from knowledge.api.routes_warehouse import create_binding, upload_to_app_dir
from knowledge.db.session import get_db
from knowledge.schemas.kb import KBCreateRequest, KBResponse
from knowledge.schemas.memory import (
    LongTermMemoryCreateRequest,
    LongTermMemoryResponse,
    ShortTermMemoryCreateRequest,
    ShortTermMemoryResponse,
)
from knowledge.schemas.tasks import BindingTaskCreateRequest, TaskResponse
from knowledge.schemas.warehouse import SourceBindingCreateRequest, SourceBindingResponse, UploadResponse
from knowledge.services.conversation import build_memory_session_key
from knowledge.services.memory import MemoryService
from knowledge.services.warehouse_scope import ensure_current_app_path, warehouse_app_path


router = APIRouter(prefix="/api/v1/internal/migrations", tags=["session_migration"])
memory_service = MemoryService()


@router.get("/whoami")
def migration_whoami(principal=Depends(get_migration_principal)) -> dict:
    return {
        "service_id": principal.service_id,
        "principal_id": principal.id,
        "owner_wallet_address": principal.owner_wallet_address,
        "status": principal.principal_status,
    }


@router.post("/kbs", response_model=KBResponse)
def create_migration_kb(
    payload: KBCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    return create_kb(payload, principal.owner_wallet_address, db)


@router.post("/kbs/{kbid}/sessions/upload", response_model=UploadResponse)
async def upload_migration_session(
    kbid: int,
    file: UploadFile = File(...),
    target_dir: str = Form(...),
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_owned_kb(db, principal.owner_wallet_address, kbid)
    _ensure_session_path(target_dir, "target_dir")
    return await upload_to_app_dir(file, target_dir, principal.owner_wallet_address, db)


@router.post("/kbs/{kbid}/bindings", response_model=SourceBindingResponse)
def create_migration_binding(
    kbid: int,
    payload: SourceBindingCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_owned_kb(db, principal.owner_wallet_address, kbid)
    _ensure_session_path(payload.source_path, "source_path")
    return create_binding(kbid, payload, principal.owner_wallet_address, db)


@router.post("/kbs/{kbid}/tasks:importfrombindings", response_model=TaskResponse)
def create_migration_import_task(
    kbid: int,
    payload: BindingTaskCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_owned_kb(db, principal.owner_wallet_address, kbid)
    return create_import_task_from_bindings(kbid, payload, principal.owner_wallet_address, db)


@router.post("/memories/durable", response_model=LongTermMemoryResponse)
def create_migration_durable_memory(
    payload: LongTermMemoryCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    if payload.kb_id is not None:
        _ensure_owned_kb(db, principal.owner_wallet_address, payload.kb_id)
    return memory_service.create_long_term(db, principal.owner_wallet_address, payload.model_dump())


@router.post("/memories/working", response_model=ShortTermMemoryResponse)
def create_migration_working_memory(
    payload: ShortTermMemoryCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    create_payload = payload.model_dump(exclude={"memory_namespace"})
    create_payload["session_id"] = build_memory_session_key(
        payload.session_id,
        payload.memory_namespace,
    ) or payload.session_id
    memory = memory_service.create_short_term(db, principal.owner_wallet_address, create_payload)
    return _serialize_short_term(memory)


def _ensure_owned_kb(db: Session, wallet_address: str, kb_id: int) -> None:
    from knowledge.models import KnowledgeBase

    kb = db.get(KnowledgeBase, kb_id)
    if kb is None or kb.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="knowledge base not found")


def _ensure_session_path(path: str, label: str) -> str:
    try:
        normalized = ensure_current_app_path(path, label)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session_root = warehouse_app_path("agent-sessions")
    if normalized != session_root and not normalized.startswith(f"{session_root}/"):
        raise HTTPException(status_code=400, detail=f"{label} must be under {session_root}")
    return normalized
