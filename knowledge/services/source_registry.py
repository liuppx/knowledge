from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.models import KnowledgeBase, Source, WarehouseAuthorization
from knowledge.models.entities import SOURCE_MISSING_POLICIES
from knowledge.services.warehouse_scope import ensure_current_app_path
from knowledge.utils.time import utc_now


class SourceRegistryService:
    def get_kb_or_404(self, db: Session, wallet_address: str, kb_id: int) -> KnowledgeBase:
        kb = db.get(KnowledgeBase, kb_id)
        if kb is None or kb.owner_wallet_address != wallet_address:
            raise LookupError("knowledge base not found")
        return kb

    def get_source_or_404(self, db: Session, wallet_address: str, kb_id: int, source_id: int) -> Source:
        kb = self.get_kb_or_404(db, wallet_address, kb_id)
        source = db.get(Source, source_id)
        if source is None or source.kb_id != kb.id:
            raise LookupError("source not found")
        return source

    def list_sources(self, db: Session, wallet_address: str, kb_id: int) -> list[Source]:
        self.get_kb_or_404(db, wallet_address, kb_id)
        return list(
            db.scalars(
                select(Source)
                .where(Source.kb_id == kb_id)
                .order_by(Source.created_at.asc(), Source.id.asc())
            ).all()
        )

    def create_source(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        source_type: str,
        source_path: str,
        scope_type: str,
        enabled: bool,
        missing_policy: str,
        warehouse_authorization_id: str | None = None,
    ) -> Source:
        kb = self.get_kb_or_404(db, wallet_address, kb_id)
        normalized_source_type = str(source_type or "warehouse").strip() or "warehouse"
        if normalized_source_type == "warehouse" and warehouse_authorization_id:
            normalized_path = "/" + str(source_path or "").strip().lstrip("/")
            normalized_path = normalized_path.rstrip("/") or "/"
            if not normalized_path.startswith("/personal/") or "\\" in normalized_path or "//" in normalized_path or any(segment in {".", ".."} for segment in normalized_path.split("/")):
                raise ValueError("source_path must be a safe Warehouse personal path")
            authorization = db.get(WarehouseAuthorization, warehouse_authorization_id)
            if authorization is None or authorization.owner_wallet_address != wallet_address.lower() or authorization.kb_id != kb.id or authorization.status != "active":
                raise ValueError("Warehouse authorization is not active for this knowledge base")
            if authorization.expires_at is None or authorization.expires_at <= utc_now() or "asset:read" not in (authorization.scopes or []):
                raise ValueError("Warehouse authorization does not allow asset reads")
            if not any(normalized_path == prefix.rstrip("/") or normalized_path.startswith(prefix.rstrip("/") + "/") for prefix in authorization.path_prefixes or []):
                raise ValueError("source_path is outside the Warehouse authorization scope")
        elif normalized_source_type == "warehouse":
            normalized_path = ensure_current_app_path(source_path, "source_path")
        else:
            normalized_path = str(source_path or "").strip()
            if not normalized_path:
                raise ValueError("source_path cannot be empty")
        normalized_missing_policy = self._validate_missing_policy(missing_policy)
        existing = db.scalar(
            select(Source)
            .where(Source.kb_id == kb.id)
            .where(Source.source_path == normalized_path)
        )
        if existing is not None:
            existing.warehouse_authorization_id = warehouse_authorization_id
            existing.scope_type = str(scope_type or "directory").strip() or "directory"
            existing.enabled = bool(enabled)
            existing.missing_policy = normalized_missing_policy
            db.commit()
            db.refresh(existing)
            return existing
        source = Source(
            kb_id=kb.id,
            source_type=normalized_source_type,
            source_path=normalized_path,
            scope_type=str(scope_type or "directory").strip() or "directory",
            enabled=bool(enabled),
            missing_policy=normalized_missing_policy,
            warehouse_authorization_id=warehouse_authorization_id,
            sync_status="pending_sync" if enabled else "disabled",
        )
        db.add(source)
        db.commit()
        db.refresh(source)
        return source

    def update_source(
        self,
        db: Session,
        wallet_address: str,
        kb_id: int,
        source_id: int,
        *,
        enabled: bool | None = None,
        missing_policy: str | None = None,
    ) -> Source:
        source = self.get_source_or_404(db, wallet_address, kb_id, source_id)
        if enabled is not None:
            source.enabled = bool(enabled)
            if not source.enabled:
                source.sync_status = "disabled"
            elif source.sync_status == "disabled":
                source.sync_status = "pending_sync"
        if missing_policy is not None:
            source.missing_policy = self._validate_missing_policy(missing_policy)
        db.commit()
        db.refresh(source)
        return source

    @staticmethod
    def _validate_missing_policy(missing_policy: str | None) -> str:
        normalized = str(missing_policy or SOURCE_MISSING_POLICIES[0]).strip() or SOURCE_MISSING_POLICIES[0]
        if normalized not in SOURCE_MISSING_POLICIES:
            raise ValueError(f"missing_policy must be one of: {', '.join(SOURCE_MISSING_POLICIES)}")
        return normalized
