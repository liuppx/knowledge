"""Interactive file operations always use a specific knowledge base grant."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Annotated, Iterator

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Path,
    Query,
    UploadFile,
)
from sqlalchemy.orm import Session

from knowledge.adapters.warehouse_tool import WarehouseToolAssetStore
from knowledge.api.deps import get_current_wallet
from knowledge.core.settings import get_settings
from knowledge.db.session import get_db
from knowledge.models import UploadRecord
from knowledge.ports.storage import AssetAccessContext, AssetStoreError
from knowledge.schemas.warehouse import (
    UploadResponse,
    WarehouseBrowseResponse,
    WarehouseEntry,
    WarehousePreviewResponse,
)
from knowledge.services.document_parsing import build_document_parser
from knowledge.services.filetypes import infer_file_type
from knowledge.services.warehouse_access import WarehouseAccessService
from knowledge.services.warehouse_scope import (
    authorized_path_root,
    normalize_authorized_path,
)

router = APIRouter(
    prefix="/api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}",
    tags=["warehouse_authorizations"],
)
KbId = Annotated[int, Path(ge=1)]
GrantId = Annotated[str, Path(min_length=8, max_length=64)]
AssetPath = Annotated[str, Query(min_length=1, max_length=1024)]
access = WarehouseAccessService()
store = WarehouseToolAssetStore(get_settings().warehouse_base_url)
parser = build_document_parser()


@contextmanager
def _directory(
    db: Session, wallet: str, kb_id: int, grant_id: str, path: str, *, write: bool = False,
) -> Iterator[AssetAccessContext]:
    try:
        resolved = access.resolve_authorization_access(db, wallet, kb_id, grant_id, path, write=write)
        context = access.asset_context(wallet, resolved)
    except ValueError as exc:
        raise HTTPException(403, "目录授权不可用，请检查有效期、路径和读写权限。") from exc
    try:
        yield context
    except AssetStoreError as exc:
        status, detail = {
            "permission_denied": (403, "Warehouse 拒绝访问，请检查目录授权。"),
            "not_found": (404, "文件或目录不存在。"),
            "conflict": (409, "已存在同名文件，请改名后上传。"),
            "too_large": (413, "文件超过 5 MiB 限制。"),
            "invalid_request": (400, "请检查文件名和目录。"),
            "quota_or_rate_limited": (429, "请检查存储配额或稍后重试。"),
        }.get(exc.code, (503, "Warehouse 暂时无法访问，请稍后重试。"))
        raise HTTPException(status, detail) from exc
    access.mark_access_success(resolved)
    db.commit()


@router.get("/entries", response_model=WarehouseBrowseResponse)
def list_directory_entries(
    kbid: KbId, authorizationid: GrantId, path: AssetPath,
    wallet: str = Depends(get_current_wallet), db: Session = Depends(get_db),
) -> WarehouseBrowseResponse:
    with _directory(db, wallet, kbid, authorizationid, path) as context:
        directory = normalize_authorized_path(path)
        entries = []
        for entry in store.list(context, directory):
            child = entry.reference.object_id.rstrip("/")
            if not authorized_path_root(child, [directory]) or child.rpartition("/")[0] != directory:
                continue
            entries.append(WarehouseEntry(
                path=child, name=entry.name, entry_type=entry.entry_type,
                size=entry.reference.size or 0, modified_at=entry.reference.modified_at,
            ))
        return WarehouseBrowseResponse(wallet_address=wallet, path=directory, entries=entries)


@router.get("/preview", response_model=WarehousePreviewResponse)
def preview_directory_file(
    kbid: KbId, authorizationid: GrantId, path: AssetPath,
    wallet: str = Depends(get_current_wallet), db: Session = Depends(get_db),
) -> WarehousePreviewResponse:
    with _directory(db, wallet, kbid, authorizationid, path) as context:
        if path.endswith("/") or path == context.credential_root:
            raise HTTPException(400, "请选择目录内的文件。")
        content = store.read(context, path)
        name = path.rsplit("/", 1)[-1]
        try:
            text = parser.parse(name, content)
        except Exception as exc:
            raise HTTPException(422, "无法预览该文件，请检查文件格式和内容。") from exc
        return WarehousePreviewResponse(
            path=path, file_name=name, file_type=infer_file_type(name), size=len(content), preview=text[:4000],
        )


@router.post("/files", response_model=UploadResponse, status_code=201)
def upload_directory_file(
    kbid: KbId, authorizationid: GrantId,
    target_dir: Annotated[str, Form(min_length=1, max_length=1024)], file: Annotated[UploadFile, File()],
    wallet: str = Depends(get_current_wallet), db: Session = Depends(get_db),
) -> UploadResponse:
    return save_directory_file(kbid, authorizationid, target_dir, file, wallet, db)


def save_directory_file(
    kbid: int, authorizationid: str, target_dir: str, file: UploadFile, wallet: str, db: Session,
    *, allow_identical: bool = False,
) -> UploadResponse:
    with _directory(db, wallet, kbid, authorizationid, target_dir, write=True) as context:
        directory = normalize_authorized_path(target_dir)
        name = file.filename or ""
        if not name or name != name.strip() or name in {".", ".."} or len(name) > 255 or any(
            char in "/\\" or ord(char) < 32 for char in name
        ) or len(directory) + len(name) + 1 > 1024:
            raise HTTPException(400, "请使用有效文件名。")
        content = file.file.read(store.MAX_WRITE_BYTES + 1)
        if not content:
            raise HTTPException(400, "不能上传空文件。")
        if len(content) > store.MAX_WRITE_BYTES:
            raise HTTPException(413, "单个文件不能超过 5 MiB。")
        try:
            asset = store.write(context, directory, name, content, content_type=file.content_type, overwrite=False)
        except AssetStoreError as exc:
            if not allow_identical or exc.code != "conflict":
                raise
            # A reviewed migration bundle can resume after an interrupted upload.
            path = f"{directory}/{name}"
            if store.read(context, path) != content:
                raise
            asset = store.stat(context, path)
        if asset.object_id != f"{directory}/{name}":
            raise AssetStoreError("upstream_error")
        record = UploadRecord(
            owner_wallet_address=wallet, warehouse_target_path=asset.object_id, file_name=name, size=len(content),
        )
        db.add(record)
        db.flush()
        return UploadResponse(warehouse_path=asset.object_id, file_name=name, size=len(content), uploaded_at=record.created_at)
