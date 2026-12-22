from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from eth_account import Account
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from knowledge.api import routes_auth
from knowledge.main import app
from knowledge.services import wallet_identity
from knowledge.services.identity_issuer import IdentityIssuerResolver
from knowledge.services.wallet_identity import IDENTITY_SCOPES, _canonical


DID = f"did:yeying:wid_{uuid4().hex}"
WALLET = Account.create().address


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _sign_json(key: Ed25519PrivateKey, value: dict) -> str:
    return _b64url(key.sign(_canonical(value).encode("utf-8")))


def _identity_bundle() -> dict:
    identity_key = Ed25519PrivateKey.generate()
    issuer_key = Ed25519PrivateKey.generate()
    identity_public = _b64url(identity_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
    issuer_public = _b64url(issuer_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
    issuer = "did:web:node.example"
    now = datetime.now(UTC)

    document_unsigned = {
        "version": 1,
        "id": DID,
        "walletIdentityId": "wid_test",
        "controllers": [{
            "controllerId": "key-1",
            "kind": "ed25519",
            "publicKey": identity_public,
            "algorithm": "Ed25519",
            "purposes": ["manage", "authentication"],
            "status": "active",
        }],
    }
    document = {
        **document_unsigned,
        "proof": {
            "type": "YeyingIdentityDocumentProofV1",
            "verificationMethod": f"{DID}#key-1",
            "purpose": "manage",
            "proofValue": _sign_json(identity_key, document_unsigned),
        },
    }

    def credential(kind: str, values: dict) -> str:
        header = _b64url(json.dumps({"alg": "EdDSA", "kid": "issuer-1"}, separators=(",", ":")).encode())
        claims = {
            "iss": issuer,
            "sub": DID,
            "jti": f"credential-{kind}",
            "nbf": int(now.timestamp()) - 5,
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "vc": {"type": ["VerifiableCredential", kind], "credentialSubject": {"id": DID, **values}},
        }
        payload = _b64url(json.dumps(claims, separators=(",", ":")).encode())
        signing_input = f"{header}.{payload}"
        signature = _b64url(issuer_key.sign(signing_input.encode("ascii")))
        return f"{signing_input}.{signature}"

    credentials = [
        credential("WalletAccountCredential", {"address": WALLET, "chainKey": "eip155:1"}),
        credential("UsernameCredential", {"username": "alice"}),
        credential("EmailCredential", {"email": "alice@example.test"}),
    ]
    jwks = {"keys": [{
        "kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig",
        "kid": "issuer-1", "x": issuer_public,
    }]}

    def presentation(audience: str, nonce: str) -> dict:
        unsigned = {
            "version": 1,
            "holder": DID,
            "audience": audience,
            "nonce": nonce,
            "issuedAt": now.isoformat(),
            "expiresAt": (now + timedelta(minutes=2)).isoformat(),
            "scopes": IDENTITY_SCOPES,
            "identityDocument": document,
            "walletProof": {"address": WALLET, "chainKey": "eip155:1"},
            "credentials": credentials,
        }
        return {
            **unsigned,
            "proof": {
                "type": "YeyingIdentityPresentationProofV1",
                "verificationMethod": f"{DID}#key-1",
                "purpose": "authentication",
                "proofValue": _sign_json(identity_key, unsigned),
            },
        }

    return {"credentials": credentials, "presentation": presentation, "issuer": issuer, "jwks": jwks}


def _configure_identity(monkeypatch, identity: dict) -> tuple[dict[str, str], dict[str, int]]:
    settings = routes_auth.passport_service.settings
    monkeypatch.setattr(settings, "identity_node_url", "https://node.example")
    monkeypatch.setattr(settings, "identity_app_id", "knowledge-test")
    monkeypatch.setattr(settings, "identity_redirect_uri", "http://testserver/api/v2/public/auth/passport/callback")
    status_map = {
        f"credential-{kind}": "active"
        for kind in ("WalletAccountCredential", "UsernameCredential", "EmailCredential")
    }
    calls = {"metadata": 0, "jwks": 0, "status": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-credential-issuer":
            calls["metadata"] += 1
            return httpx.Response(200, json={
                "issuer": identity["issuer"],
                "jwks_uri": "https://node.example/.well-known/jwks.json",
                "credential_status_uri": "https://node.example/api/v2/public/identity/credentials/status",
            })
        if request.url.path == "/.well-known/jwks.json":
            calls["jwks"] += 1
            return httpx.Response(200, json=identity["jwks"])
        if request.url.path == "/api/v2/public/identity/credentials/status":
            calls["status"] += 1
            body = json.loads(request.content)
            assert body["issuer"] == identity["issuer"]
            now = datetime.now(UTC)
            return httpx.Response(200, json={"code": 0, "data": {
                "issuer": identity["issuer"],
                "checkedAt": now.isoformat(),
                "nextUpdateAt": (now + timedelta(minutes=5)).isoformat(),
                "statuses": {credential_id: status_map.get(credential_id, "unknown") for credential_id in body["credentials"]},
            }})
        return httpx.Response(404)

    resolver = IdentityIssuerResolver(
        settings.identity_node_url,
        client=httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False),
    )
    monkeypatch.setattr(wallet_identity, "get_identity_issuer_resolver", lambda _node_url: resolver)
    return status_map, calls


def test_wallet_identity_login_verifies_from_node_and_consumes_session(monkeypatch) -> None:
    identity = _identity_bundle()
    _, issuer_calls = _configure_identity(monkeypatch, identity)

    def unexpected_node_request(*_args, **_kwargs):
        raise AssertionError("wallet identity login must not use the Node authorization-code endpoints")

    monkeypatch.setattr(routes_auth.passport_service, "_node_request", unexpected_node_request)
    with TestClient(app) as client:
        created_response = client.post("/api/v2/public/auth/identity/login/sessions")
        assert created_response.status_code == 200
        envelope = created_response.json()
        assert envelope["code"] == 0
        created = envelope["data"]
        assert created["scopes"] == IDENTITY_SCOPES
        assert created["audience"] == "http://testserver"
        assert "request_id" not in created

        result = client.post("/api/v2/public/auth/identity/login/sessions:verify", json={
            "session_id": created["session_id"],
            "presentation": identity["presentation"](created["audience"], created["nonce"]),
        })
        assert result.status_code == 200
        assert result.json()["code"] == 0
        assert result.json()["data"]["did"] == DID
        assert result.json()["data"]["wallet_address"].lower() == WALLET.lower()
        assert "access_token" in result.json()["data"]
        wallet_headers = {"Authorization": f"Bearer {result.json()['data']['access_token']}"}
        created_kb = client.post(
            "/api/v2/public/knowledge",
            headers=wallet_headers,
            json={"name": "Case-sensitive wallet identity", "description": "regression"},
        )
        assert created_kb.status_code == 200, created_kb.text
        assert created_kb.json()["name"] == "Case-sensitive wallet identity"
        refreshed = client.post(
            "/api/v2/public/auth/tokens:refresh",
            json={"refresh_token": result.json()["data"]["refresh_token"]},
        )
        assert refreshed.status_code == 200
        assert refreshed.json()["wallet_address"] == WALLET
        assert refreshed.json()["token"] == refreshed.json()["access_token"]
        refreshed_headers = {"Authorization": f"Bearer {refreshed.json()['access_token']}"}
        second_kb = client.post(
            "/api/v2/public/knowledge",
            headers=refreshed_headers,
            json={"name": "After wallet identity token refresh", "description": "regression"},
        )
        assert second_kb.status_code == 200, second_kb.text
        principal = client.post(
            "/api/v2/public/service/principals",
            headers=refreshed_headers,
            json={
                "service_id": f"identity-test-{uuid4().hex[:8]}",
                "display_name": "Identity casing regression",
                "identity_type": "api_key",
            },
        )
        assert principal.status_code == 200, principal.text
        assert principal.json()["principal"]["owner_wallet_address"] == WALLET
        listed_kbs = client.get("/api/v2/public/knowledge", headers=refreshed_headers)
        assert listed_kbs.status_code == 200
        assert [kb["id"] for kb in listed_kbs.json()] == [second_kb.json()["id"], created_kb.json()["id"]]
        assert issuer_calls == {"metadata": 1, "jwks": 1, "status": 1}

        wallet_identity.verify_credentials(identity["credentials"], DID, ["identity.email"], "https://node.example")
        assert issuer_calls == {"metadata": 1, "jwks": 1, "status": 1}

        replay = client.post("/api/v2/public/auth/identity/login/sessions:verify", json={
            "session_id": created["session_id"],
            "presentation": identity["presentation"](created["audience"], created["nonce"]),
        })
        assert replay.status_code == 400
        assert replay.json()["code"] == "INVALID_ARGUMENT"
        assert replay.json()["request_id"]


def test_wallet_identity_login_rejects_wrong_audience_before_authentication(monkeypatch) -> None:
    identity = _identity_bundle()
    _, issuer_calls = _configure_identity(monkeypatch, identity)
    with TestClient(app) as client:
        created = client.post("/api/v2/public/auth/identity/login/sessions").json()["data"]
        rejected = client.post("/api/v2/public/auth/identity/login/sessions:verify", json={
            "session_id": created["session_id"],
            "presentation": identity["presentation"]("https://attacker.example", created["nonce"]),
        })
        assert rejected.status_code == 400
        assert "CONTEXT_MISMATCH" in rejected.json()["message"]
        assert issuer_calls == {"metadata": 0, "jwks": 0, "status": 0}


def test_wallet_identity_login_rejects_invalid_presentation_proof(monkeypatch) -> None:
    identity = _identity_bundle()
    _, issuer_calls = _configure_identity(monkeypatch, identity)
    with TestClient(app) as client:
        created = client.post("/api/v2/public/auth/identity/login/sessions").json()["data"]
        presentation = identity["presentation"](created["audience"], created["nonce"])
        presentation["proof"]["proofValue"] = "invalid-proof"
        rejected = client.post("/api/v2/public/auth/identity/login/sessions:verify", json={
            "session_id": created["session_id"],
            "presentation": presentation,
        })
        assert rejected.status_code == 400
        assert rejected.json()["code"] == "INVALID_ARGUMENT"
        assert rejected.json()["message"] == "IDENTITY_PRESENTATION_PROOF_INVALID"
        assert issuer_calls == {"metadata": 0, "jwks": 0, "status": 0}


def test_wallet_identity_login_rejects_revoked_issuer_credential(monkeypatch) -> None:
    identity = _identity_bundle()
    statuses, _ = _configure_identity(monkeypatch, identity)
    statuses["credential-EmailCredential"] = "revoked"
    with TestClient(app) as client:
        created = client.post("/api/v2/public/auth/identity/login/sessions").json()["data"]
        rejected = client.post("/api/v2/public/auth/identity/login/sessions:verify", json={
            "session_id": created["session_id"],
            "presentation": identity["presentation"](created["audience"], created["nonce"]),
        })
        assert rejected.status_code == 400
        assert rejected.json()["message"] == "identity_credential_revoked"
