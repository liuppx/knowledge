from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.api.deps import get_migration_principal
from knowledge.api.routes_kbs import create_kb
from knowledge.api.routes_memory import _serialize_short_term
from knowledge.api.routes_tasks import create_import_task_from_bindings, get_task
from knowledge.api.routes_warehouse import create_binding
from knowledge.api.routes_warehouse_files import save_directory_file
from knowledge.db.session import get_db
from knowledge.models import SourceBinding, WarehouseAuthorization
from knowledge.schemas.kb import KBCreateRequest, KBResponse
from knowledge.schemas.memory import (
    LongTermMemoryCreateRequest,
    LongTermMemoryResponse,
    ShortTermMemoryCreateRequest,
    ShortTermMemoryResponse,
)
from knowledge.schemas.tasks import BindingTaskCreateRequest, TaskResponse
from knowledge.schemas.warehouse import (
    SourceBindingCreateRequest,
    SourceBindingResponse,
    UploadResponse,
)
from knowledge.services.conversation import build_memory_session_key
from knowledge.services.memory import MemoryService
from knowledge.services.warehouse_scope import (
    authorized_path_root,
    normalize_authorized_path,
)
from knowledge.utils.time import utc_now

router = APIRouter(prefix="/api/v2/internal/migrations", tags=["session_migration"])
memory_service = MemoryService()


@router.get("/whoami")
def migration_whoami(principal=Depends(get_migration_principal)) -> dict:
    return {
        "service_id": principal.service_id,
        "principal_id": principal.id,
        "owner_wallet_address": principal.owner_wallet_address,
        "status": principal.principal_status,
    }


@router.post("/knowledge", response_model=KBResponse)
def create_migration_kb(
    payload: KBCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    return create_kb(payload, principal.owner_wallet_address, db)


@router.post('/knowledge/{kbid}/sessions:upload', response_model=UploadResponse)
def upload_migration_session(
    kb_id: Annotated[int, Path(alias='kbid')],
    file: UploadFile = File(...),
    target_dir: str = Form(...),
    warehouse_authorization_id: str = Form(..., min_length=8, max_length=64),
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_session_path(db, principal, kb_id, warehouse_authorization_id, target_dir)
    filename = str(file.filename or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,180}\.md", filename) or filename in {".", ".."}:
        raise HTTPException(status_code=400, detail="session filename must be a simple Markdown filename")
    return save_directory_file(kb_id, warehouse_authorization_id, target_dir, file, principal.owner_wallet_address, db, allow_identical=True)


@router.post('/knowledge/{kbid}/bindings', response_model=SourceBindingResponse)
def create_migration_binding(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: SourceBindingCreateRequest,
    principal=Depends(get_migration_principal),
    db: Session = Depends(get_db),
):
    _ensure_session_path(db, principal, kb_id, payload.warehouse_authorization_id, payload.source_path)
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
        _ensure_session_path(db, principal, kb_id, binding.warehouse_authorization_id, binding.source_path)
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


@router.get("/knowledge/{kbid}/directories")
def migration_directories(
    kb_id: Annotated[int, Path(alias="kbid")],
    principal=Depends(get_migration_principal), db: Session = Depends(get_db),
) -> list[dict[str, str]]:
    _ensure_owned_kb(db, principal.owner_wallet_address, kb_id)
    grants = db.scalars(select(WarehouseAuthorization).where(
        WarehouseAuthorization.kb_id == kb_id,
        WarehouseAuthorization.owner_wallet_address == principal.owner_wallet_address,
        WarehouseAuthorization.status == "active",
        WarehouseAuthorization.expires_at > utc_now(),
    ))
    return [
        {"warehouse_authorization_id": grant.id, "session_root": f"{normalize_authorized_path(root)}/agent-sessions/{kb_id}"}
        for grant in grants if {"asset:read", "asset:write"}.issubset(grant.scopes or [])
        for root in grant.path_prefixes or []
    ]


def _ensure_session_path(db: Session, principal, kb_id: int, authorization_id: str, path: str) -> None:
    roots = [
        item["session_root"] for item in migration_directories(kb_id, principal, db)
        if item["warehouse_authorization_id"] == authorization_id
    ]
    if not roots:
        raise HTTPException(403, "请先为此知识库连接 Warehouse 读写目录")
    if not authorized_path_root(path, roots):
        raise HTTPException(400, "请选择此知识库的会话归档目录")
