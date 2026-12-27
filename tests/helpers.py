from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

from knowledge.ports.storage import AssetStoreError

store_root: Path | None = None
APP_ROOT = "/apps/knowledge.yeying.pub"


def sample_path(path: str) -> str:
    return f"{APP_ROOT}/{path}".rstrip("/")


def directory_path(owner: str, path: str) -> Path:
    assert store_root is not None
    return store_root / owner.lower() / path.lstrip("/")


def directory_call(self, context, name, arguments):
    """Test-only Tool implementation with a real delimiter and file timestamps."""
    assert store_root is not None
    self._token(context)
    path = arguments.get("path") or arguments["prefix"]
    assert path.startswith(context.credential_root + "/") and ".." not in path.split("/")
    local = directory_path(context.owner_id, path)

    def metadata(file):
        return {
            "path": "/" + file.relative_to(store_root / context.owner_id).as_posix(),
            "modifiedAt": datetime.fromtimestamp(file.stat().st_mtime, timezone.utc).isoformat(),
            "size": file.stat().st_size,
        }

    if name == "warehouse.object.list":
        children = sorted(local.iterdir()) if local.is_dir() else []
        return {
            "objects": [metadata(child) for child in children if child.is_file()],
            "prefixes": [path + child.name + "/" for child in children if child.is_dir()],
        }
    if name == "warehouse.object.put":
        if local.exists() and not arguments.get("overwrite"):
            raise AssetStoreError("conflict")
        local.parent.mkdir(parents=True, exist_ok=True)
        content = arguments["content"]
        local.write_bytes(base64.b64decode(content) if arguments["encoding"] == "base64" else content.encode())
        return metadata(local)
    if not local.is_file():
        raise AssetStoreError("not_found")
    if name == "warehouse.object.read":
        return {"metadata": metadata(local), "content": base64.b64encode(local.read_bytes()).decode(), "encoding": "base64"}
    if name == "warehouse.object.stat":
        return metadata(local)
    raise AssertionError(name)


def files_url(grant: dict) -> str:
    return f"/api/v2/public/knowledge/{grant['kb_id']}/warehouse/authorizations/{grant['warehouse_authorization_id']}/files"


def grant_service_storage(wallet: str, principal_id: int) -> dict:
    from knowledge.db.session import session_scope
    from knowledge.models import ServiceGrant

    grant = create_warehouse_grant(wallet)
    with session_scope() as db:
        db.add(ServiceGrant(owner_wallet_address=wallet.lower(), kb_id=grant["kb_id"], service_principal_id=principal_id))
    return grant


def create_warehouse_grant(wallet: str = "", *, kb_id=None, roots=None, scopes=None) -> dict:
    from datetime import timedelta
    from uuid import uuid4

    from cryptography.fernet import Fernet

    from knowledge.core.settings import get_settings
    from knowledge.db.session import session_scope
    from knowledge.models import KnowledgeBase, WarehouseAuthorization
    from knowledge.utils.time import utc_now

    wallet = wallet.lower()
    with session_scope() as db:
        if kb_id:
            kb = db.get(KnowledgeBase, kb_id)
            wallet = kb.owner_wallet_address
        else:
            kb = KnowledgeBase(owner_wallet_address=wallet, name="analysis", retrieval_config={})
            db.add(kb)
            db.flush()
        key = uuid4().hex
        grant = WarehouseAuthorization(
            id=f"wauth_{key}", kb_id=kb.id, owner_wallet_address=wallet, warehouse_request_id=key,
            requested_scopes=["asset:read", "asset:write"], scopes=scopes or ["asset:read", "asset:write"],
            path_prefixes=roots or [APP_ROOT], requested_expires_in=86400, status="active",
            encrypted_secret=Fernet(get_settings().token_encryption_secret.encode()).encrypt(key.encode()).decode(),
            state_hash=key, encrypted_state="", encrypted_code_verifier="", complete_idempotency_key=key,
            create_idempotency_hash=key, request_expires_at=utc_now(), expires_at=utc_now() + timedelta(days=1),
        )
        db.add(grant)
        return {"kb_id": kb.id, "warehouse_authorization_id": grant.id}
