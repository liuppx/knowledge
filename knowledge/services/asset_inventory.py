from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from knowledge.adapters.warehouse_tool import build_warehouse_asset_store
from knowledge.core.settings import get_settings
from knowledge.ports import SourceAssetRef, SourceConnectorPort
from knowledge.ports.storage import (
    AssetAccessContext,
    AssetEntry,
    AssetStoreError,
    AssetStorePort,
)
from knowledge.services.filetypes import infer_file_type
from knowledge.services.source_connectors import (
    build_source_connector,
    build_source_connector_for_type,
)
from knowledge.services.warehouse_access import WarehouseAccessService
from knowledge.services.warehouse_scope import (
    authorized_path_root,
    normalize_authorized_path,
)


class SourcePathMissingError(Exception):
    pass


class SourceScopeMismatchError(Exception):
    pass


@dataclass
class AssetSnapshot:
    asset_path: str
    asset_name: str
    asset_type: str
    source_version: str


def list_warehouse_files(
    store: AssetStorePort, context: AssetAccessContext, path: str, scope_type: str = "auto",
) -> list[AssetEntry]:
    """List exactly one file or walk a directory without listing above the grant."""
    path = normalize_authorized_path(path)
    if not authorized_path_root(path, [context.credential_root]):
        raise ValueError("Warehouse path is outside the authorized directory")
    if path != context.credential_root:
        parent = path.rpartition("/")[0]
        entry = next((item for item in store.list(context, parent) if item.reference.object_id.rstrip("/") == path), None)
        if entry is None:
            raise SourcePathMissingError(path)
        if entry.entry_type == "file":
            if scope_type == "directory":
                raise SourceScopeMismatchError(f"source path {path} is not a directory")
            return [entry]
    if scope_type == "file":
        raise SourceScopeMismatchError(f"source path {path} is not a file")

    files = []
    pending = [path]
    visited = set()
    while pending:
        directory = pending.pop()
        if directory in visited:
            continue
        visited.add(directory)
        for entry in store.list(context, directory):
            child = entry.reference.object_id.removesuffix("/")
            if child.rpartition("/")[0] != directory or not authorized_path_root(child, [directory]):
                raise AssetStoreError("upstream_error", "invalid Warehouse listing")
            if entry.entry_type == "directory":
                pending.append(child)
            else:
                files.append(entry)
    return files


class AssetInventoryService:
    def __init__(
        self,
        warehouse_access_service: WarehouseAccessService | None = None,
    ) -> None:
        self.settings = get_settings()
        self.warehouse_access_service = warehouse_access_service or WarehouseAccessService()
        self.asset_store = build_warehouse_asset_store()
        self.source_connector = build_source_connector()

    def list_asset_snapshots(
        self,
        db: Session,
        wallet_address: str,
        source_path: str,
        scope_type: str,
        kb_id: int | None = None,
        source_type: str = "warehouse",
        warehouse_authorization_id: str | None = None,
    ) -> list[AssetSnapshot]:
        connector = self._connector_for_source_type(source_type)
        if connector is not None:
            return self._list_connector_asset_snapshots(connector, source_path, scope_type)

        if not kb_id or not warehouse_authorization_id:
            raise ValueError("请为该来源重新连接 Warehouse 目录")
        resolved = self.warehouse_access_service.resolve_authorization_access(
            db, wallet_address, kb_id, warehouse_authorization_id, source_path,
        )
        context = self.warehouse_access_service.asset_context(wallet_address, resolved)
        entries = list_warehouse_files(self.asset_store, context, source_path, scope_type)
        self.warehouse_access_service.mark_access_success(resolved)
        return [
            AssetSnapshot(
                asset_path=entry.reference.object_id,
                asset_name=entry.name,
                asset_type=infer_file_type(entry.name),
                source_version=entry.reference.modified_at.isoformat() if entry.reference.modified_at else entry.reference.sha256 or "",
            )
            for entry in entries
        ]

    def _connector_for_source_type(self, source_type: str) -> SourceConnectorPort | None:
        normalized_source_type = str(source_type or "warehouse").strip().lower()
        if normalized_source_type == "warehouse":
            return None
        if normalized_source_type == str(self.settings.source_connector_mode or "warehouse").strip().lower():
            return self.source_connector
        return build_source_connector_for_type(normalized_source_type, settings=self.settings)

    def _list_connector_asset_snapshots(
        self,
        connector: SourceConnectorPort,
        source_path: str,
        scope_type: str,
    ) -> list[AssetSnapshot]:
        normalized_scope_type = str(scope_type or "directory").strip().lower() or "directory"
        assets = list(connector.list_assets(source_path))
        if not assets:
            raise SourcePathMissingError(source_path)
        if normalized_scope_type == "file" and len(assets) != 1:
            raise SourceScopeMismatchError(f"source path {source_path} is not a file")
        if normalized_scope_type == "directory" and len(assets) == 1 and assets[0].path == source_path and assets[0].entry_type != "directory":
            raise SourceScopeMismatchError(f"source path {source_path} is not a directory")
        return [self._snapshot_for_asset_ref(asset) for asset in assets if asset.entry_type == "file"]

    @staticmethod
    def _snapshot_for_asset_ref(asset: SourceAssetRef) -> AssetSnapshot:
        return AssetSnapshot(
            asset_path=asset.path,
            asset_name=asset.name,
            asset_type=infer_file_type(asset.name),
            source_version=asset.version or asset.checksum or (asset.modified_at.isoformat() if asset.modified_at else ""),
        )
