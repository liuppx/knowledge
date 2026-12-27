from __future__ import annotations

import base64
import json
import secrets
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from knowledge.api.routes_warehouse import create_binding
from knowledge.core.settings import Settings
from knowledge.db.session import SessionLocal
from knowledge.models import (
    KnowledgeBase,
    SourceBinding,
    WalletUser,
)
from knowledge.schemas.warehouse import SourceBindingCreateRequest
from knowledge.services.source_registry import SourceRegistryService
from knowledge.services.warehouse_access import WarehouseAccessService
from knowledge.services.warehouse_authorizations import (
    WarehouseAuthorizationError,
    WarehouseAuthorizationService,
)
from knowledge.services.warehouse_scope import (
    authorized_path_root,
    normalize_authorized_path,
)
from knowledge.utils.time import utc_now


def _settings() -> Settings:
    return Settings(
        warehouse_base_url="https://warehouse.example/",
        identity_app_id="knowledge-test",
        token_encryption_secret=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    )


def _create_owner_and_kb(db, wallet: str) -> int:
    db.add(WalletUser(wallet_address=wallet))
    db.flush()
    kb = KnowledgeBase(owner_wallet_address=wallet, name="authorization test", retrieval_config={})
    db.add(kb)
    db.commit()
    return kb.id


