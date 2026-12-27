from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from knowledge.api.deps import get_current_wallet
from knowledge.db.session import get_db
from knowledge.models import ImportTask, ImportTaskItem, KnowledgeBase, SourceBinding
from knowledge.schemas.tasks import (
    BindingTaskCreateRequest,
    TaskCreateRequest,
    TaskItemRead,
    TaskResponse,
)
from knowledge.services.ingestion import IngestionService
from knowledge.services.task_queue import TaskQueueService
from knowledge.services.warehouse_scope import normalize_authorized_path
from knowledge.utils.time import utc_now

router = APIRouter(prefix="/api/v2/public", tags=["ingestion_tasks"])
ingestion_service = IngestionService()
task_queue_service = TaskQueueService()
TERMINAL_TASK_STATUSES = {"succeeded", "failed", "partial_success", "canceled"}


def _queue_context(db: Session) -> tuple[ImportTask | None, dict[int, int]]:
    running_task = db.scalar(
        select(ImportTask)
        .where(ImportTask.status.in_(("running", "cancel_requested")))
        .order_by(ImportTask.started_at.asc().nulls_last(), ImportTask.created_at.asc(), ImportTask.id.asc())
    )
    pending_ids = list(
        db.scalars(
            select(ImportTask.id)
            .where(ImportTask.status == "pending")
            .order_by(ImportTask.created_at.asc(), ImportTask.id.asc())
        ).all()
    )
    return running_task, {task_id: index + 1 for index, task_id in enumerate(pending_ids)}


def _serialize_task(task: ImportTask, running_task: ImportTask | None, pending_positions: dict[int, int]) -> dict:
    status = str(task.status or "")
    queue_state = None
    if status == "pending":
        queue_state = "queued"
    elif status == "running":
        queue_state = "running"
    elif status == "cancel_requested":
        queue_state = "cancelling"
    elif status == "canceled":
        queue_state = "canceled"
    wait_duration_ms = None
    if task.started_at is not None:
        wait_duration_ms = max(0, int((task.started_at - task.created_at).total_seconds() * 1000))
    run_duration_ms = None
    if task.started_at is not None:
        finished_at = task.finished_at or utc_now()
        run_duration_ms = max(0, int((finished_at - task.started_at).total_seconds() * 1000))
    return {
        "id": task.id,
        "owner_wallet_address": task.owner_wallet_address,
        "kb_id": task.kb_id,
        "task_type": task.task_type,
        "status": task.status,
        "source_paths": task.source_paths,
        "stats_json": task.stats_json,
        "error_message": task.error_message,
        "created_at": task.created_at,
        "started_at": task.started_at,
        "finished_at": task.finished_at,
        "queue_state": queue_state,
        "queue_position": pending_positions.get(task.id),
        "current_running_task_id": running_task.id if running_task is not None else None,
        "current_running_task_type": running_task.task_type if running_task is not None else None,
        "cancelable": status not in TERMINAL_TASK_STATUSES,
        "claimed_by": task.claimed_by,
        "heartbeat_at": task.heartbeat_at,
        "last_stage": task.last_stage,
        "wait_duration_ms": wait_duration_ms,
        "run_duration_ms": run_duration_ms,
    }


def _validate_kb(db: Session, wallet_address: str, kb_id: int) -> KnowledgeBase:
    kb = db.get(KnowledgeBase, kb_id)
    if kb is None or kb.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    return kb


def _create_task_response(db: Session, task: ImportTask) -> dict:
    running_task, pending_positions = _queue_context(db)
    return _serialize_task(task, running_task, pending_positions)


def _create_task(
    db: Session,
    wallet_address: str,
    kb_id: int,
    task_type: str,
    source_paths: list[str],
    stats_json: dict | None = None,
) -> dict:
    try:
        scoped_paths = [normalize_authorized_path(path) for path in source_paths if str(path or "").strip()]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    normalized_paths = task_queue_service.compress_source_paths(scoped_paths)
    if not normalized_paths:
        raise HTTPException(status_code=400, detail="source_paths cannot be empty")
    try:
        stats_json = ingestion_service.task_access(db, wallet_address, kb_id, task_type, normalized_paths, stats_json or {})
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from exc
    duplicate, conflict_message = task_queue_service.find_active_duplicate_or_conflict(
        db=db,
        wallet_address=wallet_address,
        kb_id=kb_id,
        task_type=task_type,
        source_paths=normalized_paths,
    )
    if duplicate is not None:
        if (duplicate.stats_json or {}).get("path_grants") != stats_json.get("path_grants"):
            raise HTTPException(409, "An active task uses a different Warehouse authorization")
        return _create_task_response(db, duplicate)
    if conflict_message:
        raise HTTPException(status_code=409, detail=conflict_message)
    task = ingestion_service.create_task(db, wallet_address, kb_id, task_type, normalized_paths, stats_json=stats_json)
    return _create_task_response(db, task)


