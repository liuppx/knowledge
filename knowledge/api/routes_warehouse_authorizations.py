from __future__ import annotations

import base64
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from sqlalchemy.orm import Session

from knowledge.api.deps import get_current_wallet
from knowledge.core.origins import request_origin
from knowledge.db.session import get_db
from knowledge.models import WarehouseAuthorization
from knowledge.schemas.warehouse import (
    WarehouseAuthorizationCompleteRequest,
    WarehouseAuthorizationCompleteResponse,
    WarehouseAuthorizationCreateRequest,
    WarehouseAuthorizationCreateResponse,
    WarehouseAuthorizationListResponse,
    WarehouseAuthorizationRead,
)
from knowledge.services.warehouse_authorizations import WarehouseAuthorizationError, WarehouseAuthorizationService
from knowledge.utils.time import utc_now


router = APIRouter(tags=["warehouse_authorizations"])
authorization_service = WarehouseAuthorizationService()


def _raise_service_error(exc: WarehouseAuthorizationError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def _public_origin(request: Request) -> str:
    try:
        return request_origin(request.url.scheme, request.headers.get("host", ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="request origin is invalid") from exc


def _read(item: WarehouseAuthorization) -> WarehouseAuthorizationRead:
    status = item.status
    if status == "pending" and item.request_expires_at <= utc_now():
        status = "expired"
    return WarehouseAuthorizationRead(
        id=item.id,
        knowledge_base_id=item.kb_id,
        status=status,
        requested_scopes=list(item.requested_scopes or []),
        scopes=list(item.scopes or []),
        path_prefixes=list(item.path_prefixes or []),
        warehouse_authorization_id=item.warehouse_authorization_id,
        warehouse_credential_id=item.warehouse_credential_id,
        request_expires_at=item.request_expires_at,
        expires_at=item.expires_at,
        created_at=item.created_at,
    )


@router.post(
    "/api/v2/public/knowledge/{kbid}/warehouse/authorizations",
    response_model=WarehouseAuthorizationCreateResponse,
    status_code=201,
)
def create_warehouse_authorization(
    kbid: Annotated[int, Path(ge=1)],
    payload: WarehouseAuthorizationCreateRequest,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> WarehouseAuthorizationCreateResponse:
    try:
        item = authorization_service.create(
            db,
            wallet_address=wallet_address,
            kb_id=kbid,
            scopes=payload.scopes,
            expires_in=payload.expires_in,
            idempotency_key=idempotency_key,
            request_id=request.state.request_id,
            public_origin=_public_origin(request),
        )
    except WarehouseAuthorizationError as exc:
        _raise_service_error(exc)
    max_expires_at = item.max_expires_at or item.created_at + timedelta(seconds=item.requested_expires_in)
    return WarehouseAuthorizationCreateResponse(
        id=item.id,
        status=item.status,
        requested_scopes=list(item.requested_scopes or []),
        authorization_url=item.authorization_url,
        expires_at=item.request_expires_at,
        max_expires_at=max_expires_at,
    )


@router.get(
    "/api/v2/public/knowledge/{kbid}/warehouse/authorizations",
    response_model=WarehouseAuthorizationListResponse,
)
def list_warehouse_authorizations(
    kbid: Annotated[int, Path(ge=1)],
    page_size: int = Query(default=50, ge=1, le=100),
    page_token: str | None = Query(default=None, max_length=128),
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> WarehouseAuthorizationListResponse:
    try:
        items = authorization_service.list(db, wallet_address, kbid)
    except WarehouseAuthorizationError as exc:
        _raise_service_error(exc)
    offset = 0
    if page_token:
        try:
            decoded = base64.urlsafe_b64decode(page_token + "=" * (-len(page_token) % 4)).decode("ascii")
            offset = int(decoded)
            if offset < 0:
                raise ValueError
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="page_token is invalid") from exc
    page = items[offset : offset + page_size]
    next_offset = offset + len(page)
    next_token = None
    if next_offset < len(items):
        next_token = base64.urlsafe_b64encode(str(next_offset).encode("ascii")).decode("ascii").rstrip("=")
    return WarehouseAuthorizationListResponse(items=[_read(item) for item in page], next_page_token=next_token)


@router.get(
    "/api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}",
    response_model=WarehouseAuthorizationRead,
)
def get_warehouse_authorization(
    kbid: Annotated[int, Path(ge=1)],
    authorization_id: Annotated[str, Path(alias="authorizationid", min_length=8, max_length=64)],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> WarehouseAuthorizationRead:
    try:
        return _read(authorization_service.get(db, wallet_address, kbid, authorization_id))
    except WarehouseAuthorizationError as exc:
        _raise_service_error(exc)


@router.post(
    "/api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}:revoke",
    response_model=WarehouseAuthorizationRead,
)
def revoke_warehouse_authorization(
    kbid: Annotated[int, Path(ge=1)],
    authorization_id: Annotated[str, Path(alias="authorizationid", min_length=8, max_length=64)],
    request: Request,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> WarehouseAuthorizationRead:
    try:
        return _read(authorization_service.revoke(db, wallet_address, kbid, authorization_id, request.state.request_id))
    except WarehouseAuthorizationError as exc:
        _raise_service_error(exc)


@router.post(
    "/api/v2/public/warehouse/authorizations:complete",
    response_model=WarehouseAuthorizationCompleteResponse,
)
def complete_warehouse_authorization(
    payload: WarehouseAuthorizationCompleteRequest,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)],
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> WarehouseAuthorizationCompleteResponse:
    try:
        item = authorization_service.complete(
            db,
            wallet_address=wallet_address,
            state=payload.state,
            authorization_code=payload.authorization_code,
            error=payload.error,
            idempotency_key=idempotency_key,
            request_id=request.state.request_id,
            public_origin=_public_origin(request),
        )
    except WarehouseAuthorizationError as exc:
        _raise_service_error(exc)
    return WarehouseAuthorizationCompleteResponse(
        id=item.id,
        knowledge_base_id=item.kb_id,
        status=item.status,
        scopes=list(item.scopes or []),
        path_prefixes=list(item.path_prefixes or []),
        expires_at=item.expires_at,
    )
