from __future__ import annotations

import logging
import re
import traceback
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from knowledge.schemas.common import ErrorResponse


logger = logging.getLogger(__name__)
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
ERROR_CODES = {
    400: "INVALID_ARGUMENT",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    410: "GONE",
    413: "PAYLOAD_TOO_LARGE",
    422: "INVALID_ARGUMENT",
    429: "TOO_MANY_REQUESTS",
    500: "INTERNAL_ERROR",
    502: "SERVICE_UNAVAILABLE",
    503: "SERVICE_UNAVAILABLE",
    504: "TIMEOUT",
}


def request_id_for(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        return request_id
    candidate = request.headers.get("x-request-id", "")
    request_id = candidate if REQUEST_ID_PATTERN.fullmatch(candidate) else uuid4().hex
    request.state.request_id = request_id
    return request_id


def is_versioned_api(request: Request) -> bool:
    return request.url.path.startswith("/api/v1/")


def error_response(
    request: Request,
    status_code: int,
    message: str,
    *,
    details: list[dict] | dict | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload = ErrorResponse(
        code=ERROR_CODES.get(status_code, "HTTP_ERROR"),
        message=message,
        request_id=request_id_for(request),
        details=details,
    ).model_dump(mode="json", exclude_none=True)
    return JSONResponse(status_code=status_code, content=payload, headers=headers)


def legacy_error_response(request: Request, status_code: int, detail, headers: dict[str, str] | None = None) -> JSONResponse:
    # Preserve the established wallet identity login envelope for old clients.
    if request.url.path in {"/auth/identity/login/session", "/auth/identity/login/verify"}:
        content = {"code": 1, "message": str(detail)}
    else:
        content = {"detail": detail}
    return JSONResponse(status_code=status_code, content=content, headers=headers)


async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if not is_versioned_api(request):
        return legacy_error_response(request, exc.status_code, exc.detail, exc.headers)
    if isinstance(exc.detail, str):
        message = exc.detail
        details = None
    else:
        message = "Request failed"
        details = exc.detail if isinstance(exc.detail, (dict, list)) else None
    return error_response(request, exc.status_code, message, details=details, headers=exc.headers)


async def handle_validation_exception(request: Request, exc: RequestValidationError) -> JSONResponse:
    if not is_versioned_api(request):
        return JSONResponse(status_code=422, content={"detail": exc.errors()})
    details = [
        {
            "field": ".".join(str(part) for part in item.get("loc", ())),
            "message": item.get("msg", "Invalid value"),
            "type": item.get("type", "validation_error"),
        }
        for item in exc.errors()
    ]
    return error_response(request, 422, "Request validation failed", details=details)


async def handle_unexpected_exception(request: Request, exc: Exception) -> JSONResponse:
    request_id = request_id_for(request)
    stack = "".join(traceback.format_list(traceback.extract_tb(exc.__traceback__)))
    logger.error(
        "Unhandled API exception request_id=%s exception_type=%s\n%s",
        request_id,
        type(exc).__name__,
        stack,
    )
    if is_versioned_api(request):
        return error_response(request, 500, "Internal server error")
    return legacy_error_response(request, 500, "Internal Server Error")
