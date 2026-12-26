from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowledge.core.settings import Settings, get_settings
from knowledge.models import KnowledgeBase, WarehouseAuthorization
from knowledge.services.warehouse_scope import normalize_authorized_path
from knowledge.utils.time import utc_now


class WarehouseAuthorizationError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class WarehouseAuthorizationService:
    def __init__(self, settings: Settings | None = None, client: httpx.Client | None = None) -> None:
        self.settings = settings or get_settings()
        self.client = client or httpx.Client(timeout=httpx.Timeout(10.0, read=20.0))
        self.fernet = Fernet(self.settings.token_encryption_secret.encode("utf-8"))

    def create(
        self,
        db: Session,
        *,
        wallet_address: str,
        kb_id: int,
        scopes: list[str],
        expires_in: int,
        idempotency_key: str,
        request_id: str,
    ) -> WarehouseAuthorization:
        self._require_client_config()
        kb = db.get(KnowledgeBase, kb_id)
        if kb is None or kb.owner_wallet_address != wallet_address:
            raise WarehouseAuthorizationError(404, "NOT_FOUND", "knowledge base not found")
        normalized_scopes = sorted(set(scopes))
        if not normalized_scopes or len(normalized_scopes) != len(scopes) or any(scope not in {"asset:read", "asset:write"} for scope in normalized_scopes):
            raise WarehouseAuthorizationError(400, "INVALID_ARGUMENT", "scopes must be a unique non-empty subset of asset:read and asset:write")
        if expires_in not in {86400, 604800, 2592000}:
            raise WarehouseAuthorizationError(400, "INVALID_ARGUMENT", "expires_in must be 86400, 604800, or 2592000 seconds")
        key_hash = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        existing = db.scalar(
            select(WarehouseAuthorization)
            .where(WarehouseAuthorization.owner_wallet_address == wallet_address)
            .where(WarehouseAuthorization.kb_id == kb_id)
            .where(WarehouseAuthorization.create_idempotency_hash == key_hash)
        )
        if existing is not None:
            if existing.requested_scopes != normalized_scopes or existing.requested_expires_in != expires_in:
                raise WarehouseAuthorizationError(409, "CONFLICT", "idempotency key was already used with a different authorization request")
            if self._expire_pending(existing):
                db.commit()
            if existing.status in {"active", "denied", "revoked", "expired"}:
                raise WarehouseAuthorizationError(409, "CONFLICT", "authorization request is no longer pending")
            if existing.authorization_url:
                return existing
            local = existing
            state = self._decrypt(local.encrypted_state)
            verifier = self._decrypt(local.encrypted_code_verifier)
            authorization_id = local.id
        else:
            authorization_id = "wauth_" + secrets.token_urlsafe(24)
            state = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(48)
            now = utc_now()
            local = WarehouseAuthorization(
                id=authorization_id,
                owner_wallet_address=wallet_address,
                kb_id=kb_id,
                warehouse_request_id=f"pending-{authorization_id}",
                requested_scopes=normalized_scopes,
                scopes=[],
                path_prefixes=[],
                requested_expires_in=expires_in,
                status="pending",
                state_hash=hashlib.sha256(state.encode("ascii")).hexdigest(),
                encrypted_state=self._encrypt(state),
                encrypted_code_verifier=self._encrypt(verifier),
                complete_idempotency_key=secrets.token_urlsafe(32),
                complete_idempotency_hash="",
                create_idempotency_hash=key_hash,
                request_expires_at=now + timedelta(minutes=10),
                max_expires_at=now + timedelta(seconds=expires_in),
                created_at=now,
                updated_at=now,
            )
            db.add(local)
            try:
                db.commit()
                db.refresh(local)
            except IntegrityError:
                db.rollback()
                local = db.scalar(
                    select(WarehouseAuthorization)
                    .where(WarehouseAuthorization.owner_wallet_address == wallet_address)
                    .where(WarehouseAuthorization.kb_id == kb_id)
                    .where(WarehouseAuthorization.create_idempotency_hash == key_hash)
                )
                if local is None:
                    raise
                if local.requested_scopes != normalized_scopes or local.requested_expires_in != expires_in:
                    raise WarehouseAuthorizationError(409, "CONFLICT", "idempotency key was already used with a different authorization request")
                if self._expire_pending(local):
                    db.commit()
                if local.status in {"active", "denied", "revoked"} or local.request_expires_at <= utc_now():
                    raise WarehouseAuthorizationError(409, "CONFLICT", "authorization request is no longer pending")
                if local.authorization_url:
                    return local
                state = self._decrypt(local.encrypted_state)
                verifier = self._decrypt(local.encrypted_code_verifier)
                authorization_id = local.id
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
        local.status = "pending"
        db.commit()

        try:
            response = self._request(
                "POST",
                "/api/v2/public/integrations/authorizations",
                json={
                    "appId": self.settings.warehouse_oauth_client_id,
                    "redirectUri": self.settings.warehouse_authorization_redirect_uri,
                    "state": state,
                    "codeChallenge": challenge,
                    "codeChallengeMethod": "S256",
                    "scopes": normalized_scopes,
                    "expiresIn": expires_in,
                },
                headers={"Idempotency-Key": authorization_id, "X-Request-ID": request_id},
                expected=(201,),
            )
            authorization_url = str(response.get("authorizationUrl") or "")
            if not authorization_url or not self._is_warehouse_url(authorization_url):
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned an invalid authorization URL")
            if not response.get("id") or not response.get("requestId") or not response.get("expiresAt") or not response.get("maxExpiresAt"):
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned an incomplete authorization request")
            local.warehouse_authorization_id = str(response["id"])
            local.warehouse_request_id = str(response["requestId"])
            local.authorization_url = authorization_url
            local.request_expires_at = self._parse_datetime(response["expiresAt"])
            local.max_expires_at = self._parse_datetime(response["maxExpiresAt"])
            if local.request_expires_at <= utc_now() or local.max_expires_at < local.request_expires_at:
                raise WarehouseAuthorizationError(409, "CONFLICT", "Warehouse authorization request has already expired")
            db.commit()
            db.refresh(local)
            return local
        except Exception:
            db.rollback()
            failed = db.get(WarehouseAuthorization, authorization_id)
            if failed is not None:
                failed.status = "failed"
                db.commit()
            raise

    def complete(
        self,
        db: Session,
        *,
        wallet_address: str,
        state: str,
        authorization_code: str | None,
        error: str | None,
        idempotency_key: str,
        request_id: str,
    ) -> WarehouseAuthorization:
        if bool(authorization_code) == bool(error):
            raise WarehouseAuthorizationError(400, "INVALID_ARGUMENT", "provide exactly one of authorization_code or error")
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        idempotency_material = "\0".join((idempotency_key, authorization_code or "", error or ""))
        idempotency_hash = hashlib.sha256(idempotency_material.encode("utf-8")).hexdigest()
        local = db.scalar(select(WarehouseAuthorization).where(WarehouseAuthorization.state_hash == state_hash))
        if local is None or local.owner_wallet_address != wallet_address:
            raise WarehouseAuthorizationError(404, "NOT_FOUND", "authorization request not found")
        if self._expire_pending(local):
            db.commit()
            raise WarehouseAuthorizationError(409, "CONFLICT", "authorization request expired")
        if self._expire_active(local):
            db.commit()
        if local.status in {"active", "denied"}:
            if local.complete_idempotency_hash == idempotency_hash:
                return local
            raise WarehouseAuthorizationError(409, "CONFLICT", "authorization completion was already recorded")
        if local.status != "pending" or local.request_expires_at <= utc_now():
            raise WarehouseAuthorizationError(409, "CONFLICT", "authorization request expired or already completed")
        if error:
            local.status = "denied"
            local.complete_idempotency_hash = idempotency_hash
            local.encrypted_state = ""
            local.encrypted_code_verifier = ""
            local.updated_at = utc_now()
            db.commit()
            db.refresh(local)
            return local

        verifier = self._decrypt(local.encrypted_code_verifier)
        try:
            response = self._request(
                "POST",
                "/api/v2/public/integrations/codes:exchange",
                json={
                    "code": authorization_code,
                    "appId": self.settings.warehouse_oauth_client_id,
                    "redirectUri": self.settings.warehouse_authorization_redirect_uri,
                    "codeVerifier": verifier,
                },
                headers={"Idempotency-Key": local.complete_idempotency_key, "X-Request-ID": request_id},
                expected=(200,),
            )
            raw_scopes = response.get("scopes")
            if not isinstance(raw_scopes, list) or not all(isinstance(item, str) for item in raw_scopes):
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned invalid scopes")
            returned_scopes = sorted(set(raw_scopes))
            returned_paths = response.get("pathPrefixes")
            if not returned_scopes or not set(returned_scopes).issubset(set(local.requested_scopes)) or not returned_paths:
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned an authorization outside the requested scope")
            credential_id = str(response.get("credentialId") or "")
            secret = str(response.get("secret") or "")
            remote_authorization_id = str(response.get("authorizationId") or "")
            if remote_authorization_id != local.warehouse_authorization_id:
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned a different authorization")
            if not credential_id or not secret or not remote_authorization_id or not response.get("expiresAt"):
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned an incomplete Tool credential")
            try:
                if not isinstance(returned_paths, list) or len(returned_paths) > 20:
                    raise ValueError("invalid directory list")
                returned_paths = sorted(normalize_authorized_path(path) for path in returned_paths)
                if any(
                    child == root or child.startswith(root + "/")
                    for index, root in enumerate(returned_paths)
                    for child in returned_paths[index + 1:]
                ):
                    raise ValueError("overlapping directories")
            except ValueError as exc:
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned an invalid asset path") from exc
            expires_at = self._parse_datetime(response.get("expiresAt"))
            if expires_at <= utc_now() or (local.max_expires_at is not None and expires_at > local.max_expires_at + timedelta(seconds=5)):
                raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned an invalid credential expiry")
            local.warehouse_credential_id = credential_id
            local.encrypted_secret = self._encrypt(secret)
            local.scopes = returned_scopes
            local.path_prefixes = returned_paths
            local.expires_at = expires_at
            local.last_verified_at = utc_now()
            local.status = "active"
            local.complete_idempotency_hash = idempotency_hash
            local.encrypted_state = ""
            local.encrypted_code_verifier = ""
            local.updated_at = utc_now()
            db.commit()
            db.refresh(local)
            return local
        except Exception:
            db.rollback()
            raise

    def list(self, db: Session, wallet_address: str, kb_id: int) -> list[WarehouseAuthorization]:
        kb = db.get(KnowledgeBase, kb_id)
        if kb is None or kb.owner_wallet_address != wallet_address:
            raise WarehouseAuthorizationError(404, "NOT_FOUND", "knowledge base not found")
        items = list(
            db.scalars(
                select(WarehouseAuthorization)
                .where(WarehouseAuthorization.owner_wallet_address == wallet_address)
                .where(WarehouseAuthorization.kb_id == kb_id)
                .order_by(WarehouseAuthorization.created_at.desc(), WarehouseAuthorization.id.desc())
            ).all()
        )
        changed = False
        for item in items:
            changed = self._expire_pending(item) or changed
            changed = self._expire_active(item) or changed
        if changed:
            db.commit()
        return items

    def get(self, db: Session, wallet_address: str, kb_id: int, authorization_id: str) -> WarehouseAuthorization:
        item = db.scalar(
            select(WarehouseAuthorization)
            .where(WarehouseAuthorization.id == authorization_id)
            .where(WarehouseAuthorization.owner_wallet_address == wallet_address)
            .where(WarehouseAuthorization.kb_id == kb_id)
        )
        if item is None:
            raise WarehouseAuthorizationError(404, "NOT_FOUND", "Warehouse authorization not found")
        if self._expire_pending(item):
            db.commit()
            db.refresh(item)
        elif self._expire_active(item):
            db.commit()
            db.refresh(item)
        return item

    def revoke(self, db: Session, wallet_address: str, kb_id: int, authorization_id: str, request_id: str) -> WarehouseAuthorization:
        item = self.get(db, wallet_address, kb_id, authorization_id)
        if item.status == "revoked":
            return item
        # Stop local reads before the remote call. Preserve the encrypted
        # credential only as long as we need it to retry this grant's revocation.
        item.encrypted_state = ""
        item.encrypted_code_verifier = ""
        if item.warehouse_authorization_id and item.encrypted_secret:
            item.status = "revocation_pending"
            item.updated_at = utc_now()
            db.commit()
            db.refresh(item)
            result = self._request(
                "POST",
                f"/api/v2/public/integrations/clients/authorizations/{item.warehouse_authorization_id}:revoke",
                headers={"X-Request-ID": request_id, "Authorization": f"Bearer {self._decrypt(item.encrypted_secret)}"},
                expected=(200,),
            )
            if result.get("id") != item.warehouse_authorization_id or result.get("status") != "revoked":
                raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse did not confirm revocation")
        item.status = "revoked"
        item.encrypted_secret = ""
        item.updated_at = utc_now()
        db.commit()
        db.refresh(item)
        return item

    def secret(self, item: WarehouseAuthorization) -> str:
        if item.status != "active" or item.expires_at is None or item.expires_at <= utc_now():
            raise WarehouseAuthorizationError(403, "FORBIDDEN", "Warehouse authorization is not active")
        return self._decrypt(item.encrypted_secret)

    def _request(self, method: str, path: str, *, json: dict | None = None, headers: dict[str, str] | None = None, expected: tuple[int, ...]) -> dict:
        base_url = (self.settings.warehouse_api_base_url or self.settings.warehouse_base_url).rstrip("/")
        request_headers = {"Accept": "application/json", **(headers or {})}
        try:
            response = self.client.request(
                method,
                f"{base_url}{path}",
                json=json,
                headers=request_headers,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse authorization service is unavailable") from exc
        if response.status_code not in expected:
            if response.status_code in {400, 401, 403, 404, 409, 410, 429, 503, 504}:
                mapped_status = 409 if response.status_code == 410 else 503 if response.status_code == 504 else response.status_code
                code = {400: "INVALID_ARGUMENT", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "CONFLICT", 503: "SERVICE_UNAVAILABLE", 429: "TOO_MANY_REQUESTS"}[mapped_status]
                raise WarehouseAuthorizationError(mapped_status, code, "Warehouse rejected the authorization request")
            raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse authorization service failed")
        try:
            payload = response.json()
        except ValueError as exc:
            raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse returned an invalid response") from exc
        if not isinstance(payload, dict):
            raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse returned an invalid response")
        return payload

    def _require_client_config(self) -> None:
        if not self.settings.warehouse_oauth_client_id or not self.settings.warehouse_authorization_redirect_uri:
            raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse application authorization is not configured")
        api_origin = urlparse(self.settings.warehouse_api_base_url or self.settings.warehouse_base_url)
        if not self._secure_origin(api_origin):
            raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse application authorization requires a secure API origin")
        callback = urlparse(self.settings.warehouse_authorization_redirect_uri)
        if not self._secure_origin(callback):
            raise WarehouseAuthorizationError(503, "SERVICE_UNAVAILABLE", "Warehouse callback configuration is invalid")

    def _is_warehouse_url(self, value: str) -> bool:
        expected = urlparse((self.settings.warehouse_public_base_url or self.settings.warehouse_api_base_url or self.settings.warehouse_base_url).rstrip("/"))
        actual = urlparse(value)
        return bool(
            self._secure_origin(expected)
            and self._secure_origin(actual)
            and actual.scheme == expected.scheme
            and actual.netloc == expected.netloc
            and actual.path == "/authorize"
            and not actual.username
            and not actual.password
            and not actual.fragment
        )

    @staticmethod
    def _secure_origin(parsed) -> bool:
        if not parsed.hostname or not parsed.netloc or parsed.username or parsed.password:
            return False
        return parsed.scheme == "https" or (
            parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        )

    def _encrypt(self, value: str) -> str:
        return self.fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def _decrypt(self, value: str) -> str:
        return self.fernet.decrypt(value.encode("ascii")).decode("utf-8")

    @staticmethod
    def _expire_pending(item: WarehouseAuthorization) -> bool:
        if item.status not in {"pending", "failed"} or item.request_expires_at > utc_now():
            return False
        item.status = "expired"
        item.encrypted_state = ""
        item.encrypted_code_verifier = ""
        item.updated_at = utc_now()
        return True

    @staticmethod
    def _expire_active(item: WarehouseAuthorization) -> bool:
        if item.status not in {"active", "revocation_pending"} or item.expires_at is None or item.expires_at > utc_now():
            return False
        item.status = "expired"
        item.encrypted_secret = ""
        item.updated_at = utc_now()
        return True

    @staticmethod
    def _parse_datetime(value: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise WarehouseAuthorizationError(502, "SERVICE_UNAVAILABLE", "Warehouse returned an invalid timestamp") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
