from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi.testclient import TestClient
import pytest

from knowledge.api import routes_ontology
from knowledge.db.session import SessionLocal
from knowledge.main import app
from knowledge.models.entities import RetrievalLog


@pytest.fixture(autouse=True)
def enable_ontology_endpoints(monkeypatch):
    monkeypatch.setattr(routes_ontology.settings, "ontology_identity_enabled", True)


def _login(client: TestClient, account) -> dict[str, str]:
    challenge = client.post("/api/v2/public/auth:challenge", json={"wallet_address": account.address})
    challenge.raise_for_status()
    signed = Account.sign_message(encode_defunct(text=challenge.json()["message"]), account.key)
    response = client.post(
        "/api/v2/public/auth:verify",
        json={"wallet_address": account.address, "signature": signed.signature.hex()},
    )
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _evidence(client: TestClient, headers: dict[str, str], kb_id: int, suffix: str) -> dict:
    response = client.post(
        f"/api/v2/public/knowledge/{kb_id}/ontology/evidence",
        headers=headers,
        json={
            "uri": f"https://example.test/contracts/{suffix}",
            "source_version": "2026-11",
            "locator": "section 2.1",
            "checksum": f"sha256:{suffix}",
        },
    )
    response.raise_for_status()
    return response.json()


def _confirmed_object(
    client: TestClient,
    headers: dict[str, str],
    kb_id: int,
    evidence: dict,
    *,
    object_type: str,
    label: str,
    identifier: str,
) -> dict:
    created = client.post(
        f"/api/v2/public/knowledge/{kb_id}/ontology/objects",
        headers=headers,
        json={"object_type": object_type, "label": label, "evidence_id": evidence["id"]},
    )
    created.raise_for_status()
    record = created.json()
    identifier_response = client.post(
        f"/api/v2/public/knowledge/{kb_id}/ontology/objects/{record['id']}/identifiers",
        headers=headers,
        json={"namespace": "registry:test", "value": identifier, "evidence_id": evidence["id"]},
    )
    identifier_response.raise_for_status()
    crosswalk = client.post(
        f"/api/v2/public/knowledge/{kb_id}/ontology/objects/{record['id']}/crosswalks",
        headers=headers,
        json={
            "namespace": "registry:test",
            "source_value": identifier,
            "authority": "Test Authority",
            "canonical_namespace": "registry:test",
            "canonical_value": identifier,
            "evidence_id": evidence["id"],
        },
    )
    crosswalk.raise_for_status()
    record_response = client.get(f"/api/v2/public/knowledge/{kb_id}/ontology/objects/{record['id']}", headers=headers)
    record_response.raise_for_status()
    return record_response.json()


