from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class WarehouseCredentialCreateRequest(BaseModel):
    key_id: str
    key_secret: str
    root_path: str


class WarehouseBootstrapChallengeResponse(BaseModel):
    wallet_address: str
    challenge: str
    nonce: str | None = None
    issued_at: int | None = None
    expires_at: int | None = None


class WarehouseBootstrapInitializeRequest(BaseModel):
    mode: Literal["uploads_bundle", "app_root_write"] = "uploads_bundle"
    signature: str


class WarehouseBootstrapInitializeResponse(BaseModel):
    mode: Literal["uploads_bundle", "app_root_write"]
    mode_label: str
    wallet_address: str
    target_path: str
    write_key_id: str
    read_key_id: str | None = None
    write_credential: "WarehouseCredentialSummary"
    read_credential: "WarehouseCredentialSummary | None" = None


class WarehouseCredentialSummary(BaseModel):
    id: int
    credential_kind: Literal["read", "read_write"]
    key_id: str
    key_secret_masked: str
    root_path: str
    status: str
    last_verified_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WarehouseCredentialRevealResponse(BaseModel):
    id: int
    credential_kind: Literal["read", "read_write"]
    key_id: str
    key_secret: str


class WarehouseWriteCredentialResponse(BaseModel):
    configured: bool
    credential: WarehouseCredentialSummary | None = None


class WarehouseStatusResponse(BaseModel):
    wallet_address: str
    credentials_ready: bool = False
    read_credentials_count: int = 0
    write_credential_id: int | None = None
    write_credential_status: str | None = None
    write_root_path: str | None = None
    current_app_id: str | None = None
    current_app_root: str | None = None
    current_app_upload_dir: str | None = None
    warehouse_base_url: str | None = None
    warehouse_api_base_url: str | None = None


class WarehouseToolCredentialConnectRequest(BaseModel):
    warehouse_jwt: str = Field(min_length=1, max_length=8192)


class WarehouseToolCredentialSummary(BaseModel):
    credential_id: str
    scopes: list[str]
    path_prefixes: list[str]
    expires_at: datetime
    status: str


class WarehouseEntry(BaseModel):
    path: str
    name: str
    entry_type: Literal["file", "directory"]
    size: int = 0
    modified_at: datetime | None = None


class WarehouseBrowseResponse(BaseModel):
    wallet_address: str
    path: str
    credential_id: int | None = None
    credential_kind: str | None = None
    entries: list[WarehouseEntry]


class SourceBindingCreateRequest(BaseModel):
    source_path: str
    scope_type: Literal["auto", "file", "directory"] = "auto"
    credential_id: int | None = None
    warehouse_authorization_id: str | None = Field(default=None, min_length=8, max_length=64)


class SourceBindingUpdateRequest(BaseModel):
    enabled: bool


class SourceBindingResponse(BaseModel):
    id: int
    kb_id: int
    source_type: str
    source_path: str
    scope_type: str
    credential_id: int | None = None
    warehouse_authorization_id: str | None = None
    credential_kind: str | None = None
    credential_key_id: str | None = None
    credential_key_secret_masked: str | None = None
    credential_root_path: str | None = None
    credential_status: str | None = None
    enabled: bool
    last_imported_at: datetime | None = None
    sync_status: str | None = None
    status_reason: str | None = None
    document_count: int = 0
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


class UploadRecordRead(BaseModel):
    id: int
    warehouse_target_path: str
    file_name: str
    size: int = 0
    status: str
    created_at: datetime


class WarehousePreviewResponse(BaseModel):
    path: str
    file_name: str
    file_type: str
    size: int = 0
    modified_at: datetime | None = None
    credential_id: int
    credential_kind: str
    preview: str = ""
