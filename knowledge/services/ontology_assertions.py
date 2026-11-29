from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowledge.models.ontology import (
    OntologyAssertion,
    OntologyAssertionReview,
    OntologyEvidenceReference,
    OntologyObject,
    OntologyRelationType,
    OntologyIdentifierConflict,
)
from knowledge.services.ontology import (
    OntologyConflictError,
    OntologyError,
    OntologyInvalidOperation,
    OntologyNotFound,
    OntologyService,
)
from knowledge.utils.time import utc_now


class OntologyAssertionService:
    """Owner-scoped relation vocabulary and evidence-backed assertion workflow."""

    identity_service = OntologyService()

    def create_relation_type(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        *,
        predicate_key: str,
        label: str,
        subject_type: str,
        object_type: str,
    ) -> OntologyRelationType:
        self.identity_service._require_kb(db, kb_id, wallet_address)
        normalized_key = predicate_key.strip().lower()
        normalized_label = label.strip()
        if not normalized_key or not normalized_label:
            raise OntologyInvalidOperation("predicate_key and label are required")
        relation = OntologyRelationType(
            kb_id=kb_id,
            owner_wallet_address=wallet_address,
            predicate_key=normalized_key,
            label=normalized_label,
            subject_type=subject_type,
            object_type=object_type,
            created_by=wallet_address,
        )
        db.add(relation)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise OntologyConflictError("predicate_key already exists in this knowledge base") from exc
        db.refresh(relation)
        return relation

    def list_relation_types(self, db: Session, wallet_address: str, kb_id: int) -> list[OntologyRelationType]:
        self.identity_service._require_kb(db, kb_id, wallet_address)
        return list(
            db.scalars(
                select(OntologyRelationType)
                .where(
                    OntologyRelationType.kb_id == kb_id,
                    OntologyRelationType.owner_wallet_address == wallet_address,
                )
                .order_by(OntologyRelationType.predicate_key.asc(), OntologyRelationType.id.asc())
            ).all()
        )

    def create_assertion(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        relation_type_id: str,
        *,
        subject_id: str,
        object_id: str,
        valid_from: datetime | None,
        valid_to: datetime | None,
        observed_at: datetime | None,
        confidence: float,
        evidence_id: int,
    ) -> dict:
        self.identity_service._require_kb(db, kb_id, wallet_address)
        relation = self._get_relation_type(db, wallet_address, kb_id, relation_type_id)
        evidence = self.identity_service._get_evidence(db, kb_id, wallet_address, evidence_id)
        subject = self._get_object(db, wallet_address, kb_id, subject_id)
        object_record = self._get_object(db, wallet_address, kb_id, object_id)
        if subject.object_type != relation.subject_type:
            raise OntologyInvalidOperation(
                f"subject must be a {relation.subject_type} for predicate {relation.predicate_key}"
            )
        if object_record.object_type != relation.object_type:
            raise OntologyInvalidOperation(
                f"object must be a {relation.object_type} for predicate {relation.predicate_key}"
            )
        normalized_valid_from = self._normalize_datetime(valid_from)
        normalized_valid_to = self._normalize_datetime(valid_to)
        if normalized_valid_from and normalized_valid_to and normalized_valid_to <= normalized_valid_from:
            raise OntologyInvalidOperation("valid_to must be later than valid_from")
        assertion = OntologyAssertion(
            kb_id=kb_id,
            owner_wallet_address=wallet_address,
            relation_type_id=relation.id,
            subject_id=subject.id,
            subject_type=subject.object_type,
            object_id=object_record.id,
            object_type=object_record.object_type,
            valid_from=normalized_valid_from,
            valid_to=normalized_valid_to,
            observed_at=self._normalize_datetime(observed_at) or utc_now(),
            status="candidate",
            confidence=confidence,
            evidence_id=evidence.id,
            created_by=wallet_address,
        )
        db.add(assertion)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise
        db.refresh(assertion)
        return self._serialize_assertion(db, assertion)

    def list_assertions(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        *,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        self.identity_service._require_kb(db, kb_id, wallet_address)
        query = select(OntologyAssertion).where(
            OntologyAssertion.kb_id == kb_id,
            OntologyAssertion.owner_wallet_address == wallet_address,
        )
        if status is not None:
            query = query.where(OntologyAssertion.status == status)
        rows = db.scalars(
            query.order_by(OntologyAssertion.observed_at.desc(), OntologyAssertion.id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
        return [self._serialize_assertion(db, row) for row in rows]

    def get_assertion(self, db: Session, wallet_address: str, kb_id: int, assertion_id: str) -> dict:
        self.identity_service._require_kb(db, kb_id, wallet_address)
        return self._serialize_assertion(
            db, self._get_assertion(db, wallet_address, kb_id, assertion_id)
        )

    def review_assertion(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        assertion_id: str,
        *,
        status: str,
        rationale: str,
        evidence_id: int,
    ) -> dict:
        self.identity_service._require_kb(db, kb_id, wallet_address)
        assertion = self._get_assertion(db, wallet_address, kb_id, assertion_id, lock=True)
        self.identity_service._get_evidence(db, kb_id, wallet_address, evidence_id)
        normalized_rationale = rationale.strip()
        if not normalized_rationale:
            raise OntologyInvalidOperation("review rationale is required")

        latest_review = db.scalar(
            select(OntologyAssertionReview)
            .where(
                OntologyAssertionReview.assertion_id == assertion.id,
                OntologyAssertionReview.kb_id == kb_id,
                OntologyAssertionReview.owner_wallet_address == wallet_address,
            )
            .order_by(OntologyAssertionReview.reviewed_at.desc(), OntologyAssertionReview.id.desc())
        )
        if assertion.status == status:
            if (
                latest_review is not None
                and latest_review.status == status
                and latest_review.rationale == normalized_rationale
                and latest_review.evidence_id == evidence_id
                and latest_review.reviewed_by == wallet_address
            ):
                return self._serialize_assertion(db, assertion)
            raise OntologyConflictError("assertion already has this status")

        allowed_transitions = {
            "candidate": {"accepted", "rejected", "disputed"},
            "accepted": {"disputed", "retracted"},
            "disputed": {"accepted", "rejected", "retracted"},
            "rejected": set(),
            "retracted": set(),
        }
        if status not in allowed_transitions.get(assertion.status, set()):
            raise OntologyInvalidOperation(f"cannot change assertion status from {assertion.status} to {status}")
        if status == "accepted":
            self._require_confirmed_endpoints(db, wallet_address, kb_id, assertion)

        assertion.status = status
        db.add(
            OntologyAssertionReview(
                assertion_id=assertion.id,
                kb_id=kb_id,
                owner_wallet_address=wallet_address,
                status=status,
                rationale=normalized_rationale,
                evidence_id=evidence_id,
                reviewed_by=wallet_address,
            )
        )
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
        db.refresh(assertion)
        return self._serialize_assertion(db, assertion)

    def _require_confirmed_endpoints(
        self, db: Session, wallet_address: str, kb_id: int, assertion: OntologyAssertion
    ) -> None:
        objects = list(
            db.scalars(
                select(OntologyObject)
                .where(
                    OntologyObject.kb_id == kb_id,
                    OntologyObject.owner_wallet_address == wallet_address,
                    OntologyObject.id.in_([assertion.subject_id, assertion.object_id]),
                )
                .order_by(OntologyObject.id.asc())
                .with_for_update()
            ).all()
        )
        if len(objects) != (1 if assertion.subject_id == assertion.object_id else 2):
            raise OntologyNotFound("assertion endpoint not found")
        if any(record.identity_status != "confirmed" for record in objects):
            raise OntologyInvalidOperation("assertion endpoints must have confirmed identities before acceptance")
        open_conflict = db.scalar(
            select(OntologyIdentifierConflict.id).where(
                OntologyIdentifierConflict.kb_id == kb_id,
                OntologyIdentifierConflict.owner_wallet_address == wallet_address,
                OntologyIdentifierConflict.status == "open",
                OntologyIdentifierConflict.existing_object_id.in_([assertion.subject_id, assertion.object_id]),
            )
        )
        if open_conflict is None:
            open_conflict = db.scalar(
                select(OntologyIdentifierConflict.id).where(
                    OntologyIdentifierConflict.kb_id == kb_id,
                    OntologyIdentifierConflict.owner_wallet_address == wallet_address,
                    OntologyIdentifierConflict.status == "open",
                    OntologyIdentifierConflict.claimant_object_id.in_([assertion.subject_id, assertion.object_id]),
                )
            )
        if open_conflict is not None:
            raise OntologyInvalidOperation("assertion endpoints have unresolved identity conflicts")

    def _get_relation_type(
        self, db: Session, wallet_address: str, kb_id: int, relation_type_id: str
    ) -> OntologyRelationType:
        relation = db.scalar(
            select(OntologyRelationType).where(
                OntologyRelationType.id == relation_type_id,
                OntologyRelationType.kb_id == kb_id,
                OntologyRelationType.owner_wallet_address == wallet_address,
            )
        )
        if relation is None:
            raise OntologyNotFound("ontology relation type not found")
        return relation

    def _get_assertion(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        assertion_id: str,
        *,
        lock: bool = False,
    ) -> OntologyAssertion:
        query = select(OntologyAssertion).where(
            OntologyAssertion.id == assertion_id,
            OntologyAssertion.kb_id == kb_id,
            OntologyAssertion.owner_wallet_address == wallet_address,
        )
        if lock:
            query = query.with_for_update()
        assertion = db.scalar(query)
        if assertion is None:
            raise OntologyNotFound("ontology assertion not found")
        return assertion

    def _get_object(self, db: Session, wallet_address: str, kb_id: int, object_id: str) -> OntologyObject:
        record = db.scalar(
            select(OntologyObject).where(
                OntologyObject.id == object_id,
                OntologyObject.kb_id == kb_id,
                OntologyObject.owner_wallet_address == wallet_address,
            )
        )
        if record is None:
            raise OntologyNotFound("ontology object not found")
        return record

    def _serialize_assertion(self, db: Session, assertion: OntologyAssertion) -> dict:
        relation = db.get(OntologyRelationType, assertion.relation_type_id)
        subject = db.get(OntologyObject, assertion.subject_id)
        object_record = db.get(OntologyObject, assertion.object_id)
        evidence = db.get(OntologyEvidenceReference, assertion.evidence_id)
        reviews = db.scalars(
            select(OntologyAssertionReview)
            .where(
                OntologyAssertionReview.assertion_id == assertion.id,
                OntologyAssertionReview.kb_id == assertion.kb_id,
                OntologyAssertionReview.owner_wallet_address == assertion.owner_wallet_address,
            )
            .order_by(OntologyAssertionReview.reviewed_at.asc(), OntologyAssertionReview.id.asc())
        ).all()
        if relation is None or subject is None or object_record is None or evidence is None:
            raise OntologyNotFound("ontology assertion references missing records")
        return {
            "id": assertion.id,
            "kb_id": assertion.kb_id,
            "relation_type_id": relation.id,
            "predicate_key": relation.predicate_key,
            "predicate_label": relation.label,
            "subject_id": subject.id,
            "subject_type": subject.object_type,
            "subject_label": subject.label,
            "object_id": object_record.id,
            "object_type": object_record.object_type,
            "object_label": object_record.label,
            "valid_from": assertion.valid_from,
            "valid_to": assertion.valid_to,
            "observed_at": assertion.observed_at,
            "status": assertion.status,
            "confidence": assertion.confidence,
            "evidence": {
                "id": evidence.id,
                "uri": evidence.uri,
                "source_version": evidence.source_version,
                "locator": evidence.locator,
                "checksum": evidence.checksum,
                "created_by": evidence.created_by,
                "created_at": evidence.created_at,
            },
            "created_by": assertion.created_by,
            "created_at": assertion.created_at,
            "reviews": [
                {
                    "id": review.id,
                    "status": review.status,
                    "rationale": review.rationale,
                    "evidence_id": review.evidence_id,
                    "reviewed_by": review.reviewed_by,
                    "reviewed_at": review.reviewed_at,
                }
                for review in reviews
            ],
        }

    @staticmethod
    def _normalize_datetime(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)
