from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class WarehouseEntry(BaseModel):
    path: str
    name: str
    entry_type: Literal["file", "directory"]
    size: int = 0
    modified_at: datetime | None = None


class WarehouseBrowseResponse(BaseModel):
    wallet_address: str
    path: str
    entries: list[WarehouseEntry]


class SourceBindingCreateRequest(BaseModel):
    source_path: str
    scope_type: Literal["auto", "file", "directory"] = "auto"
    warehouse_authorization_id: str = Field(min_length=8, max_length=64)

    model_config = {"extra": "forbid"}


class SourceBindingUpdateRequest(BaseModel):
    enabled: bool


class SourceBindingResponse(BaseModel):
    id: int
    kb_id: int
    source_type: str
    source_path: str
    scope_type: str
    warehouse_authorization_id: str | None = None
    enabled: bool
    last_imported_at: datetime | None = None
    sync_status: str | None = None
    status_reason: str | None = None
    document_count: int = 0
    searchable_document_count: int = 0
    chunk_count: int = 0
    last_document_indexed_at: datetime | None = None
    latest_task_id: int | None = None
    latest_task_status: str | None = None
    latest_task_finished_at: datetime | None = None
    active_task_count: int = 0

    model_config = {"from_attributes": True}


class WarehouseAuthorizationCreateRequest(BaseModel):
    scopes: list[Literal["asset:read", "asset:write"]] = Field(min_length=1, max_length=2)
    expires_in: Literal[86400, 604800, 2592000] = 2592000


class WarehouseAuthorizationCompleteRequest(BaseModel):
    state: str = Field(min_length=22, max_length=128)
    authorization_code: str | None = Field(default=None, min_length=1, max_length=512)
    error: str | None = Field(default=None, max_length=64)


class WarehouseAuthorizationCreateResponse(BaseModel):
    id: str
    status: str
    requested_scopes: list[str]
    authorization_url: str
    expires_at: datetime
    max_expires_at: datetime


class WarehouseAuthorizationRead(BaseModel):
    id: str
    knowledge_base_id: int
    status: str
    requested_scopes: list[str]
    scopes: list[str]
    path_prefixes: list[str]
    warehouse_authorization_id: str | None = None
    warehouse_credential_id: str | None = None
    request_expires_at: datetime
    expires_at: datetime | None = None
    created_at: datetime


class WarehouseAuthorizationListResponse(BaseModel):
    items: list[WarehouseAuthorizationRead]
    next_page_token: str | None = None


class WarehouseAuthorizationCompleteResponse(BaseModel):
    id: str
    knowledge_base_id: int
    status: str
    scopes: list[str] = Field(default_factory=list)
    path_prefixes: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None


class UploadResponse(BaseModel):
    warehouse_path: str
    file_name: str
    size: int
    uploaded_at: datetime
    can_import: bool = True


class WarehousePreviewResponse(BaseModel):
    path: str
    file_name: str
    file_type: str
    size: int = 0
    modified_at: datetime | None = None
    preview: str = ""
