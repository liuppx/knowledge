from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.models.entities import RetrievalLog
from knowledge.models.ontology import OntologyReleaseRecord
from knowledge.schemas.ontology import OntologyAssertionQuery
from knowledge.services.service_grants import ServiceGrantService
from knowledge.services.service_principals import ServicePrincipalService
from knowledge.utils.time import utc_now


class OntologyQueryService:
    """Structured read access to published ontology snapshots through service grants."""

    def __init__(
        self,
        principal_service: ServicePrincipalService | None = None,
        grant_service: ServiceGrantService | None = None,
    ) -> None:
        self.principal_service = principal_service or ServicePrincipalService()
        self.grant_service = grant_service or ServiceGrantService(principal_service=self.principal_service)

    def query(self, db: Session, *, service_api_key: str, filters: OntologyAssertionQuery) -> dict:
        principal = self.principal_service.verify_api_key(db, service_api_key)
        grants = self.grant_service.list_grants_for_principal(db, principal.id)
        grant = next((item for item in grants if item.kb_id == filters.kb_id), None)
        if grant is None:
            raise LookupError("service grant not found for knowledge base")
        release = self.grant_service.resolve_release_for_grant(db, grant)
        valid_at = self._normalize_datetime(filters.valid_at) or utc_now()

        statement = select(OntologyReleaseRecord).where(
            OntologyReleaseRecord.kb_id == filters.kb_id,
            OntologyReleaseRecord.release_id == release.id,
            OntologyReleaseRecord.record_type == "assertion",
        )
        if filters.predicate_key is not None:
            statement = statement.where(OntologyReleaseRecord.relation_key == filters.predicate_key)
        if filters.subject_id is not None:
            statement = statement.where(OntologyReleaseRecord.subject_id == filters.subject_id)
        if filters.subject_type is not None:
            statement = statement.where(OntologyReleaseRecord.subject_type == filters.subject_type)
        if filters.object_id is not None:
            statement = statement.where(OntologyReleaseRecord.object_id == filters.object_id)
        if filters.object_type is not None:
            statement = statement.where(OntologyReleaseRecord.object_type == filters.object_type)
        statement = statement.where(
            (OntologyReleaseRecord.valid_from.is_(None)) | (OntologyReleaseRecord.valid_from <= valid_at),
            (OntologyReleaseRecord.valid_to.is_(None)) | (OntologyReleaseRecord.valid_to > valid_at),
        )
        rows = db.scalars(
            statement.order_by(
                OntologyReleaseRecord.relation_key.asc(),
                OntologyReleaseRecord.subject_id.asc(),
                OntologyReleaseRecord.object_id.asc(),
                OntologyReleaseRecord.record_id.asc(),
            ).limit(filters.limit)
        ).all()
        assertions = [row.snapshot_json for row in rows]
        query_parameters = {
            "kb_id": filters.kb_id,
            "predicate_key": filters.predicate_key,
            "subject_id": filters.subject_id,
            "subject_type": filters.subject_type,
            "object_id": filters.object_id,
            "object_type": filters.object_type,
            "valid_at": valid_at.isoformat(),
            "limit": filters.limit,
        }
        grant.last_used_at = utc_now()
        db.add(
            RetrievalLog(
                owner_wallet_address=grant.owner_wallet_address,
                kb_id=filters.kb_id,
                service_grant_id=grant.id,
                service_principal_id=principal.id,
                query=json.dumps(query_parameters, ensure_ascii=False, sort_keys=True),
                query_mode="ontology",
                release_id=release.id,
                result_summary_json={
                    "hit_count": len(assertions),
                    "result_kinds": ["ontology_assertion"] * len(assertions),
                    "assertion_ids": [item["id"] for item in assertions],
                },
                trace_json={
                    "mode": "ontology_structured",
                    "release_selection_mode": grant.release_selection_mode,
                    "filters": query_parameters,
                    "assertion_ids": [item["id"] for item in assertions],
                },
            )
        )
        db.commit()
        return {
            "kb_id": filters.kb_id,
            "release_id": release.id,
            "release_version": release.version,
            "valid_at": valid_at,
            "grant_id": grant.id,
            "assertions": assertions,
        }

    @staticmethod
    def _normalize_datetime(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)
