from __future__ import annotations

from dataclasses import dataclass

from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.adapters.warehouse_tool import WarehouseToolAuthorization
from knowledge.core.settings import get_settings
from knowledge.models import (
    AgentRun,
    KnowledgeBase,
    ServiceGrant,
    ServicePrincipal,
    Source,
    SourceBinding,
    WarehouseAuthorization,
)
from knowledge.ports.storage import AssetAccessContext
from knowledge.services.warehouse_scope import (
    authorized_path_root,
    normalize_authorized_path,
    normalize_warehouse_path,
)
from knowledge.utils.time import utc_now


class WarehousePermissionError(ValueError):
    """The selected authorization cannot perform this operation."""


@dataclass
class ResolvedWarehouseAccess:
    authorization_record: WarehouseAuthorization
    authorization_path: str
    binding: SourceBinding | None = None


class WarehouseAccessService:
    def __init__(self, *, settings=None) -> None:
        self.fernet = Fernet((settings or get_settings()).token_encryption_secret.encode("utf-8"))

    def asset_context(self, wallet_address: str, resolved: ResolvedWarehouseAccess) -> AssetAccessContext:
        grant = resolved.authorization_record
        if grant.owner_wallet_address != wallet_address or grant.status != "active" or not grant.expires_at or grant.expires_at <= utc_now():
            raise WarehousePermissionError("Warehouse authorization is not active")
        root = authorized_path_root(resolved.authorization_path, grant.path_prefixes or [])
        if not root or "asset:read" not in (grant.scopes or []):
            raise WarehousePermissionError("Warehouse authorization does not cover the asset path")
        return AssetAccessContext(
            owner_id=wallet_address,
            authorization=WarehouseToolAuthorization(self._authorization_secret(grant)),
            credential_root=root,
        )

    def resolve_authorization_access(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        authorization_id: str,
        path: str,
        *,
        write: bool = False,
    ) -> ResolvedWarehouseAccess:
        authorization = self.require_read_grant(db, wallet_address, authorization_id, kb_id, path)
        if write and "asset:write" not in (authorization.scopes or []):
            raise WarehousePermissionError("Warehouse directory requires read and write access")
        return ResolvedWarehouseAccess(authorization_record=authorization, authorization_path=path)

    @staticmethod
    def check_service_grant(db: Session, principal_id: int, wallet: str, kb_id: int) -> None:
        grant = db.scalar(select(ServiceGrant).join(ServicePrincipal).where(
            ServiceGrant.service_principal_id == principal_id,
            ServiceGrant.owner_wallet_address == wallet,
            ServiceGrant.kb_id == kb_id,
            ServiceGrant.grant_status == "active",
            ServicePrincipal.owner_wallet_address == wallet,
            ServicePrincipal.principal_status == "active",
        ).execution_options(populate_existing=True))
        if not grant or (grant.expires_at and grant.expires_at <= utc_now()):
            raise WarehousePermissionError("Service does not have an active grant for this knowledge base")

    def resolve_run_access(
        self, db: Session, run: AgentRun, path: str, *, write: bool = False,
    ) -> ResolvedWarehouseAccess:
        if not run.warehouse_authorization_id or not run.warehouse_kb_id:
            raise WarehousePermissionError("Incomplete Warehouse authorization for run")
        if (run.metadata_json or {}).get("created_via") != "analyses":
            self.check_service_grant(db, run.service_principal_id, run.owner_wallet_address, run.warehouse_kb_id)
        return self.resolve_authorization_access(
            db, run.owner_wallet_address, run.warehouse_kb_id, run.warehouse_authorization_id, path, write=write,
        )

    def resolve_path_read_access(
        self, db: Session, wallet_address: str, kb_id: int, path: str, *,
        preferred_binding_ids: list[int] | None = None,
    ) -> ResolvedWarehouseAccess:
        normalized = normalize_authorized_path(path)
        binding = self.find_best_binding_for_path(db, kb_id, normalized, preferred_binding_ids=preferred_binding_ids)
        if binding:
            grant = self.require_read_grant(db, wallet_address, binding.warehouse_authorization_id, kb_id, normalized)
            return ResolvedWarehouseAccess(grant, normalized, binding)
        if preferred_binding_ids is None:
            sources = db.scalars(select(Source).where(
                Source.kb_id == kb_id, Source.enabled.is_(True), Source.source_type == "warehouse", Source.binding_id.is_(None),
            ))
            for source in sorted(sources, key=lambda row: len(row.source_path), reverse=True):
                prefix = source.source_path.rstrip("/")
                if normalized == prefix or (source.scope_type == "directory" and normalized.startswith(prefix + "/")):
                    return self.resolve_authorization_access(db, wallet_address, kb_id, source.warehouse_authorization_id, normalized)
        raise WarehousePermissionError("Asset path is outside the Warehouse authorization scope")

    def find_best_binding_for_path(
        self,
        db: Session,
        kb_id: int,
        path: str,
        *,
        preferred_binding_ids: list[int] | None = None,
    ) -> SourceBinding | None:
        normalized_path = normalize_warehouse_path(path)
        stmt = (
            select(SourceBinding)
            .where(SourceBinding.kb_id == kb_id)
            .where(SourceBinding.enabled.is_(True))
            .execution_options(populate_existing=True)
        )
        if preferred_binding_ids:
            stmt = stmt.where(SourceBinding.id.in_(preferred_binding_ids))
        bindings = list(db.scalars(stmt).all())
        best_binding: SourceBinding | None = None
        best_priority: tuple[int, int] | None = None
        for binding in bindings:
            binding_path = normalize_warehouse_path(binding.source_path)
            scope_type = str(binding.scope_type or "file").strip().lower()
            priority: tuple[int, int] | None = None
            if scope_type == "directory":
                if normalized_path == binding_path:
                    priority = (2, len(binding_path))
                elif normalized_path.startswith(f"{binding_path}/"):
                    priority = (1, len(binding_path))
            elif normalized_path == binding_path:
                priority = (3, len(binding_path))
            if priority is None:
                continue
            if best_priority is None or priority > best_priority:
                best_binding = binding
                best_priority = priority
        return best_binding

    @staticmethod
    def mark_access_success(resolved: ResolvedWarehouseAccess) -> None:
        resolved.authorization_record.last_used_at = utc_now()

    @staticmethod
    def require_read_grant(db: Session, wallet_address: str, authorization_id: str, kb_id: int, path: str) -> WarehouseAuthorization:
        authorization = db.scalar(
            select(WarehouseAuthorization)
            .join(KnowledgeBase, KnowledgeBase.id == WarehouseAuthorization.kb_id)
            .where(KnowledgeBase.owner_wallet_address == wallet_address)
            .execution_options(populate_existing=True)
            .where(WarehouseAuthorization.id == authorization_id)
            .where(WarehouseAuthorization.owner_wallet_address == wallet_address)
            .where(WarehouseAuthorization.kb_id == kb_id)
        )
        if authorization is None or authorization.status != "active" or authorization.expires_at is None or authorization.expires_at <= utc_now():
            raise WarehousePermissionError("Warehouse authorization is not active")
        if "asset:read" not in (authorization.scopes or []) or authorized_path_root(path, authorization.path_prefixes or []) is None:
            raise WarehousePermissionError("Asset path is outside the Warehouse authorization scope")
        return authorization

    def _authorization_secret(self, authorization: WarehouseAuthorization) -> str:
        return self.fernet.decrypt(authorization.encrypted_secret.encode("utf-8")).decode("utf-8")
