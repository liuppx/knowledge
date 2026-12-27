from __future__ import annotations

from fastapi.testclient import TestClient

from knowledge.services.warehouse_scope import warehouse_app_root


def configure_warehouse_credentials(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    write_payload = {
        "key_id": "ak_test_write",
        "key_secret": "sk_test_write",
        "root_path": warehouse_app_root(),
    }
    write_response = client.post("/api/v2/public/warehouse/credentials/write", headers=headers, json=write_payload)
    write_response.raise_for_status()

    read_payload = {
        "key_id": "ak_test_read",
        "key_secret": "sk_test_read",
        "root_path": warehouse_app_root(),
    }
    read_response = client.post("/api/v2/public/warehouse/credentials/read", headers=headers, json=read_payload)
    read_response.raise_for_status()

    return {
        "write_credential_id": int(write_response.json()["id"]),
        "read_credential_id": int(read_response.json()["id"]),
    }


def create_warehouse_grant(wallet: str, *, roots=None, scopes=None) -> dict:
    from datetime import timedelta
    from uuid import uuid4

    from cryptography.fernet import Fernet

    from knowledge.core.settings import get_settings
    from knowledge.db.session import session_scope
    from knowledge.models import KnowledgeBase, WarehouseAuthorization
    from knowledge.utils.time import utc_now

    wallet = wallet.lower()
    with session_scope() as db:
        kb = KnowledgeBase(owner_wallet_address=wallet, name="analysis", retrieval_config={})
        db.add(kb)
        db.flush()
        key = uuid4().hex
        grant = WarehouseAuthorization(
            id=f"wauth_{key}", kb_id=kb.id, owner_wallet_address=wallet, warehouse_request_id=key,
            requested_scopes=["asset:read", "asset:write"], scopes=scopes or ["asset:read", "asset:write"],
            path_prefixes=roots or [warehouse_app_root()], requested_expires_in=86400, status="active",
            encrypted_secret=Fernet(get_settings().token_encryption_secret.encode()).encrypt(key.encode()).decode(),
            state_hash=key, encrypted_state="", encrypted_code_verifier="", complete_idempotency_key=key,
            create_idempotency_hash=key, request_expires_at=utc_now(), expires_at=utc_now() + timedelta(days=1),
        )
        db.add(grant)
        return {"kb_id": kb.id, "warehouse_authorization_id": grant.id}
