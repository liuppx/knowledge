from __future__ import annotations
from typing import Annotated

import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Path
from sqlalchemy.orm import Session

from knowledge.api.deps import get_migration_principal
from knowledge.api.routes_kbs import create_kb
from knowledge.api.routes_memory import _serialize_short_term
from knowledge.api.routes_tasks import create_import_task_from_bindings, get_task
from knowledge.api.routes_warehouse import create_binding, upload_to_app_dir
from knowledge.db.session import get_db
from knowledge.models import SourceBinding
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


router = APIRouter(prefix="/api/v2/internal/migrations", tags=["session_migration"])
memory_service = MemoryService()


@router.get("/whoami")
def migration_whoami(principal=Depends(get_migration_principal)) -> dict:
    return {
        "service_id": principal.service_id,
        "principal_id": principal.id,
        "owner_wallet_address": principal.owner_wallet_address,
        "status": principal.principal_status,
        "session_root": warehouse_app_path("uploads/agent-sessions"),
    }


@router.post("/knowledge", response_model=KBResponse)
def create_migration_kb(
    payload: KBCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    return create_kb(payload, principal.owner_wallet_address, db)


@router.post('/knowledge/{kbid}/sessions:upload', response_model=UploadResponse)
async def upload_migration_session(
    kb_id: Annotated[int, Path(alias='kbid')],
    file: UploadFile = File(...),
    target_dir: str = Form(...),
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_owned_kb(db, principal.owner_wallet_address, kb_id)
    _ensure_session_path(target_dir, kb_id, "target_dir")
    filename = str(file.filename or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,180}\.md", filename) or filename in {".", ".."}:
        raise HTTPException(status_code=400, detail="session filename must be a simple Markdown filename")
    content = await file.read(64 * 1024 * 1024 + 1)
    if len(content) > 64 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="session document exceeds 64 MiB")
    await file.seek(0)
    return await upload_to_app_dir(file, target_dir, principal.owner_wallet_address, db)


@router.post('/knowledge/{kbid}/bindings', response_model=SourceBindingResponse)
def create_migration_binding(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: SourceBindingCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_owned_kb(db, principal.owner_wallet_address, kb_id)
    _ensure_session_path(payload.source_path, kb_id, "source_path")
    return create_binding(kb_id, payload, principal.owner_wallet_address, db)


@router.post('/knowledge/{kbid}/tasks:importfrombindings', response_model=TaskResponse)
def create_migration_import_task(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: BindingTaskCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_owned_kb(db, principal.owner_wallet_address, kb_id)
    if not payload.binding_ids:
        raise HTTPException(status_code=400, detail="binding_ids must explicitly select session archive bindings")
    bindings = list(
        db.query(SourceBinding)
        .filter(SourceBinding.kb_id == kb_id, SourceBinding.id.in_(payload.binding_ids), SourceBinding.enabled.is_(True))
        .all()
    )
    if len({binding.id for binding in bindings}) != len(set(payload.binding_ids)):
        raise HTTPException(status_code=400, detail="selected binding is missing, disabled, or outside the knowledge base")
    for binding in bindings:
        _ensure_session_path(binding.source_path, kb_id, "binding source_path")
    task = create_import_task_from_bindings(kb_id, payload, principal.owner_wallet_address, db)
    return task


@router.get('/tasks/{taskid}', response_model=TaskResponse)
def get_migration_task(
    task_id: Annotated[int, Path(alias='taskid')],
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    return get_task(task_id, principal.owner_wallet_address, db)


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


def _session_root(kb_id: int) -> str:
    return warehouse_app_path(f"uploads/agent-sessions/{kb_id}")


def _ensure_session_path(path: str, kb_id: int, label: str) -> str:
    raw_parts = str(path or "").replace("\\", "/").split("/")
    if any(part in {".", ".."} for part in raw_parts):
        raise HTTPException(status_code=400, detail=f"{label} contains an invalid path segment")
    try:
        normalized = ensure_current_app_path(path, label)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session_root = _session_root(kb_id)
    if normalized != session_root and not normalized.startswith(f"{session_root}/"):
        raise HTTPException(status_code=400, detail=f"{label} must be under {session_root}")
    return normalized