def test_assertions_are_typed_reviewed_released_and_grant_scoped():
    account = Account.create()
    with TestClient(app) as client:
        headers = _login(client, account)
        kb = client.post("/api/v2/public/knowledge", headers=headers, json={"name": "Contract ontology"})
        kb.raise_for_status()
        kb_id = kb.json()["id"]
        evidence = _evidence(client, headers, kb_id, "contract-v1")
        review_evidence = _evidence(client, headers, kb_id, "review-v1")
        contract = _confirmed_object(
            client,
            headers,
            kb_id,
            evidence,
            object_type="contract",
            label="Supply Agreement",
            identifier="contract-100",
        )
        product = _confirmed_object(
            client,
            headers,
            kb_id,
            evidence,
            object_type="product",
            label="Widget A",
            identifier="product-100",
        )

        relation_response = client.post(
            f"/api/v2/public/knowledge/{kb_id}/ontology/relations",
            headers=headers,
            json={
                "predicate_key": "applies_to",
                "label": "适用于",
                "subject_type": "contract",
                "object_type": "product",
            },
        )
        assert relation_response.status_code == 201
        relation = relation_response.json()

        invalid_type = client.post(
            f"/api/v2/public/knowledge/{kb_id}/ontology/relations/{relation['id']}/assertions",
            headers=headers,
            json={
                "subject_id": product["id"],
                "object_id": contract["id"],
                "evidence_id": evidence["id"],
            },
        )
        assert invalid_type.status_code == 422

        valid_from = datetime.now(timezone.utc) - timedelta(days=1)
        valid_to = datetime.now(timezone.utc) + timedelta(days=10)
        assertion_response = client.post(
            f"/api/v2/public/knowledge/{kb_id}/ontology/relations/{relation['id']}/assertions",
            headers=headers,
            json={
                "subject_id": contract["id"],
                "object_id": product["id"],
                "valid_from": valid_from.isoformat(),
                "valid_to": valid_to.isoformat(),
                "confidence": 0.92,
                "evidence_id": evidence["id"],
            },
        )
        assert assertion_response.status_code == 201, assertion_response.text
        assertion = assertion_response.json()
        assert assertion["status"] == "candidate"
        assert assertion["predicate_key"] == "applies_to"

        accepted = client.post(
            f"/api/v2/public/knowledge/{kb_id}/ontology/assertions/{assertion['id']}/reviews",
            headers=headers,
            json={
                "status": "accepted",
                "rationale": "The signed agreement identifies the covered product.",
                "evidence_id": review_evidence["id"],
            },
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["status"] == "accepted"
        assert accepted.json()["reviews"][0]["reviewed_by"] == account.address.lower()

        published = client.post(
            f"/api/v2/public/knowledge/{kb_id}/releases",
            headers=headers,
            json={"version": "ontology-1", "release_note": "Initial ontology snapshot"},
        )
        assert published.status_code == 200, published.text
        release_id = published.json()["release"]["id"]
        snapshot = client.get(
            f"/api/v2/public/knowledge/{kb_id}/ontology/releases/{release_id}", headers=headers
        )
        assert snapshot.status_code == 200
        records = snapshot.json()["records"]
        assert {record["record_type"] for record in records} == {"object", "relation_type", "assertion"}
        release_assertion = next(record for record in records if record["record_type"] == "assertion")
        assert release_assertion["snapshot"]["status"] == "accepted"

        principal_response = client.post(
            "/api/v2/public/service/principals",
            headers=headers,
            json={"service_id": f"ontology-test-{uuid4().hex[:8]}", "display_name": "Ontology consumer"},
        )
        principal_response.raise_for_status()
        principal_id = principal_response.json()["principal"]["id"]
        api_key = principal_response.json()["api_key"]
        grant = client.post(
            f"/api/v2/public/knowledge/{kb_id}/grants",
            headers=headers,
            json={"service_principal_id": principal_id, "release_selection_mode": "latest_published"},
        )
        grant.raise_for_status()

        query_response = client.post(
            "/api/v2/internal/ontology/query",
            headers={"X-Service-Api-Key": api_key},
            json={
                "kb_id": kb_id,
                "predicate_key": "applies_to",
                "subject_type": "contract",
                "object_type": "product",
                "valid_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        assert query_response.status_code == 200, query_response.text
        assert query_response.json()["release_id"] == release_id
        assert len(query_response.json()["assertions"]) == 1
        assert query_response.json()["assertions"][0]["id"] == assertion["id"]

        outside_interval = client.post(
            "/api/v2/internal/ontology/query",
            headers={"X-Service-Api-Key": api_key},
            json={"kb_id": kb_id, "predicate_key": "applies_to", "valid_at": valid_to.isoformat()},
        )
        assert outside_interval.status_code == 200
        assert outside_interval.json()["assertions"] == []

        disputed = client.post(
            f"/api/v2/public/knowledge/{kb_id}/ontology/assertions/{assertion['id']}/reviews",
            headers=headers,
            json={
                "status": "disputed",
                "rationale": "A later amendment may narrow the product scope.",
                "evidence_id": review_evidence["id"],
            },
        )
        disputed.raise_for_status()
        second_release = client.post(
            f"/api/v2/public/knowledge/{kb_id}/releases",
            headers=headers,
            json={"version": "ontology-2", "release_note": "Disputed assertion removed from service view"},
        )
        second_release.raise_for_status()
        latest_query = client.post(
            "/api/v2/internal/ontology/query",
            headers={"X-Service-Api-Key": api_key},
            json={"kb_id": kb_id, "predicate_key": "applies_to"},
        )
        latest_query.raise_for_status()
        assert latest_query.json()["assertions"] == []

        rollback = client.post(
            f"/api/v2/public/knowledge/{kb_id}/releases/{release_id}:rollback",
            headers=headers,
            json={"version": "ontology-rollback", "release_note": "Restore reviewed snapshot"},
        )
        assert rollback.status_code == 200, rollback.text
        restored_query = client.post(
            "/api/v2/internal/ontology/query",
            headers={"X-Service-Api-Key": api_key},
            json={"kb_id": kb_id, "predicate_key": "applies_to"},
        )
        restored_query.raise_for_status()
        assert len(restored_query.json()["assertions"]) == 1

        with SessionLocal() as db:
            logs = db.query(RetrievalLog).filter_by(kb_id=kb_id, query_mode="ontology").all()
            assert len(logs) == 4
            assert all(log.release_id is not None for log in logs)

        deleted_kb = client.delete(f"/api/v2/public/knowledge/{kb_id}", headers=headers)
        assert deleted_kb.status_code == 200, deleted_kb.text
