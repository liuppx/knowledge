from __future__ import annotations

import hashlib
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from knowledge.models.entities import KBRelease
from knowledge.models.ontology import (
    OntologyAssertion,
    OntologyCrosswalk,
    OntologyEvidenceReference,
    OntologyExternalIdentifier,
    OntologyObject,
    OntologyRelationType,
    OntologyReleaseRecord,
)
from knowledge.services.release_management import ReleaseManagementService


class OntologyReleaseService:
    """Creates immutable ontology snapshots inside normal Knowledge releases."""

    release_management_service = ReleaseManagementService()

    @staticmethod
    def has_workspace_content(db: Session, kb_id: int) -> bool:
        confirmed_objects = db.scalar(
            select(func.count(OntologyObject.id)).where(
                OntologyObject.kb_id == kb_id,
                OntologyObject.identity_status == "confirmed",
            )
        )
        relation_types = db.scalar(
            select(func.count(OntologyRelationType.id)).where(OntologyRelationType.kb_id == kb_id)
        )
        accepted_assertions = db.scalar(
            select(func.count(OntologyAssertion.id)).where(
                OntologyAssertion.kb_id == kb_id,
                OntologyAssertion.status == "accepted",
            )
        )
        return bool(confirmed_objects or relation_types or accepted_assertions)

    @staticmethod
    def release_has_records(db: Session, kb_id: int, release_id: int) -> bool:
        record_id = db.scalar(
            select(OntologyReleaseRecord.id)
            .where(
                OntologyReleaseRecord.kb_id == kb_id,
                OntologyReleaseRecord.release_id == release_id,
            )
            .limit(1)
        )
        return record_id is not None

    def capture_workspace(self, db: Session, *, kb_id: int, release_id: int) -> int:
        objects = list(
            db.scalars(
                select(OntologyObject)
                .where(OntologyObject.kb_id == kb_id, OntologyObject.identity_status == "confirmed")
                .order_by(OntologyObject.id.asc())
            ).all()
        )
        object_ids = {record.id for record in objects}
        relation_types = list(
            db.scalars(
                select(OntologyRelationType)
                .where(OntologyRelationType.kb_id == kb_id)
                .order_by(OntologyRelationType.predicate_key.asc(), OntologyRelationType.id.asc())
            ).all()
        )
        assertions = list(
            db.scalars(
                select(OntologyAssertion)
                .where(
                    OntologyAssertion.kb_id == kb_id,
                    OntologyAssertion.status == "accepted",
                )
                .order_by(OntologyAssertion.id.asc())
            ).all()
        )
        assertions = [
            assertion
            for assertion in assertions
            if assertion.subject_id in object_ids and assertion.object_id in object_ids
        ]
        object_snapshots = self._object_snapshots(db, kb_id, objects)
        object_by_id = {record.id: record for record in objects}
        relation_by_id = {record.id: record for record in relation_types}
        evidence_ids = {assertion.evidence_id for assertion in assertions}
        evidence_by_id = {
            evidence.id: evidence
            for evidence in db.scalars(
                select(OntologyEvidenceReference).where(
                    OntologyEvidenceReference.kb_id == kb_id,
                    OntologyEvidenceReference.id.in_(evidence_ids or {-1}),
                )
            ).all()
        }

        records: list[OntologyReleaseRecord] = []
        for obj in objects:
            records.append(
                self._record(
                    release_id,
                    kb_id,
                    "object",
                    obj.id,
                    object_snapshots[obj.id],
                )
            )
        for relation in relation_types:
            records.append(
                self._record(
                    release_id,
                    kb_id,
                    "relation_type",
                    relation.id,
                    self._relation_snapshot(relation),
                    relation_key=relation.predicate_key,
                    subject_type=relation.subject_type,
                    object_type=relation.object_type,
                )
            )
        for assertion in assertions:
            relation = relation_by_id.get(assertion.relation_type_id)
            subject = object_by_id.get(assertion.subject_id)
            object_record = object_by_id.get(assertion.object_id)
            evidence = evidence_by_id.get(assertion.evidence_id)
            if relation is None or subject is None or object_record is None or evidence is None:
                continue
            snapshot = self._assertion_snapshot(assertion, relation, subject, object_record, evidence)
            records.append(
                self._record(
                    release_id,
                    kb_id,
                    "assertion",
                    assertion.id,
                    snapshot,
                    relation_key=relation.predicate_key,
                    subject_id=assertion.subject_id,
                    subject_type=assertion.subject_type,
                    object_id=assertion.object_id,
                    object_type=assertion.object_type,
                    valid_from=assertion.valid_from,
                    valid_to=assertion.valid_to,
                )
            )
        db.add_all(records)
        db.flush()
        return len(records)

    def copy_release(self, db: Session, *, kb_id: int, source_release_id: int, target_release_id: int) -> int:
        source_records = db.scalars(
            select(OntologyReleaseRecord)
            .where(
                OntologyReleaseRecord.kb_id == kb_id,
                OntologyReleaseRecord.release_id == source_release_id,
            )
            .order_by(OntologyReleaseRecord.id.asc())
        ).all()
        db.add_all(
            [
                OntologyReleaseRecord(
                    release_id=target_release_id,
                    kb_id=kb_id,
                    record_type=record.record_type,
                    record_id=record.record_id,
                    relation_key=record.relation_key,
                    subject_id=record.subject_id,
                    subject_type=record.subject_type,
                    object_id=record.object_id,
                    object_type=record.object_type,
                    valid_from=record.valid_from,
                    valid_to=record.valid_to,
                    snapshot_json=record.snapshot_json,
                    content_hash=record.content_hash,
                    created_at=record.created_at,
                )
                for record in source_records
            ]
        )
        db.flush()
        return len(source_records)

    def get_snapshot(self, db: Session, *, wallet_address: str, kb_id: int, release_id: int) -> dict:
        self.release_management_service._get_kb_or_404(db, wallet_address, kb_id)
        release = db.scalar(select(KBRelease).where(KBRelease.id == release_id, KBRelease.kb_id == kb_id))
        if release is None:
            raise LookupError("release not found")
        records = db.scalars(
            select(OntologyReleaseRecord)
            .where(
                OntologyReleaseRecord.release_id == release_id,
                OntologyReleaseRecord.kb_id == kb_id,
            )
            .order_by(OntologyReleaseRecord.record_type.asc(), OntologyReleaseRecord.record_id.asc())
        ).all()
        return {
            "kb_id": kb_id,
            "release_id": release_id,
            "release_version": release.version,
            "records": [
                {
                    "record_type": record.record_type,
                    "record_id": record.record_id,
                    "relation_key": record.relation_key,
                    "content_hash": record.content_hash,
                    "snapshot": record.snapshot_json,
                }
                for record in records
            ],
        }

    def _object_snapshots(self, db: Session, kb_id: int, objects: list[OntologyObject]) -> dict[str, dict]:
        object_ids = [record.id for record in objects]
        identifiers: dict[str, list[dict]] = {object_id: [] for object_id in object_ids}
        crosswalks: dict[str, list[dict]] = {object_id: [] for object_id in object_ids}
        if object_ids:
            identifier_rows = db.scalars(
                select(OntologyExternalIdentifier)
                .where(OntologyExternalIdentifier.kb_id == kb_id, OntologyExternalIdentifier.object_id.in_(object_ids))
                .order_by(OntologyExternalIdentifier.id.asc())
            ).all()
            for row in identifier_rows:
                identifiers[row.object_id].append(
                    {
                        "namespace": row.namespace,
                        "value": row.value,
                        "evidence_id": row.evidence_id,
                        "registered_at": self._iso(row.registered_at),
                    }
                )
            crosswalk_rows = db.scalars(
                select(OntologyCrosswalk)
                .where(OntologyCrosswalk.kb_id == kb_id, OntologyCrosswalk.object_id.in_(object_ids))
                .order_by(OntologyCrosswalk.id.asc())
            ).all()
            for row in crosswalk_rows:
                crosswalks[row.object_id].append(
                    {
                        "namespace": row.namespace,
                        "source_value": row.source_value,
                        "authority": row.authority,
                        "canonical_namespace": row.canonical_namespace,
                        "canonical_value": row.canonical_value,
                        "evidence_id": row.evidence_id,
                        "created_at": self._iso(row.created_at),
                    }
                )
        return {
            obj.id: {
                "id": obj.id,
                "object_type": obj.object_type,
                "label": obj.label,
                "identity_status": obj.identity_status,
                "identifiers": identifiers[obj.id],
                "crosswalks": crosswalks[obj.id],
                "created_at": self._iso(obj.created_at),
            }
            for obj in objects
        }

    @staticmethod
    def _relation_snapshot(relation: OntologyRelationType) -> dict:
        return {
            "id": relation.id,
            "predicate_key": relation.predicate_key,
            "label": relation.label,
            "subject_type": relation.subject_type,
            "object_type": relation.object_type,
            "created_at": OntologyReleaseService._iso(relation.created_at),
        }

    @staticmethod
    def _assertion_snapshot(assertion, relation, subject, object_record, evidence) -> dict:
        return {
            "id": assertion.id,
            "predicate": {
                "id": relation.id,
                "key": relation.predicate_key,
                "label": relation.label,
                "subject_type": relation.subject_type,
                "object_type": relation.object_type,
            },
            "subject": {
                "id": subject.id,
                "type": subject.object_type,
                "label": subject.label,
            },
            "object": {
                "id": object_record.id,
                "type": object_record.object_type,
                "label": object_record.label,
            },
            "valid_from": OntologyReleaseService._iso(assertion.valid_from),
            "valid_to": OntologyReleaseService._iso(assertion.valid_to),
            "observed_at": OntologyReleaseService._iso(assertion.observed_at),
            "status": assertion.status,
            "confidence": assertion.confidence,
            "evidence": {
                "id": evidence.id,
                "uri": evidence.uri,
                "source_version": evidence.source_version,
                "locator": evidence.locator,
                "checksum": evidence.checksum,
            },
            "created_by": assertion.created_by,
            "created_at": OntologyReleaseService._iso(assertion.created_at),
        }

    @staticmethod
    def _record(
        release_id: int,
        kb_id: int,
        record_type: str,
        record_id: str,
        snapshot: dict,
        *,
        relation_key: str | None = None,
        subject_id: str | None = None,
        subject_type: str | None = None,
        object_id: str | None = None,
        object_type: str | None = None,
        valid_from=None,
        valid_to=None,
    ) -> OntologyReleaseRecord:
        content = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return OntologyReleaseRecord(
            release_id=release_id,
            kb_id=kb_id,
            record_type=record_type,
            record_id=record_id,
            relation_key=relation_key,
            subject_id=subject_id,
            subject_type=subject_type,
            object_id=object_id,
            object_type=object_type,
            valid_from=valid_from,
            valid_to=valid_to,
            snapshot_json=snapshot,
            content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        )

    @staticmethod
    def _iso(value) -> str | None:
        return value.isoformat() if value is not None else None
