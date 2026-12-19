from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class OkResponse(BaseModel):
    ok: bool = True


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str
    details: list[dict[str, Any]] | dict[str, Any] | None = None
