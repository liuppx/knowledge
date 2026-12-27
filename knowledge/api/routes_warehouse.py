from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.adapters.warehouse_tool import build_warehouse_asset_store
from knowledge.api.deps import get_current_wallet
from knowledge.db.session import get_db
from knowledge.models import KnowledgeBase, Source, SourceBinding
from knowledge.ports.storage import AssetStoreError
from knowledge.schemas.warehouse import (
    SourceBindingCreateRequest,
    SourceBindingResponse,
    SourceBindingUpdateRequest,
)
from knowledge.services.bindings import BindingService
from knowledge.services.warehouse_access import (
    WarehouseAccessService,
    WarehousePermissionError,
)
from knowledge.services.warehouse_scope import (
    authorized_path_root,
    normalize_authorized_path,
)

router = APIRouter(prefix="/api/v2/public", tags=["warehouse_sources"])
logger = logging.getLogger(__name__)
asset_store = build_warehouse_asset_store()
warehouse_access_service = WarehouseAccessService()
binding_service = BindingService()


def _binding_summary_or_404(db: Session, kb: KnowledgeBase, binding_id: int) -> dict:
    summaries = binding_service.list_binding_summaries(db, kb)
    for item in summaries:
        if int(item["id"]) == int(binding_id):
            return item
    raise HTTPException(status_code=404, detail="binding not found")


@router.post('/knowledge/{kbid}/bindings', response_model=SourceBindingResponse)
def create_binding(
    kb_id: Annotated[int, Path(alias='kbid')],
    payload: SourceBindingCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> SourceBindingResponse:
    kb = db.get(KnowledgeBase, kb_id)
    if kb is None or kb.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    try:
        normalized_source_path = normalize_authorized_path(payload.source_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        resolved = warehouse_access_service.resolve_authorization_access(
            db, wallet_address, kb_id, payload.warehouse_authorization_id, normalized_source_path,
        )
        authorization = resolved.authorization_record
        root = authorized_path_root(normalized_source_path, authorization.path_prefixes)
        if normalized_source_path == root:
            entry_type = "directory"
        else:
            parent_path = normalized_source_path.rsplit("/", 1)[0] or "/"
            context = warehouse_access_service.asset_context(wallet_address, resolved)
            entries = asset_store.list(context, parent_path)
            entry_type = next(
                (entry.entry_type for entry in entries if entry.reference.object_id.rstrip("/") == normalized_source_path.rstrip("/")),
                None,
            )
        if entry_type is None:
            raise HTTPException(status_code=404, detail="Warehouse path is not accessible")
    except HTTPException:
        raise
    except WarehousePermissionError as exc:
        raise HTTPException(403, "请检查 Warehouse 路径和目录授权。") from exc
    except AssetStoreError as exc:
        status = {"permission_denied": 403, "not_found": 404}.get(exc.code, 503)
        raise HTTPException(status, "请检查 Warehouse 路径和目录授权。") from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("failed to validate scoped Warehouse path", extra={"kb_id": kb_id, "path": normalized_source_path})
        raise HTTPException(status_code=503, detail="Warehouse authorization service is unavailable") from exc
    requested_scope_type = str(payload.scope_type or "auto").strip().lower() or "auto"
    scope_type = entry_type if requested_scope_type == "auto" else requested_scope_type
    if scope_type not in {"file", "directory"} or scope_type != entry_type:
        raise HTTPException(status_code=400, detail="scope_type does not match the Warehouse path")
    existing = db.scalar(select(SourceBinding).where(SourceBinding.kb_id == kb_id, SourceBinding.source_path == normalized_source_path))
    if existing is None:
        existing = SourceBinding(kb_id=kb_id, source_path=normalized_source_path, scope_type=scope_type, warehouse_authorization_id=authorization.id)
        db.add(existing)
    else:
        existing.scope_type = scope_type
        existing.warehouse_authorization_id = authorization.id
        source = _bound_source(db, existing)
        if source:
            source.scope_type = scope_type
            source.warehouse_authorization_id = authorization.id if existing.enabled else None
    db.commit()
    return SourceBindingResponse.model_validate(_binding_summary_or_404(db, kb, existing.id))


def _bound_source(db: Session, binding: SourceBinding) -> Source | None:
    return db.scalar(select(Source).where(Source.kb_id == binding.kb_id, Source.binding_id == binding.id))


@router.delete('/knowledge/{kbid}/bindings/{bindingid}')
def delete_binding(
    kb_id: Annotated[int, Path(alias='kbid')],
    binding_id: Annotated[int, Path(alias='bindingid')],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> dict:
    kb = db.get(KnowledgeBase, kb_id)
    if kb is None or kb.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    binding = db.get(SourceBinding, binding_id)
    if binding is None or binding.kb_id != kb_id:
        raise HTTPException(status_code=404, detail="binding not found")
    source = _bound_source(db, binding)
    if source:
        source.enabled = False
        source.sync_status = "disabled"
        source.warehouse_authorization_id = None
    db.delete(binding)
    db.commit()
    return {"ok": True}


@router.patch('/knowledge/{kbid}/bindings/{bindingid}', response_model=SourceBindingResponse)
def update_binding(
    kb_id: Annotated[int, Path(alias='kbid')],
    binding_id: Annotated[int, Path(alias='bindingid')],
    payload: SourceBindingUpdateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> dict:
    kb = db.get(KnowledgeBase, kb_id)
    if kb is None or kb.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    binding = db.get(SourceBinding, binding_id)
    if binding is None or binding.kb_id != kb_id:
        raise HTTPException(status_code=404, detail="binding not found")
    binding.enabled = bool(payload.enabled)
    source = _bound_source(db, binding)
    if source:
        source.enabled = binding.enabled
        source.sync_status = "pending_sync" if binding.enabled else "disabled"
        source.warehouse_authorization_id = binding.warehouse_authorization_id if binding.enabled else None
    db.commit()
    return SourceBindingResponse.model_validate(_binding_summary_or_404(db, kb, binding.id))


@router.get('/knowledge/{kbid}/bindings', response_model=list[SourceBindingResponse])
def list_bindings(kb_id: Annotated[int, Path(alias='kbid')], wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> list[dict]:
    kb = db.get(KnowledgeBase, kb_id)
    if kb is None or kb.owner_wallet_address != wallet_address:
        raise HTTPException(status_code=404, detail="knowledge base not found")
    return binding_service.list_binding_summaries(db, kb)