def test_authorization_create_exchange_replay_and_path_scoped_asset_access():
    wallet = "0xABcd" + uuid4().hex + "Ef01"
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.url.host == "warehouse.example"
        if request.url.path.endswith("/clients/authorizations/war_warehouse_test:revoke"):
            assert request.headers["Authorization"] == "Bearer wts_sensitive_once"
            if sum(req.url.path.endswith(":revoke") for req in calls) == 1:
                return httpx.Response(503, json={"code": "SERVICE_UNAVAILABLE"})
            return httpx.Response(200, json={"id": "war_warehouse_test", "status": "revoked"})
        assert "Authorization" not in request.headers
        assert json.loads(request.content)["appId"] == "knowledge-test"
        assert json.loads(request.content)["redirectUri"] == "https://knowledge.example/warehouse/authorize/callback"
        if request.url.path.endswith("/integrations/authorizations"):
            body = json.loads(request.content)
            assert request.headers["Idempotency-Key"]
            return httpx.Response(
                201,
                json={
                    "id": "war_warehouse_test",
                    "requestId": "wri_test_request",
                    "authorizationUrl": "https://warehouse.example/authorize?requestid=wri_test_request",
                    "expiresAt": (utc_now() + timedelta(minutes=10)).isoformat() + "Z",
                    "maxExpiresAt": (utc_now() + timedelta(days=30)).isoformat() + "Z",
                },
            )
        if request.url.path.endswith("/integrations/codes:exchange"):
            body = json.loads(request.content)
            assert body["code"] == "wac_once"
            return httpx.Response(
                200,
                json={
                    "authorizationId": "war_warehouse_test",
                    "credentialId": "wt_warehouse_test",
                    "secret": "wts_sensitive_once",
                    "scopes": ["asset:read"],
                    "pathPrefixes": ["/personal/research", "/personal/archive", "/apps/chat/docs", "/services/reports"],
                    "expiresAt": (utc_now() + timedelta(days=30)).isoformat() + "Z",
                },
            )
        raise AssertionError(f"unexpected Warehouse request {request.method} {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(respond))
    settings = _settings()
    service = WarehouseAuthorizationService(settings=settings, client=http)
    with SessionLocal() as db:
        kb_id = _create_owner_and_kb(db, wallet)
        item = service.create(
            db,
            wallet_address=wallet,
            kb_id=kb_id,
            scopes=["asset:read"],
            expires_in=2592000,
            idempotency_key="create-request-0001",
            request_id="request-create-0001",
            public_origin="https://knowledge.example",
        )
        create_body = json.loads(calls[0].content)
        state = create_body["state"]
        assert item.authorization_url.endswith("wri_test_request")
        assert item.encrypted_code_verifier != ""
        assert item.state_hash != state

        active = service.complete(
            db,
            wallet_address=wallet,
            state=state,
            authorization_code="wac_once",
            error=None,
            idempotency_key="complete-request-0001",
            request_id="request-complete-0001",
            public_origin="https://knowledge.example",
        )
        assert active.status == "active"
        assert active.encrypted_secret != "wts_sensitive_once"
        assert service.secret(active) == "wts_sensitive_once"
        replay = service.complete(
            db,
            wallet_address=wallet,
            state=state,
            authorization_code="wac_once",
            error=None,
            idempotency_key="complete-request-0001",
            request_id="request-complete-0002",
            public_origin="https://knowledge.example",
        )
        assert replay.id == active.id
        assert len([request for request in calls if request.url.path.endswith("codes:exchange")]) == 1

        binding = SourceBinding(kb_id=kb_id, source_path="/personal/research", scope_type="directory", warehouse_authorization_id=active.id)
        db.add(binding)
        db.commit()
        access_service = WarehouseAccessService(settings=settings)
        access = access_service.resolve_path_read_access(db, wallet, kb_id, "/personal/research/notes.md")
        context = access_service.asset_context(wallet, access)
        assert access.authorization_record is not None
        assert access.authorization_record.id == active.id
        assert context.credential_root == "/personal/research"
        second_binding = SourceBinding(kb_id=kb_id, source_path="/personal/archive", scope_type="directory", warehouse_authorization_id=active.id)
        db.add(second_binding)
        db.commit()
        second_access = access_service.resolve_path_read_access(db, wallet, kb_id, "/personal/archive/notes.md")
        second_context = access_service.asset_context(wallet, second_access)
        assert second_context.credential_root == "/personal/archive"
        with pytest.raises(ValueError, match="outside the Warehouse authorization scope"):
            access_service.resolve_path_read_access(db, wallet, kb_id, "/personal/private/notes.md")

        app_binding = create_binding(
            kb_id, SourceBindingCreateRequest(source_path="/apps/chat/docs/", warehouse_authorization_id=active.id),
            wallet_address=wallet, db=db,
        )
        assert app_binding.scope_type == "directory"
        assert app_binding.warehouse_authorization_id == active.id
        registry = SourceRegistryService()
        source = registry.create_source(
            db, wallet, kb_id, "warehouse", "/services/reports", "directory", True, "mark_missing", active.id,
        )
        for root in (app_binding.source_path, source.source_path):
            access = access_service.resolve_path_read_access(db, wallet, kb_id, root + "/notes.md")
            context = access_service.asset_context(wallet, access)
            assert context.credential_root == root
            assert not hasattr(context, "fallback_authorization")
            with pytest.raises(ValueError):
                access_service.resolve_path_read_access(db, wallet, kb_id, root + "-other/notes.md")
            with pytest.raises(ValueError):
                access_service.resolve_authorization_access(db, wallet, kb_id + 1, active.id, root)
            with pytest.raises(ValueError):
                access_service.resolve_authorization_access(db, "other-wallet", kb_id, active.id, root)
        with pytest.raises(HTTPException) as denied:
            create_binding(
                kb_id, SourceBindingCreateRequest(source_path="/apps/chat/docs2", warehouse_authorization_id=active.id),
                wallet_address=wallet, db=db,
            )
        assert denied.value.status_code == 403
        with pytest.raises(ValueError, match="outside"):
            registry.create_source(db, wallet, kb_id, "warehouse", "/services/reports2", "directory", True, "mark_missing", active.id)
        with pytest.raises(WarehouseAuthorizationError):
            service.revoke(db, wallet, kb_id, active.id, "revoke-1")
        assert active.status == "revocation_pending" and active.encrypted_secret
        with pytest.raises(WarehouseAuthorizationError):
            service.secret(active)
        revoked = service.revoke(db, wallet, kb_id, active.id, "revoke-2")
        assert revoked.status == "revoked" and not revoked.encrypted_secret
        for root in (app_binding.source_path, source.source_path):
            with pytest.raises(ValueError, match="not active"):
                access_service.resolve_path_read_access(db, wallet, kb_id, root + "/notes.md")

        db.delete(source)
        db.delete(db.get(SourceBinding, app_binding.id))
        db.delete(binding)
        db.delete(second_binding)
        db.delete(active)
        db.delete(db.get(KnowledgeBase, kb_id))
        db.delete(db.get(WalletUser, wallet))
        db.commit()
    http.close()


def test_authorization_completion_rejects_replay_with_different_idempotency_key():
    wallet = "0xABcd" + uuid4().hex + "Ef01"
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/integrations/authorizations"):
            return httpx.Response(
                201,
                json={
                    "id": "war_denied_test",
                    "requestId": "wri_denied_test",
                    "authorizationUrl": "https://warehouse.example/authorize?requestid=wri_denied_test",
                    "expiresAt": (utc_now() + timedelta(minutes=10)).isoformat() + "Z",
                    "maxExpiresAt": (utc_now() + timedelta(days=1)).isoformat() + "Z",
                },
            )
        raise AssertionError("denied flow must not exchange a code")

    client = httpx.Client(transport=httpx.MockTransport(respond))
    service = WarehouseAuthorizationService(settings=_settings(), client=client)
    with SessionLocal() as db:
        kb_id = _create_owner_and_kb(db, wallet)
        item = service.create(
            db,
            wallet_address=wallet,
            kb_id=kb_id,
            scopes=["asset:read"],
            expires_in=86400,
            idempotency_key="create-denied-0001",
            request_id="request-denied-0001",
            public_origin="https://knowledge.example",
        )
        state = json.loads(calls[0].content)["state"]
        denied = service.complete(
            db,
            wallet_address=wallet,
            state=state,
            authorization_code=None,
            error="access_denied",
            idempotency_key="complete-denied-0001",
            request_id="request-denied-0001",
            public_origin="https://knowledge.example",
        )
        assert denied.status == "denied"
        replay = service.complete(
            db,
            wallet_address=wallet,
            state=state,
            authorization_code=None,
            error="access_denied",
            idempotency_key="complete-denied-0001",
            request_id="request-denied-0002",
            public_origin="https://knowledge.example",
        )
        assert replay.status == "denied"
        with pytest.raises(WarehouseAuthorizationError, match="already recorded"):
            service.complete(
                db,
                wallet_address=wallet,
                state=state,
                authorization_code=None,
                error="access_denied",
                idempotency_key="different-key-0001",
                request_id="request-denied-0003",
                public_origin="https://knowledge.example",
            )
        db.delete(item)
        db.delete(db.get(KnowledgeBase, kb_id))
        db.delete(db.get(WalletUser, wallet))
        db.commit()
    client.close()


def test_authorization_creation_retries_with_same_state_and_pkce_verifier():
    wallet = "0xABcd" + uuid4().hex + "Ef01"
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503, json={"code": "SERVICE_UNAVAILABLE"})
        body = json.loads(request.content)
        return httpx.Response(
            201,
            json={
                "id": "war_retry_test",
                "requestId": "wri_retry_test",
                "authorizationUrl": "https://warehouse.example/authorize?requestid=wri_retry_test",
                "expiresAt": (utc_now() + timedelta(minutes=10)).isoformat() + "Z",
                "maxExpiresAt": (utc_now() + timedelta(days=1)).isoformat() + "Z",
                "state": body["state"],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(respond))
    service = WarehouseAuthorizationService(settings=_settings(), client=client)
    with SessionLocal() as db:
        kb_id = _create_owner_and_kb(db, wallet)
        with pytest.raises(WarehouseAuthorizationError):
            service.create(
                db,
                wallet_address=wallet,
                kb_id=kb_id,
                scopes=["asset:read"],
                expires_in=86400,
                idempotency_key="create-retry-0001",
                request_id="retry-first",
                public_origin="https://knowledge.example",
            )
        retry = service.create(
            db,
            wallet_address=wallet,
            kb_id=kb_id,
            scopes=["asset:read"],
            expires_in=86400,
            idempotency_key="create-retry-0001",
            request_id="retry-second",
            public_origin="https://knowledge.example",
        )
        first_body = json.loads(calls[0].content)
        second_body = json.loads(calls[1].content)
        assert first_body["state"] == second_body["state"]
        assert first_body["codeChallenge"] == second_body["codeChallenge"]
        assert calls[0].headers["Idempotency-Key"] == calls[1].headers["Idempotency-Key"]
        assert retry.status == "pending"
        db.delete(retry)
        db.delete(db.get(KnowledgeBase, kb_id))
        db.delete(db.get(WalletUser, wallet))
        db.commit()
    client.close()


@pytest.mark.parametrize("path", [
    "/personal", "/personal/", "/apps", "/apps/", "/services", "/services/", "/other/demo",
    "/apps/demo/../other", "/services/./demo", "/personal//docs", "/apps/demo//",
    "apps/demo", "//apps/demo", "/apps/demo\\other",
])
def test_authorization_paths_require_concrete_asset_directories(path):
    with pytest.raises(ValueError):
        normalize_authorized_path(path)
    assert authorized_path_root("/apps/demo/report.md", [path]) is None


@pytest.mark.parametrize("url", [
    "https://other.example/authorize?requestid=abc",
    "https://warehouse.example/authorize?requestid=different",
    "https://warehouse.example/authorize?requestid=abc&requestid=abc",
    "https://warehouse.example/authorize?requestid=abc#fragment",
    "https://warehouse.example/authorize",
])
def test_authorization_link_is_bound_to_warehouse_and_request(url: str):
    with httpx.Client() as client:
        service = WarehouseAuthorizationService(settings=_settings(), client=client)
        assert not service._is_warehouse_url(url, "abc")
