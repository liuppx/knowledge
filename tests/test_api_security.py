from __future__ import annotations

from fastapi.testclient import TestClient

from knowledge.api.rate_limit import rate_limiter
from knowledge.core.settings import get_settings
from knowledge.main import app, audit_logger


def test_versioned_validation_errors_include_stable_code_and_request_id(monkeypatch) -> None:
    audit_messages: list[str] = []
    monkeypatch.setattr(audit_logger, "info", lambda message, *args: audit_messages.append(message % args))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/public/auth/identity/login/sessions:verify",
            json={},
            headers={"X-Request-ID": "test-request-123"},
        )

    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_ARGUMENT"
    assert response.json()["request_id"] == "test-request-123"
    assert response.headers["X-Request-ID"] == "test-request-123"
    assert response.headers["X-RateLimit-Limit"]
    assert response.headers["X-RateLimit-Remaining"]
    assert response.json()["details"]
    assert any("public_api_access" in message and "test-request-123" in message for message in audit_messages)


def test_public_auth_endpoints_are_rate_limited_with_standard_error(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "auth_api_rate_limit_per_minute", 1)
    rate_limiter.clear()

    with TestClient(app) as client:
        first = client.post("/api/v1/public/auth/identity/login/sessions:verify", json={})
        second = client.post("/api/v1/public/auth/identity/login/sessions:verify", json={})

    assert first.status_code == 422
    assert second.status_code == 429
    assert second.json()["code"] == "TOO_MANY_REQUESTS"
    assert second.json()["request_id"]
    assert second.headers["Retry-After"]
    assert second.headers["X-RateLimit-Limit"] == "1"
