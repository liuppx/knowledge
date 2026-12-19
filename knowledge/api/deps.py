from __future__ import annotations

import logging

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from knowledge.db.session import get_db
from knowledge.core.settings import get_settings
from knowledge.services.auth import AuthService


bearer_scheme = HTTPBearer(auto_error=False)
auth_service = AuthService()
audit_logger = logging.getLogger("uvicorn.error")


def get_current_wallet(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = auth_service.parse_token(credentials.credentials, expected_type="access")
        return str(payload["wallet_address"]).lower()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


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
