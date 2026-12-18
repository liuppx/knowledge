from __future__ import annotations

import ipaddress
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx


ISSUER_CACHE_TTL_SECONDS = 5 * 60
ISSUER_MAX_STALE_SECONDS = 30 * 60
CREDENTIAL_STATUS_MAX_STALE_SECONDS = 15 * 60
ISSUER_REQUEST_TIMEOUT_SECONDS = 5.0
ISSUER_RESPONSE_LIMIT_BYTES = 1 << 20
CREDENTIAL_STATUS_CACHE_LIMIT = 8192


@dataclass(frozen=True)
class IssuerMaterial:
    issuer: str
    jwks: dict[str, Any]
    credential_status_uri: str
    fetched_at: float


@dataclass(frozen=True)
class CachedCredentialStatus:
    status: str
    checked_at: datetime
    next_check: datetime


class IdentityIssuerResolver:
    """Resolve Node issuer metadata and keys from the configured HTTPS origin."""

    def __init__(self, node_url: str, client: httpx.Client | None = None) -> None:
        self.node_url, self.expected_issuer = normalize_identity_node_url(node_url)
        self._client = client or httpx.Client(
            timeout=ISSUER_REQUEST_TIMEOUT_SECONDS,
            follow_redirects=False,
        )
        self._lock = threading.RLock()
        self._material: IssuerMaterial | None = None
        self._statuses: dict[str, CachedCredentialStatus] = {}

    def issuer_material(self, *, force_refresh: bool = False) -> IssuerMaterial:
        with self._lock:
            now = time.monotonic()
            if (
                not force_refresh
                and self._material is not None
                and now - self._material.fetched_at <= ISSUER_CACHE_TTL_SECONDS
            ):
                return self._material

            try:
                material = self._fetch_issuer_material()
            except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
                if (
                    self._material is not None
                    and now - self._material.fetched_at <= ISSUER_MAX_STALE_SECONDS
                ):
                    return self._material
                if isinstance(exc, ValueError) and str(exc).startswith("identity_"):
                    raise
                raise ValueError("identity_issuer_metadata_unavailable") from exc

            self._material = material
            return material

    def signing_key(self, kid: str) -> str:
        material = self.issuer_material()
        key = self._find_signing_key(material.jwks, kid)
        if key is not None:
            return key

        material = self.issuer_material(force_refresh=True)
        key = self._find_signing_key(material.jwks, kid)
        if key is None:
            raise ValueError("identity_issuer_jwks_invalid")
        return key

    def credential_statuses(self, credential_ids: list[str], issuer: str) -> dict[str, str]:
        if not credential_ids:
            return {}

        now = datetime.now(UTC)
        statuses: dict[str, str] = {}
        missing: list[str] = []
        with self._lock:
            for credential_id in dict.fromkeys(credential_ids):
                cached = self._statuses.get(credential_id)
                if cached is not None and now < cached.next_check:
                    statuses[credential_id] = cached.status
                else:
                    missing.append(credential_id)

        if not missing:
            return statuses

        try:
            material = self.issuer_material()
            endpoint = self._endpoint_url(material.credential_status_uri)
            response = self._request_json(
                "POST",
                endpoint,
                payload={"issuer": material.issuer, "credentials": missing},
            )
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            return self._stale_statuses(statuses, missing, exc)

        data = response.get("data")
        if material.issuer != issuer or response.get("code") != 0 or not isinstance(data, dict) or data.get("issuer") != issuer:
            raise ValueError("identity_credential_status_response_invalid")
        checked_at = _parse_timestamp(data.get("checkedAt"))
        if checked_at is None:
            raise ValueError("identity_credential_status_response_invalid")
        now = datetime.now(UTC)
        if checked_at > now + timedelta(minutes=5) or now - checked_at > timedelta(
            seconds=CREDENTIAL_STATUS_MAX_STALE_SECONDS
        ):
            raise ValueError("identity_credential_status_response_stale")

        next_check = _parse_timestamp(data.get("nextUpdateAt")) or now + timedelta(
            seconds=ISSUER_CACHE_TTL_SECONDS
        )
        next_check = min(next_check, now + timedelta(seconds=ISSUER_CACHE_TTL_SECONDS))
        status_map = data.get("statuses")
        if not isinstance(status_map, dict):
            raise ValueError("identity_credential_status_response_invalid")

        new_statuses: dict[str, CachedCredentialStatus] = {}
        for credential_id in missing:
            status = status_map.get(credential_id)
            if status in (None, "unknown", "expired"):
                raise ValueError("identity_credential_status_unavailable")
            if status not in {"active", "revoked", "replaced"}:
                raise ValueError("identity_credential_status_response_invalid")
            new_statuses[credential_id] = CachedCredentialStatus(
                status=status,
                checked_at=checked_at,
                next_check=next_check,
            )

        with self._lock:
            self._prune_statuses(now)
            for credential_id, cached in new_statuses.items():
                if len(self._statuses) < CREDENTIAL_STATUS_CACHE_LIMIT:
                    self._statuses[credential_id] = cached
            statuses.update({key: value.status for key, value in new_statuses.items()})
        return statuses

    def _fetch_issuer_material(self) -> IssuerMaterial:
        metadata = self._request_json(
            "GET", f"{self.node_url}/.well-known/openid-credential-issuer"
        )
        issuer = metadata.get("issuer")
        jwks_uri = metadata.get("jwks_uri")
        status_uri = metadata.get("credential_status_uri")
        if not isinstance(issuer, str) or issuer != self.expected_issuer:
            raise ValueError("identity_issuer_invalid")
        if not isinstance(jwks_uri, str) or not isinstance(status_uri, str):
            raise ValueError("identity_issuer_metadata_invalid")

        jwks = self._request_json("GET", self._endpoint_url(jwks_uri))
        keys = jwks.get("keys")
        if not isinstance(keys, list) or not keys:
            raise ValueError("identity_issuer_jwks_invalid")
        if not any(self._is_signing_key(item) for item in keys):
            raise ValueError("identity_issuer_jwks_invalid")
        return IssuerMaterial(
            issuer=issuer,
            jwks=jwks,
            credential_status_uri=status_uri,
            fetched_at=time.monotonic(),
        )

    def _request_json(self, method: str, url: str, *, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._client.stream(
            method,
            url,
            json=payload,
            headers={"Accept": "application/json"},
        ) as response:
            if response.status_code != 200:
                raise ValueError(f"identity_issuer_http_status:{response.status_code}")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > ISSUER_RESPONSE_LIMIT_BYTES:
                    raise ValueError("identity_issuer_response_invalid")
        try:
            data = httpx.Response(200, content=bytes(body)).json()
        except (ValueError, httpx.DecodingError) as exc:
            raise ValueError("identity_issuer_response_invalid") from exc
        if not isinstance(data, dict):
            raise ValueError("identity_issuer_response_invalid")
        return data

    def _endpoint_url(self, value: str) -> str:
        parsed = urlsplit(value)
        base = urlsplit(self.node_url)
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("identity_issuer_endpoint_uri_invalid")
        if parsed.scheme or parsed.netloc:
            if parsed.scheme.lower() != base.scheme.lower() or parsed.netloc.lower() != base.netloc.lower():
                raise ValueError("identity_issuer_endpoint_origin_mismatch")
            if not parsed.path.startswith("/"):
                raise ValueError("identity_issuer_endpoint_uri_invalid")
            return value
        if not value.startswith("/") or value.startswith("//"):
            raise ValueError("identity_issuer_endpoint_uri_invalid")
        return urljoin(self.node_url + "/", value.lstrip("/"))

    @staticmethod
    def _is_signing_key(value: Any) -> bool:
        return (
            isinstance(value, dict)
            and value.get("kty") == "OKP"
            and value.get("crv") == "Ed25519"
            and value.get("alg") == "EdDSA"
            and value.get("use") == "sig"
            and isinstance(value.get("kid"), str)
            and isinstance(value.get("x"), str)
        )

    @classmethod
    def _find_signing_key(cls, jwks: dict[str, Any], kid: str) -> str | None:
        keys = jwks.get("keys")
        if not isinstance(keys, list):
            return None
        for key in keys:
            if cls._is_signing_key(key) and key.get("kid") == kid:
                return key["x"]
        return None

    def _stale_statuses(
        self, current: dict[str, str], missing: list[str], cause: Exception
    ) -> dict[str, str]:
        now = datetime.now(UTC)
        with self._lock:
            for credential_id in missing:
                cached = self._statuses.get(credential_id)
                if (
                    cached is None
                    or cached.status != "active"
                    or now - cached.checked_at > timedelta(seconds=CREDENTIAL_STATUS_MAX_STALE_SECONDS)
                ):
                    raise ValueError("identity_credential_status_unavailable") from cause
                current[credential_id] = cached.status
        return current

    def _prune_statuses(self, now: datetime) -> None:
        for credential_id, cached in list(self._statuses.items()):
            if now > cached.next_check and cached.status in {"active", "revoked", "replaced"}:
                del self._statuses[credential_id]


def normalize_identity_node_url(raw: str) -> tuple[str, str]:
    value = raw.strip().rstrip("/")
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("identity_node_url_invalid") from exc
    if parsed.hostname is None or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise ValueError("identity_node_url_invalid")
    scheme = parsed.scheme.lower()
    if scheme not in {"https", "http"}:
        raise ValueError("identity_node_url_https_required")
    if scheme == "http":
        host = parsed.hostname.lower()
        try:
            is_loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            is_loopback = host == "localhost"
        if not is_loopback:
            raise ValueError("identity_node_url_https_required")
    hostname = parsed.hostname.lower()
    host = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        host = f"{host}:{port}"
    return value, f"did:web:{host}"


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


_identity_resolvers: dict[str, IdentityIssuerResolver] = {}
_identity_resolvers_lock = threading.Lock()


def get_identity_issuer_resolver(node_url: str) -> IdentityIssuerResolver:
    normalized, _ = normalize_identity_node_url(node_url)
    with _identity_resolvers_lock:
        resolver = _identity_resolvers.get(normalized)
        if resolver is None:
            resolver = IdentityIssuerResolver(normalized)
            _identity_resolvers[normalized] = resolver
        return resolver
