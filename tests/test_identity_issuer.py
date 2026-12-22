from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from knowledge.services.identity_issuer import (
    CachedCredentialStatus,
    IdentityIssuerResolver,
    normalize_identity_node_url,
)


def test_identity_issuer_resolver_refreshes_jwks_for_rotated_keys() -> None:
    calls = {"metadata": 0, "jwks": 0}
    jwks = {"keys": [
        {"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "kid": "key-1", "x": "a" * 43},
    ]}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-credential-issuer":
            calls["metadata"] += 1
            return httpx.Response(200, json={
                "issuer": "did:web:node.example",
                "jwks_uri": "https://node.example/.well-known/jwks.json",
                "credential_status_uri": "https://node.example/api/v2/public/identity/credentials/status",
            })
        if request.url.path == "/.well-known/jwks.json":
            calls["jwks"] += 1
            return httpx.Response(200, json=jwks)
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False)
    resolver = IdentityIssuerResolver("https://node.example", client=client)
    assert resolver.signing_key("key-1") == "a" * 43
    jwks["keys"].append({
        "kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "kid": "key-2", "x": "b" * 43,
    })
    assert resolver.signing_key("key-2") == "b" * 43
    assert calls == {"metadata": 2, "jwks": 2}
    with pytest.raises(ValueError, match="identity_issuer_endpoint_origin_mismatch"):
        resolver._endpoint_url("https://attacker.example/jwks.json")


def test_unknown_credential_status_fails_closed_after_cache_expiry() -> None:
    status = {"credential-1": "active"}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-credential-issuer":
            return httpx.Response(200, json={
                "issuer": "did:web:node.example",
                "jwks_uri": "https://node.example/.well-known/jwks.json",
                "credential_status_uri": "https://node.example/api/v2/public/identity/credentials/status",
            })
        if request.url.path == "/.well-known/jwks.json":
            return httpx.Response(200, json={"keys": [
                {"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "kid": "key-1", "x": "a" * 43},
            ]})
        if request.url.path == "/api/v2/public/identity/credentials/status":
            now = datetime.now(UTC)
            return httpx.Response(200, json={"code": 0, "data": {
                "issuer": "did:web:node.example",
                "checkedAt": now.isoformat(),
                "nextUpdateAt": (now + timedelta(minutes=5)).isoformat(),
                "statuses": dict(status),
            }})
        return httpx.Response(404)

    resolver = IdentityIssuerResolver(
        "https://node.example",
        client=httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False),
    )
    assert resolver.credential_statuses(["credential-1"], "did:web:node.example") == {"credential-1": "active"}
    resolver._statuses["credential-1"] = CachedCredentialStatus(
        status="active",
        checked_at=datetime.now(UTC),
        next_check=datetime.now(UTC) - timedelta(seconds=1),
    )
    status["credential-1"] = "unknown"
    with pytest.raises(ValueError, match="identity_credential_status_unavailable"):
        resolver.credential_statuses(["credential-1"], "did:web:node.example")


def test_identity_node_url_requires_https_outside_loopback() -> None:
    assert normalize_identity_node_url("http://localhost:8100")[0] == "http://localhost:8100"
    with pytest.raises(ValueError, match="identity_node_url_https_required"):
        normalize_identity_node_url("http://node.example")
