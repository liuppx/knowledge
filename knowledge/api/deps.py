from __future__ import annotations

import logging

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from knowledge.core.origins import request_origin
from knowledge.core.settings import get_settings
from knowledge.db.session import get_db
from knowledge.services.auth import AuthService
from knowledge.services.service_principals import ServicePrincipalService

bearer_scheme = HTTPBearer(auto_error=False)
auth_service = AuthService()
service_principal_service = ServicePrincipalService()
audit_logger = logging.getLogger("uvicorn.error")


def public_request_origin(request: Request) -> str:
    """Use the ingress Host and the scheme resolved by Uvicorn's trusted proxy middleware."""
    hosts = request.headers.getlist("host")
    if len(hosts) != 1:
        raise HTTPException(status_code=400, detail="request must have one Host header")
    try:
        return request_origin(request.scope["scheme"], hosts[0])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="request origin is invalid") from exc


def get_current_wallet(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = auth_service.parse_token(credentials.credentials, expected_type="access")
        # Wallet Identity stores the checksummed address as the wallet_users
        # primary key. Keep the exact authenticated value so foreign-key and
        # owner lookups use the same database identifier. SIWE addresses are
        # already normalized to lowercase by AuthService.
        return str(payload["wallet_address"])
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


def get_migration_principal(
    x_service_api_key: str = Header(alias="X-Service-Api-Key"),
    db: Session = Depends(get_db),
):
    """Authenticate the narrowly scoped session-migration API key.

    Service principals are also used by search and agent integrations. The
    explicit migration identity type prevents a general service key from
    acquiring owner-level migration operations by accident.
    """
    try:
        principal = service_principal_service.verify_api_key(db, x_service_api_key, identity_type="migration_key")
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return principal


def require_admin_wallet(
    request: Request,
    wallet_address: str = Depends(get_current_wallet),
) -> str:
    allowed = {address.lower() for address in get_settings().admin_wallet_addresses}
    if wallet_address.lower() not in allowed:
        audit_logger.warning(
            "admin_api_access_denied request_id=%s actor_wallet=%s method=%s path=%s",
            getattr(request.state, "request_id", ""),
            wallet_address,
            request.method,
            request.url.path,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required")
    audit_logger.info(
        "admin_api_access request_id=%s actor_wallet=%s method=%s path=%s",
        getattr(request.state, "request_id", ""),
        wallet_address,
        request.method,
        request.url.path,
    )
    return wallet_address


DBSession = Depends(get_db)