def _resolve_binding_paths(
    db: Session,
    kb_id: int,
    payload: BindingTaskCreateRequest | None = None,
) -> tuple[list[str], list[int]]:
    binding_ids = list(dict.fromkeys(int(value) for value in ((payload.binding_ids if payload else []) or []) if int(value) > 0))
    stmt = (
        select(SourceBinding)
        .where(SourceBinding.kb_id == kb_id)
        .where(SourceBinding.enabled.is_(True))
        .order_by(SourceBinding.created_at.asc(), SourceBinding.id.asc())
    )
    if binding_ids:
        stmt = stmt.where(SourceBinding.id.in_(binding_ids))
    bindings = list(db.scalars(stmt).all())
    if binding_ids:
        found_ids = {binding.id for binding in bindings}
        missing_ids = [binding_id for binding_id in binding_ids if binding_id not in found_ids]
        if missing_ids:
            raise HTTPException(
                status_code=400,
                detail=f"binding not found, disabled, or not in knowledge base: {', '.join(str(item) for item in missing_ids)}",
            )
    if not bindings:
        raise HTTPException(status_code=400, detail="no enabled bindings available for knowledge base")
    source_paths = task_queue_service.compress_source_paths(
        [binding.source_path for binding in bindings if str(binding.source_path or "").strip()]
    )
    if not source_paths:
        raise HTTPException(status_code=400, detail="selected bindings have no usable source paths")
    return source_paths, [binding.id for binding in bindings]


