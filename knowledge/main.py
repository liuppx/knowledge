from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from knowledge.api.routes_auth import router as auth_router, public_router as auth_public_router
from knowledge.api.routes_assets import router as assets_router
from knowledge.api.routes_agent_runs import router as agent_runs_router
from knowledge.api.routes_analysis_runs import public_router as analysis_runs_router
from knowledge.api.routes_documents import router as documents_router
from knowledge.api.routes_evidence import router as evidence_router
from knowledge.api.routes_grants import internal_router as internal_grants_router, router as grants_router
from knowledge.api.routes_items import router as items_router
from knowledge.api.routes_kdg import router as kdg_router
from knowledge.api.routes_kbs import router as kbs_router
from knowledge.api.routes_memory import public_router as memory_public_router
from knowledge.api.routes_memory import internal_router as memory_internal_router
from knowledge.api.routes_migrations import router as migrations_router
from knowledge.api.routes_ontology import router as ontology_router
from knowledge.api.routes_ops import admin_router as ops_admin_router
from knowledge.api.routes_releases import router as releases_router
from knowledge.api.routes_search_lab import router as search_lab_router
from knowledge.api.routes_service_search import router as service_search_router
from knowledge.api.routes_sources import router as sources_router
from knowledge.api.routes_tasks import router as tasks_router
from knowledge.api.routes_warehouse import router as warehouse_router
from knowledge.api.routes_warehouse_authorizations import router as warehouse_authorizations_router
from knowledge.api.routes_warehouse_files import router as warehouse_files_router
from knowledge.core.settings import get_settings
from knowledge.api.errors import (
    REQUEST_ID_PATTERN,
    error_response,
    handle_http_exception,
    handle_unexpected_exception,
    handle_validation_exception,
)
from knowledge.api.rate_limit import rate_limiter
from knowledge.schemas.common import ErrorResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from knowledge.db.migrations import ensure_database_schema
from knowledge.services.vector_store import close_vector_store
from knowledge.services.unit_retrieval import close_unit_vector_index


settings = get_settings()
# Uvicorn's error logger is routed to the service log by the production runner.
audit_logger = logging.getLogger("uvicorn.error")


def _is_auth_request_path(path: str) -> bool:
    return path.startswith(("/auth/", "/api/v2/public/auth", "/api/v2/public/passports/")) or "/passport/" in path


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_database_schema()
    yield
    close_vector_store()
    close_unit_vector_index()


app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)


@app.middleware("http")
async def request_context_and_rate_limit(request: Request, call_next):
    supplied_id = request.headers.get("x-request-id", "")
    request_id = supplied_id if REQUEST_ID_PATTERN.fullmatch(supplied_id) else uuid4().hex
    request.state.request_id = request_id

    path = request.url.path
    rate_limit_headers: tuple[int, int] | None = None
    actor_wallet = ""
    if (
        path not in {"/health", "/docs", "/redoc", "/openapi.json"}
        and not path.startswith(("/api/v2/admin/", "/api/v2/internal/"))
    ):
        auth_request = _is_auth_request_path(path)
        rate_limit = settings.auth_api_rate_limit_per_minute if auth_request else settings.public_api_rate_limit_per_minute
        client_identity = request.client.host if request.client else "unknown"
        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            try:
                from knowledge.api.deps import auth_service

                claims = auth_service.parse_token(token, expected_type="access")
                actor_wallet = str(claims["wallet_address"]).lower()
                client_identity = f"wallet:{actor_wallet}"
            except Exception:  # Invalid or non-access tokens use the client address bucket.
                pass
        bucket = "auth" if auth_request else "public"
        decision = rate_limiter.check(client_identity, bucket, rate_limit)
        if not decision.allowed:
            if path.startswith("/api/v2/"):
                response = error_response(request, 429, "Too many requests")
            else:
                response = JSONResponse(status_code=429, content={"detail": "Too many requests"})
            response.headers["Retry-After"] = str(decision.retry_after_seconds)
            response.headers["X-RateLimit-Limit"] = str(decision.limit)
            response.headers["X-RateLimit-Remaining"] = "0"
            response.headers["X-Request-ID"] = request_id
            if path.startswith("/api/v2/public/"):
                audit_logger.info(
                    "public_api_access request_id=%s actor_wallet=%s client_ip=%s method=%s path=%s status=%s",
                    request_id,
                    actor_wallet or "anonymous",
                    request.client.host if request.client else "unknown",
                    request.method,
                    path,
                    response.status_code,
                )
            return response
        rate_limit_headers = (decision.limit, decision.remaining)

    response = await call_next(request)
    if rate_limit_headers is not None:
        limit, remaining = rate_limit_headers
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-Request-ID"] = request_id
    if path.startswith("/api/v2/public/"):
        audit_logger.info(
            "public_api_access request_id=%s actor_wallet=%s client_ip=%s method=%s path=%s status=%s",
            request_id,
            actor_wallet or "anonymous",
            request.client.host if request.client else "unknown",
            request.method,
            path,
            response.status_code,
        )
    return response


app.add_exception_handler(StarletteHTTPException, handle_http_exception)
app.add_exception_handler(RequestValidationError, handle_validation_exception)
app.add_exception_handler(Exception, handle_unexpected_exception)


