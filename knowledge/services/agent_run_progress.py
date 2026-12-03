from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from knowledge.models import AgentRun, AgentRunEvent, AgentRunStep
from knowledge.utils.time import utc_now


class AgentRunProgressService:
    def fail_run(
        self,
        db: Session,
        run_id: str,
        message: str,
        *,
        retryable: bool = False,
        stale_before: datetime | None = None,
    ) -> bool:
        statement = update(AgentRun).where(AgentRun.id == run_id).where(AgentRun.status == "running")
        if stale_before is not None:
            statement = statement.where(func.coalesce(AgentRun.heartbeat_at, AgentRun.started_at) < stale_before)
        finished_at = utc_now()
        result = db.execute(
            statement.values(
                status="failed",
                error_summary=message[:2000],
                finished_at=finished_at,
                manifest_sync_status="pending",
            ).execution_options(synchronize_session=False)
        )
        if (result.rowcount or 0) != 1:
            db.rollback()
            return False
        db.execute(
            update(AgentRunStep)
            .where(AgentRunStep.run_id == run_id)
            .where(AgentRunStep.status == "running")
            .values(status="failed", error_summary=message[:2000], finished_at=finished_at)
        )
        self.event(
            db,
            run_id,
            "run.failed",
            stage="failed",
            progress=100,
            message=message,
            retryable=retryable,
            commit=False,
        )
        db.commit()
        return True

    def event(
        self,
        db: Session,
        run_id: str,
        event_type: str,
        *,
        stage: str = "",
        progress: int = 0,
        message: str = "",
        retryable: bool = False,
        payload: dict | None = None,
        commit: bool = True,
    ) -> AgentRunEvent:
        db.flush()
        run_status = db.scalar(select(AgentRun.status).where(AgentRun.id == run_id).with_for_update())
        if run_status is None:
            raise LookupError("agent run not found")
        expected_status = {
            "run.queued": "queued",
            "run.started": "running",
            "run.progress": "running",
            "run.completed": "completed",
            "run.failed": "failed",
            "run.cancelled": "cancelled",
        }.get(event_type)
        if expected_status is not None and run_status != expected_status:
            raise ValueError(f"cannot append {event_type} event while run is {run_status}")
        sequence = int(db.scalar(select(func.max(AgentRunEvent.sequence)).where(AgentRunEvent.run_id == run_id)) or 0) + 1
        item = AgentRunEvent(
            run_id=run_id,
            sequence=sequence,
            event_type=str(event_type or "progress")[:64],
            stage=str(stage or "")[:64],
            progress=max(0, min(100, int(progress))),
            message=str(message or "")[:500],
            retryable=bool(retryable),
            payload_json=dict(payload or {}),
        )
        db.add(item)
        if commit:
            db.commit()
            db.refresh(item)
        return item

    def start_step(self, db: Session, run_id: str, step_type: str) -> AgentRunStep:
        run_status = db.scalar(select(AgentRun.status).where(AgentRun.id == run_id).with_for_update())
        if run_status is None:
            raise LookupError("agent run not found")
        if run_status != "running":
            raise ValueError(f"cannot start {step_type} step while run is {run_status}")
        sequence = int(db.scalar(select(func.max(AgentRunStep.sequence)).where(AgentRunStep.run_id == run_id)) or 0) + 1
        item = AgentRunStep(run_id=run_id, sequence=sequence, step_type=step_type, status="running")
        db.add(item)
        db.commit()
        db.refresh(item)
        return item

    @staticmethod
    def finish_step(db: Session, step: AgentRunStep, *, metrics: dict | None = None) -> AgentRunStep:
        finished_at = utc_now()
        result = db.execute(
            update(AgentRunStep)
            .where(AgentRunStep.id == step.id)
            .where(AgentRunStep.status == "running")
            .where(
                AgentRunStep.run_id.in_(
                    select(AgentRun.id).where(AgentRun.id == step.run_id).where(AgentRun.status == "running")
                )
            )
            .values(status="completed", metrics_json=dict(metrics or {}), error_summary="", finished_at=finished_at)
            .execution_options(synchronize_session=False)
        )
        if (result.rowcount or 0) != 1:
            db.rollback()
            db.refresh(step)
            if step.status in {"completed", "cancelled", "failed"}:
                return step
            raise ValueError("analysis step cannot complete after its run has stopped")
        db.commit()
        db.refresh(step)
        return step

    @staticmethod
    def fail_step(db: Session, step: AgentRunStep, exc: Exception) -> AgentRunStep:
        result = db.execute(
            update(AgentRunStep)
            .where(AgentRunStep.id == step.id)
            .where(AgentRunStep.status == "running")
            .where(
                AgentRunStep.run_id.in_(
                    select(AgentRun.id).where(AgentRun.id == step.run_id).where(AgentRun.status == "running")
                )
            )
            .values(
                status="failed",
                error_summary=(str(exc).strip() or exc.__class__.__name__)[:2000],
                finished_at=utc_now(),
            )
            .execution_options(synchronize_session=False)
        )
        if (result.rowcount or 0) != 1:
            db.rollback()
            db.refresh(step)
            if step.status in {"completed", "cancelled", "failed"}:
                return step
            raise ValueError("analysis step cannot fail after its run has stopped")
        db.commit()
        db.refresh(step)
        return step