@router.post('/knowledge/{kbid}/tasks:import', response_model=TaskResponse)
def create_import_task(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: TaskCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> ImportTask:
    _validate_kb(db, wallet_address, kb_id)
    stats_json = {"warehouse_authorization_id": payload.warehouse_authorization_id} if payload.warehouse_authorization_id else None
    return _create_task(db, wallet_address, kb_id, "import", payload.source_paths, stats_json=stats_json)


@router.post('/knowledge/{kbid}/tasks:reindex', response_model=TaskResponse)
def create_reindex_task(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: TaskCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> ImportTask:
    _validate_kb(db, wallet_address, kb_id)
    stats_json = {"warehouse_authorization_id": payload.warehouse_authorization_id} if payload.warehouse_authorization_id else None
    return _create_task(db, wallet_address, kb_id, "reindex", payload.source_paths, stats_json=stats_json)


@router.post('/knowledge/{kbid}/tasks:delete', response_model=TaskResponse)
def create_delete_task(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: TaskCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> ImportTask:
    _validate_kb(db, wallet_address, kb_id)
    stats_json = {"warehouse_authorization_id": payload.warehouse_authorization_id} if payload.warehouse_authorization_id else None
    return _create_task(db, wallet_address, kb_id, "delete", payload.source_paths, stats_json=stats_json)


@router.post('/knowledge/{kbid}/tasks:importfrombindings', response_model=TaskResponse)
def create_import_task_from_bindings(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: BindingTaskCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> dict:
    _validate_kb(db, wallet_address, kb_id)
    source_paths, resolved_binding_ids = _resolve_binding_paths(db, kb_id, payload)
    return _create_task(
        db,
        wallet_address,
        kb_id,
        "import",
        source_paths,
        stats_json={"created_from": "bindings", "binding_ids": resolved_binding_ids},
    )


@router.post('/knowledge/{kbid}/tasks:reindexfrombindings', response_model=TaskResponse)
def create_reindex_task_from_bindings(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: BindingTaskCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> dict:
    _validate_kb(db, wallet_address, kb_id)
    source_paths, resolved_binding_ids = _resolve_binding_paths(db, kb_id, payload)
    return _create_task(
        db,
        wallet_address,
        kb_id,
        "reindex",
        source_paths,
        stats_json={"created_from": "bindings", "binding_ids": resolved_binding_ids},
    )


@router.post('/knowledge/{kbid}/tasks:deletefrombindings', response_model=TaskResponse)
def create_delete_task_from_bindings(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: BindingTaskCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> dict:
    _validate_kb(db, wallet_address, kb_id)
    source_paths, resolved_binding_ids = _resolve_binding_paths(db, kb_id, payload)
    return _create_task(
        db,
        wallet_address,
        kb_id,
        "delete",
        source_paths,
        stats_json={"created_from": "bindings", "binding_ids": resolved_binding_ids},
    )


@router.get("/tasks", response_model=list[TaskResponse])
def list_tasks(wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> list[dict]:
    tasks = list(
        db.scalars(
            select(ImportTask)
            .where(ImportTask.owner_wallet_address == wallet_address)
            .order_by(ImportTask.created_at.desc(), ImportTask.id.desc())
        ).all()
    )
    running_task, pending_positions = _queue_context(db)
    return [_serialize_task(task, running_task, pending_positions) for task in tasks]


@router.get('/tasks/{taskid}', response_model=TaskResponse)
def get_task(task_id: Annotated[int, Path(alias='taskid')], wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> dict:
    task = db.get(ImportTask, task_id)
    if task is None or task.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="task not found")
    running_task, pending_positions = _queue_context(db)
    return _serialize_task(task, running_task, pending_positions)


@router.post('/tasks/{taskid}:retry', response_model=TaskResponse)
def retry_task(task_id: Annotated[int, Path(alias='taskid')], wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> ImportTask:
    task = db.get(ImportTask, task_id)
    if task is None or task.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="task not found")
    if task.task_type != "delete" and not (task.stats_json or {}).get("path_grants"):
        raise HTTPException(409, "历史任务没有目录授权，请重新连接目录并新建任务")
    return _create_task(
        db=db,
        wallet_address=wallet_address,
        kb_id=task.kb_id,
        task_type=task.task_type,
        source_paths=list(task.source_paths),
        stats_json={
            **{key: value for key, value in (task.stats_json or {}).items()
               if key in {"warehouse_authorization_id", "binding_ids", "created_from", "path_grants"}},
            "retried_from_task_id": task.id,
        },
    )


@router.post('/tasks/{taskid}:cancel', response_model=TaskResponse)
def cancel_task(task_id: Annotated[int, Path(alias='taskid')], wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> dict:
    task = db.get(ImportTask, task_id, with_for_update=True)
    if task is None or task.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="task not found")
    if task.status in TERMINAL_TASK_STATUSES:
        raise HTTPException(status_code=400, detail="task already finished")
    target_status = "canceled" if task.status == "pending" else "cancel_requested"
    try:
        if task.status == "pending":
            task.status = "canceled"
            task.finished_at = utc_now()
            task.error_message = "canceled by user"
            task.stats_json = {
                **(task.stats_json or {}),
                "canceled": True,
                "rollback": {"applied": False, "reason": "task not started"},
            }
        else:
            task.status = "cancel_requested"
            task.error_message = "cancel requested by user"
        db.commit()
        db.refresh(task)
        running_task, pending_positions = _queue_context(db)
        return _serialize_task(task, running_task, pending_positions)
    except OperationalError as exc:
        db.rollback()
        if "database is locked" not in str(exc).lower():
            raise
        running_task, pending_positions = _queue_context(db)
        synthetic = _serialize_task(task, running_task, pending_positions)
        synthetic["status"] = target_status
        synthetic["queue_state"] = "cancelling" if target_status == "cancel_requested" else "canceled"
        synthetic["cancelable"] = target_status != "canceled"
        synthetic["error_message"] = "cancel signal accepted; waiting for worker to observe"
        return synthetic


@router.get('/tasks/{taskid}/items', response_model=list[TaskItemRead])
def task_items(task_id: Annotated[int, Path(alias='taskid')], wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> list[dict]:
    task = db.get(ImportTask, task_id)
    if task is None or task.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="task not found")
    items = list(
        db.scalars(
            select(ImportTaskItem)
            .where(ImportTaskItem.task_id == task_id)
            .order_by(ImportTaskItem.created_at.asc())
        ).all()
    )
    return [
        {
            "id": item.id,
            "source_path": item.source_path,
            "file_name": item.file_name,
            "status": item.status,
            "message": item.message,
            "processed_chunks": item.processed_chunks,
            "source_version": item.source_version,
            "stage": item.stage,
            "duration_ms": item.duration_ms,
            "error_type": item.error_type,
            "created_at": item.created_at,
        }
        for item in items
    ]