def _versioned_openapi_schema() -> dict:
    if app.openapi_schema is not None:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version="1.0.0", routes=app.routes)
    schema.setdefault("components", {}).setdefault("schemas", {})["ErrorResponse"] = ErrorResponse.model_json_schema()
    schema["components"].setdefault("securitySchemes", {})["ServiceApiKey"] = {
        "type": "apiKey",
        "in": "header",
        "name": "X-Service-Api-Key",
    }
    common_errors = {
        "400": "Invalid argument",
        "401": "Unauthorized",
        "403": "Forbidden",
        "404": "Not found",
        "405": "Method not allowed",
        "409": "Conflict",
        "410": "Gone",
        "413": "Payload too large",
        "422": "Request validation failed",
        "429": "Too many requests",
        "500": "Internal error",
        "502": "Service unavailable",
        "503": "Service unavailable",
        "504": "Timeout",
    }
    public_authentication = {
        ("/api/v2/public/auth:challenge", "post"): {
            "type": "wallet_signature_challenge",
            "description": "No access token is required. The returned one-time challenge must be signed by the wallet before verification.",
        },
        ("/api/v2/public/auth:verify", "post"): {
            "type": "wallet_signature",
            "description": "No access token is required. A valid signature for an unexpired one-time challenge is required.",
        },
        ("/api/v2/public/auth/identity/login/sessions", "post"): {
            "type": "wallet_identity_presentation",
            "description": "No bearer token is required to create a login session. Verification requires a fresh wallet identity presentation bound to the returned audience and nonce.",
        },
        ("/api/v2/public/auth/identity/login/sessions:verify", "post"): {
            "type": "wallet_identity_presentation",
            "description": "No bearer token is required. The request must include a valid presentation for the previously created session.",
        },
        ("/api/v2/public/passports/sessions", "post"): {
            "type": "session_capability",
            "description": "No bearer token is required to create a Passkey session. The returned unguessable session ID identifies the pending login.",
        },
        ("/api/v2/public/passports/sessions/{sessionid}", "get"): {
            "type": "session_capability",
            "description": "Possession of the unguessable session ID grants read-only access to that login session's status.",
        },
        ("/api/v2/public/passports/sessions/{sessionid}:complete", "post"): {
            "type": "session_capability",
            "description": "Possession of the unguessable session ID grants access to completion. A token is issued only after the Passkey session is approved.",
        },
        ("/api/v2/public/auth/tokens:refresh", "post"): {
            "type": "refresh_token",
            "description": "The refresh_token in the request body is required. An access bearer token is not required.",
        },
        ("/api/v2/public/auth:demo", "post"): {
            "type": "development_only",
            "description": "Available only when the Knowledge application environment is development or debug mode is enabled.",
        },
        ("/api/v2/public/auth/passport/callback", "get"): {
            "type": "passport_provider_callback",
            "description": "Browser redirect callback for the external Passport authorization-code flow. The provider supplies a one-time code and state.",
        },
    }
    for path, operations in schema.get("paths", {}).items():
        if not path.startswith("/api/v2/"):
            continue
        category = path.split("/", 4)[3]
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            operation["x-api-category"] = category
            if category == "internal":
                operation["security"] = [{"ServiceApiKey": []}]
                operation["x-authentication"] = {
                    "type": "api_key",
                    "header": "X-Service-Api-Key",
                    "description": "An active API key is required. Migration routes require a dedicated migration_key created by the authenticated wallet owner.",
                }
                operation["parameters"] = [
                    parameter
                    for parameter in operation.get("parameters", [])
                    if not (
                        parameter.get("in") == "header"
                        and parameter.get("name", "").lower() == "x-service-api-key"
                    )
                ]
            elif category == "admin":
                operation["x-authentication"] = {
                    "type": "bearer",
                    "description": "A Knowledge access token and a wallet address listed in security.admin_wallet_addresses are required.",
                }
            elif category == "public":
                authentication = public_authentication.get((path, method.lower()))
                if authentication is None:
                    authentication = {
                        "type": "bearer",
                        "description": "A Knowledge access token for the current wallet is required.",
                    }
                operation["x-authentication"] = authentication
                if (path, method.lower()) in public_authentication:
                    current_description = operation.get("description", "").strip()
                    operation["description"] = "\n\n".join(
                        part for part in (current_description, authentication["description"]) if part
                    )
            responses = operation.setdefault("responses", {})
            for status_code, description in common_errors.items():
                # FastAPI pre-populates 422 with its own validation model.
                # Replace every declared error response so the OpenAPI contract
                # matches the versioned API error handler.
                responses[status_code] = {
                    "description": description,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                        }
                    },
                }
            if category == "public":
                auth_request = _is_auth_request_path(path)
                operation["x-rate-limit"] = {
                    "requests": settings.auth_api_rate_limit_per_minute if auth_request else settings.public_api_rate_limit_per_minute,
                    "window_seconds": 60,
                    "scope": "wallet address when authenticated, client IP otherwise",
                }
    app.openapi_schema = schema
    return schema


app.openapi = _versioned_openapi_schema

@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(auth_public_router)
app.include_router(kbs_router)
app.include_router(sources_router)
app.include_router(assets_router)
app.include_router(agent_runs_router)
app.include_router(analysis_runs_router)
app.include_router(warehouse_router)
app.include_router(warehouse_authorizations_router)
app.include_router(warehouse_files_router)
app.include_router(tasks_router)
app.include_router(documents_router)
app.include_router(evidence_router)
app.include_router(items_router)
app.include_router(kdg_router)
app.include_router(releases_router)
app.include_router(grants_router)
app.include_router(internal_grants_router)
app.include_router(service_search_router)
app.include_router(search_lab_router)
app.include_router(memory_public_router)
app.include_router(memory_internal_router)
app.include_router(migrations_router)
app.include_router(ontology_router)
app.include_router(ops_admin_router)
