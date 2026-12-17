from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class LongTermMemoryCreateRequest(BaseModel):
    kb_id: int | None = None
    category: str = "general"
    content: str
    source: str = "bot"
    score: int = 100
    memory_type: Literal["core", "episodic", "semantic", "procedural", "unclassified"] = "unclassified"
    applicability: dict = Field(default_factory=dict)


class LongTermMemoryUpdateRequest(BaseModel):
    category: Optional[str] = None
    content: Optional[str] = None
    source: Optional[str] = None
    score: Optional[int] = None
    memory_type: Literal["core", "episodic", "semantic", "procedural", "unclassified"] | None = None
    applicability: dict | None = None


class LongTermMemoryResponse(BaseModel):
    id: int
    owner_wallet_address: str
    kb_id: int | None = None
    category: str
    content: str
    source: str
    score: int
    memory_type: str = "unclassified"
    applicability_json: dict = Field(default_factory=dict)
    status: str = "active"
    updated_at: datetime | None = None
    last_recalled_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ShortTermMemoryCreateRequest(BaseModel):
    session_id: str
    memory_namespace: str | None = None
    memory_type: Literal["recent_turn", "summary", "temporary_fact", "recent_preference"]
    content: str
    ttl_or_expire_at: datetime | None = None


class ShortTermMemoryResponse(BaseModel):
    id: int
    owner_wallet_address: str
    session_id: str
    memory_namespace: str | None = None
    memory_type: str
    content: str
    ttl_or_expire_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class MemoryIngestionRequest(BaseModel):
    session_id: str
    memory_namespace: str | None = None
    kb_id: int | None = None
    query: str
    answer: str = ""
    source: str = "bot"
    trace_id: str = ""
    source_refs: list[str] = Field(default_factory=list)
    long_term_candidates: list[str] = Field(default_factory=list)
    short_term_candidates: list[str] = Field(default_factory=list)
    persist_recent_turn: bool = True


class ProjectMemoryWriteRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    event_id: str = Field(min_length=1, max_length=128)
    user_text: str = Field(min_length=1, max_length=32000)
    assistant_text: str = Field(min_length=1, max_length=64000)
    source: str = "project-memory"
    memory_type: Literal["core", "episodic", "semantic", "procedural", "unclassified"] = "unclassified"
    applicability: dict = Field(default_factory=dict)
    timestamp: datetime | None = None


class ProjectMemorySearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=8000)
    top_k: int = Field(default=6, ge=1, le=50)
    memory_types: list[Literal["core", "episodic", "semantic", "procedural", "unclassified"]] = Field(default_factory=list)
    applicability: dict = Field(default_factory=dict)


class ProjectMemorySearchHit(BaseModel):
    id: int
    content: str
    category: str
    memory_type: str
    applicability: dict
    score: float
    created_at: datetime
    updated_at: datetime


class ProjectMemorySearchResponse(BaseModel):
    kb_id: int
    query: str
    hits: list[ProjectMemorySearchHit]
    strategy: str


class ProjectMemoryWriteResponse(BaseModel):
    id: int
    kb_id: int
    status: str
    memory_type: str
    deduplicated: bool = False


class MemoryIngestionEventResponse(BaseModel):
    id: int
    owner_wallet_address: str
    session_id: str
    kb_id: int | None = None
    source: str
    status: str
    trace_id: str
    query_preview: str
    answer_preview: str
    source_refs_json: list[str]
    short_term_created: int
    long_term_created: int
    notes_json: dict
    created_at: datetime

    model_config = {"from_attributes": True}


class MemoryIngestionResponse(BaseModel):
    session_id: str
    memory_namespace: str | None = None
    trace_id: str
    source: str
    short_term_created: list[ShortTermMemoryResponse]
    long_term_created: list[LongTermMemoryResponse]
    skipped_short_term: list[str]
    skipped_long_term: list[str]
    event: MemoryIngestionEventResponse
