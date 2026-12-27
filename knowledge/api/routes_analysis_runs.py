from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
import json
import time
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.adapters.warehouse_assets import build_warehouse_asset_store
from knowledge.api.deps import get_current_wallet
from knowledge.db.session import SessionLocal, get_db
from knowledge.models import AgentRun, AgentRunArtifact, AgentRunEvent, ServicePrincipal
from knowledge.schemas.agent_runs import AgentRunArtifactRead, AgentRunEventRead, AgentRunRead, SpreadsheetAnalysisConstraints
from knowledge.ports.storage import AssetStoreError
from knowledge.services.agent_run_manifests import AgentRunManifestService
from knowledge.services.agent_runs import AgentRunConflictError, AgentRunService
from knowledge.services.service_principals import ServicePrincipalService
from knowledge.services.warehouse_access import WarehouseAccessService, WarehousePermissionError


public_router = APIRouter(tags=["analysis_runs"])
agent_run_service = AgentRunService()
manifest_service = AgentRunManifestService()
principal_service = ServicePrincipalService()
warehouse_access_service = WarehouseAccessService()
asset_store = build_warehouse_asset_store(warehouse_access_service.warehouse_gateway)


class AnalysisRunCreateRequest(BaseModel):
    kb_id: int = Field(ge=1)
    warehouse_authorization_id: str = Field(min_length=8, max_length=64)
    warehouse_path: str = Field(min_length=1, max_length=1024)
    intent: str = Field(min_length=1, max_length=4000)
    constraints: SpreadsheetAnalysisConstraints = Field(default_factory=SpreadsheetAnalysisConstraints)


def _analysis_principal(db: Session, wallet_address: str) -> ServicePrincipal:
    principal = db.scalar(
        select(ServicePrincipal)
        .where(ServicePrincipal.owner_wallet_address == wallet_address)
        .where(ServicePrincipal.service_id == "knowledge-analysis")
    )
    if principal is not None:
        return principal
    principal, _ = principal_service.create_principal(
        db,
        wallet_address,
        service_id="knowledge-analysis",
        display_name="Knowledge analysis",
    )
    return principal


