from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


IdentityStatusValue = Literal["candidate", "confirmed", "ambiguous", "insufficient_evidence"]
ReviewStatusValue = Literal["candidate", "ambiguous", "insufficient_evidence"]
ObjectTypeValue = Literal["contract", "product", "organization"]
AssertionStatusValue = Literal["candidate", "accepted", "rejected", "disputed", "retracted"]
AssertionReviewStatusValue = Literal["accepted", "rejected", "disputed", "retracted"]


class OntologyEvidenceCreate(BaseModel):
    uri: str = Field(min_length=1, max_length=2048)
    source_version: str = Field(min_length=1, max_length=255)
    locator: str = ""
    checksum: str = Field(default="", max_length=128)


class OntologyEvidenceRead(OntologyEvidenceCreate):
    id: int
    created_by: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyObjectCreate(BaseModel):
    object_type: ObjectTypeValue
    label: str = Field(min_length=1, max_length=512)
    evidence_id: int = Field(gt=0)


class OntologyIdentifierCreate(BaseModel):
    namespace: str = Field(min_length=1, max_length=255)
    value: str = Field(min_length=1, max_length=1024)
    evidence_id: int = Field(gt=0)


class OntologyReviewCreate(BaseModel):
    status: ReviewStatusValue
    rationale: str = Field(min_length=1)
    evidence_id: int = Field(gt=0)


class OntologyCrosswalkCreate(BaseModel):
    namespace: str = Field(min_length=1, max_length=255)
    source_value: str = Field(min_length=1, max_length=1024)
    authority: str = Field(min_length=1, max_length=255)
    canonical_namespace: str = Field(min_length=1, max_length=255)
    canonical_value: str = Field(min_length=1, max_length=1024)
    evidence_id: int = Field(gt=0)


class OntologyConflictReportCreate(BaseModel):
    namespace: str = Field(min_length=1, max_length=255)
    value: str = Field(min_length=1, max_length=1024)
    evidence_id: int = Field(gt=0)


class OntologyConflictAdjudicate(BaseModel):
    decision: Literal["claim_rejected"] = "claim_rejected"
    rationale: str = Field(min_length=1)
    evidence_id: int = Field(gt=0)


class OntologyIdentifierRead(BaseModel):
    id: int
    object_id: str
    namespace: str
    value: str
    evidence_id: int
    registered_by: str
    registered_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyReviewRead(BaseModel):
    id: int
    status: IdentityStatusValue
    rationale: str
    evidence_id: int
    reviewed_by: str
    reviewed_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyCrosswalkRead(BaseModel):
    id: int
    namespace: str
    source_value: str
    authority: str
    canonical_namespace: str
    canonical_value: str
    evidence_id: int
    created_by: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyObjectRead(BaseModel):
    id: str
    kb_id: int
    object_type: ObjectTypeValue
    label: str
    identity_status: IdentityStatusValue
    created_by: str
    created_at: datetime
    updated_at: datetime
    identifiers: list[OntologyIdentifierRead] = Field(default_factory=list)
    reviews: list[OntologyReviewRead] = Field(default_factory=list)
    crosswalks: list[OntologyCrosswalkRead] = Field(default_factory=list)


class OntologyRelationTypeCreate(BaseModel):
    predicate_key: str = Field(min_length=2, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=255)
    subject_type: ObjectTypeValue
    object_type: ObjectTypeValue


class OntologyRelationTypeRead(BaseModel):
    id: str
    kb_id: int
    predicate_key: str
    label: str
    subject_type: ObjectTypeValue
    object_type: ObjectTypeValue
    created_by: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyAssertionCreate(BaseModel):
    subject_id: str = Field(min_length=1, max_length=36)
    object_id: str = Field(min_length=1, max_length=36)
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    observed_at: datetime | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    evidence_id: int = Field(gt=0)


class OntologyAssertionReviewCreate(BaseModel):
    status: AssertionReviewStatusValue
    rationale: str = Field(min_length=1)
    evidence_id: int = Field(gt=0)


class OntologyAssertionReviewRead(BaseModel):
    id: int
    status: AssertionReviewStatusValue
    rationale: str
    evidence_id: int
    reviewed_by: str
    reviewed_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyAssertionRead(BaseModel):
    id: str
    kb_id: int
    relation_type_id: str
    predicate_key: str
    predicate_label: str
    subject_id: str
    subject_type: ObjectTypeValue
    subject_label: str
    object_id: str
    object_type: ObjectTypeValue
    object_label: str
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    observed_at: datetime
    status: AssertionStatusValue
    confidence: float
    evidence: OntologyEvidenceRead
    created_by: str
    created_at: datetime
    reviews: list[OntologyAssertionReviewRead] = Field(default_factory=list)


class OntologyAssertionQuery(BaseModel):
    kb_id: int
    predicate_key: str | None = Field(default=None, max_length=128)
    subject_id: str | None = Field(default=None, max_length=36)
    subject_type: ObjectTypeValue | None = None
    object_id: str | None = Field(default=None, max_length=36)
    object_type: ObjectTypeValue | None = None
    valid_at: datetime | None = None
    limit: int = Field(default=50, ge=1, le=100)


class OntologyQueryResponse(BaseModel):
    kb_id: int
    release_id: int
    release_version: str
    valid_at: datetime
    grant_id: int
    assertions: list[dict] = Field(default_factory=list)


class OntologyReleaseRecordRead(BaseModel):
    record_type: Literal["object", "relation_type", "assertion"]
    record_id: str
    relation_key: str | None = None
    content_hash: str
    snapshot: dict


class OntologyReleaseSnapshotRead(BaseModel):
    kb_id: int
    release_id: int
    release_version: str
    records: list[OntologyReleaseRecordRead] = Field(default_factory=list)


class OntologyConflictResolutionRead(BaseModel):
    decision: Literal["claim_rejected"]
    rationale: str
    evidence_id: int
    adjudicated_by: str
    adjudicated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyConflictReportRead(BaseModel):
    id: int
    evidence_id: int
    reported_by: str
    reported_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OntologyConflictRead(BaseModel):
    id: str
    kb_id: int
    existing_object_id: str
    claimant_object_id: str
    namespace: str
    value: str
    status: Literal["open", "claim_rejected"]
    reported_at: datetime
    reports: list[OntologyConflictReportRead] = Field(default_factory=list)
    resolution: OntologyConflictResolutionRead | None = None