@public_router.post("/api/v2/public/analyses", response_model=AgentRunRead)
def create_my_analysis_run(
    payload: AnalysisRunCreateRequest,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> AgentRunRead:
    try:
        run = agent_run_service.create_run(
            db,
            _analysis_principal(db, wallet_address),
            run_type="spreadsheet_analysis",
            warehouse_kb_id=payload.kb_id,
            warehouse_authorization_id=payload.warehouse_authorization_id,
            inputs=[{"kind": "warehouse_asset", "warehousePath": payload.warehouse_path, "role": "source"}],
            metadata={"intent": payload.intent, "constraints": payload.constraints.model_dump(exclude_none=True), "created_via": "analyses"},
        )
        return manifest_service.sync(db, run)
    except WarehousePermissionError as exc:
        raise HTTPException(403, "分析需要有效的目录读写授权，请重新连接该目录。") from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@public_router.get("/api/v2/public/analyses", response_model=list[AgentRunRead])
def list_my_analysis_runs(
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> list[AgentRunRead]:
    return list(
        db.scalars(
            select(AgentRun)
            .where(AgentRun.owner_wallet_address == wallet_address)
            .where(AgentRun.run_type == "spreadsheet_analysis")
            .order_by(AgentRun.created_at.desc())
        ).all()
    )


@public_router.get("/api/v2/public/analyses/{runid}", response_model=AgentRunRead)
def get_my_analysis_run(
    runid: str,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> AgentRunRead:
    run = db.get(AgentRun, runid)
    if run is None or run.owner_wallet_address != wallet_address or run.run_type != "spreadsheet_analysis":
        raise HTTPException(status_code=404, detail="analysis run not found")
    return run


@public_router.post("/api/v2/public/analyses/{runid}:cancel", response_model=AgentRunRead)
def cancel_my_analysis_run(
    runid: str,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> AgentRunRead:
    run = _owned_run_or_404(db, wallet_address, runid)
    principal = db.get(ServicePrincipal, run.service_principal_id)
    if principal is None:
        raise HTTPException(status_code=404, detail="analysis run not found")
    try:
        cancelled = agent_run_service.finish_run(db, principal, run.id, "cancelled")
        return manifest_service.sync(db, cancelled)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@public_router.post("/api/v2/public/analyses/{runid}:retry", response_model=AgentRunRead)
def retry_my_analysis_run(
    runid: str,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> AgentRunRead:
    run = _owned_run_or_404(db, wallet_address, runid)
    principal = db.get(ServicePrincipal, run.service_principal_id)
    if principal is None:
        raise HTTPException(status_code=404, detail="analysis run not found")
    try:
        retried = agent_run_service.retry_run(db, principal, run.id)
        return manifest_service.sync(db, retried)
    except WarehousePermissionError as exc:
        raise HTTPException(403, "分析需要有效的目录读写授权，请重新连接该目录。") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AgentRunConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _owned_run_or_404(db: Session, wallet_address: str, runid: str) -> AgentRun:
    run = db.get(AgentRun, runid)
    if run is None or run.owner_wallet_address != wallet_address or run.run_type != "spreadsheet_analysis":
        raise HTTPException(status_code=404, detail="analysis run not found")
    return run


@public_router.get("/api/v2/public/analyses/{runid}/events", response_model=list[AgentRunEventRead])
def list_my_analysis_events(runid: str, after: int = 0, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> list[AgentRunEventRead]:
    _owned_run_or_404(db, wallet_address, runid)
    return list(db.scalars(select(AgentRunEvent).where(AgentRunEvent.run_id == runid).where(AgentRunEvent.sequence > max(0, after)).order_by(AgentRunEvent.sequence.asc())).all())


@public_router.get("/api/v2/public/analyses/{runid}/events:stream")
def stream_my_analysis_events(runid: str, after: int = 0, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> StreamingResponse:
    _owned_run_or_404(db, wallet_address, runid)
    def generate():
        cursor = max(0, after)
        while True:
            session = SessionLocal()
            try:
                run = session.get(AgentRun, runid)
                if run is None or run.owner_wallet_address != wallet_address:
                    return
                events = list(session.scalars(select(AgentRunEvent).where(AgentRunEvent.run_id == runid).where(AgentRunEvent.sequence > cursor).order_by(AgentRunEvent.sequence.asc())).all())
                for event in events:
                    cursor = event.sequence
                    payload = AgentRunEventRead.model_validate(event).model_dump(mode="json")
                    yield f"id: {event.sequence}\nevent: {event.event_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if run.status in {"completed", "failed", "cancelled"}:
                    return
            finally:
                session.close()
            yield ": keep-alive\n\n"
            time.sleep(1)
    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@public_router.get("/api/v2/public/analyses/{runid}/artifacts", response_model=list[AgentRunArtifactRead])
def list_my_analysis_artifacts(runid: str, wallet_address: str = Depends(get_current_wallet), db: Session = Depends(get_db)) -> list[AgentRunArtifactRead]:
    _owned_run_or_404(db, wallet_address, runid)
    return list(db.scalars(select(AgentRunArtifact).where(AgentRunArtifact.run_id == runid).order_by(AgentRunArtifact.created_at.asc(), AgentRunArtifact.id.asc())).all())


@public_router.get("/api/v2/public/analyses/{runid}/artifacts/{artifactid}:download")
def download_my_analysis_artifact(
    runid: str,
    artifactid: int,
    wallet_address: str = Depends(get_current_wallet),
    db: Session = Depends(get_db),
) -> Response:
    run = _owned_run_or_404(db, wallet_address, runid)
    artifact = db.get(AgentRunArtifact, artifactid)
    if artifact is None or artifact.run_id != run.id:
        raise HTTPException(status_code=404, detail="analysis artifact not found")
    try:
        resolved = warehouse_access_service.resolve_run_access(db, run, artifact.warehouse_path)
        content = asset_store.read(
            warehouse_access_service.asset_context(wallet_address, resolved),
            artifact.warehouse_path,
        )
        warehouse_access_service.mark_access_success(resolved)
        db.commit()
    except WarehousePermissionError as exc:
        raise HTTPException(403, "原目录授权已失效，无法下载本次分析结果。") from exc
    except AssetStoreError as exc:
        status = {"permission_denied": 403, "not_found": 404, "too_large": 413}.get(exc.code, 503)
        raise HTTPException(status, "无法下载分析结果，请检查目录授权和文件。") from exc
    except Exception as exc:  # noqa: BLE001
        if "resolved" in locals() and warehouse_access_service.is_auth_error(exc):
            warehouse_access_service.mark_access_invalid(resolved)
            db.commit()
        raise HTTPException(status_code=400, detail=f"unable to download analysis artifact: {exc}") from exc
    safe_name = quote(artifact.file_name, safe="")
    return Response(
        content=content,
        media_type=artifact.content_type or "application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}"},
    )
