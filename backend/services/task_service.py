"""Database operations for tasks: creation, lookup, stats, stage bookkeeping.

Persistence is the whole point of the Task-Driven principle, so this module
never keeps progress in memory: every helper commits before returning.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    Evidence,
    FutureImpact,
    Proposal,
    ScenarioAnalysis,
    Task,
    TaskStatus,
    Verification,
)
from ..schemas.task import TaskCreate
from ..services.asi_registry import stage_owner
from ..models.task import STAGE_LABELS, StageName


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_task(db: Session, payload: TaskCreate) -> Task:
    task = Task(
        title=payload.title.strip(),
        description=payload.description.strip(),
        domain=payload.domain,
        task_type=payload.task_type,
        priority=payload.priority,
        constraints=list(payload.constraints),
        success_criteria=list(payload.success_criteria),
        status=TaskStatus.PENDING,
        current_stage=StageName.INTAKE.value,
        completed_stages=[],
        stage_log=[
            {
                "stage": StageName.INTAKE.value,
                "label": STAGE_LABELS[StageName.INTAKE.value],
                "status": "completed",
                **stage_owner(StageName.INTAKE.value),
                "at": _now().isoformat(),
                "detail": "과업이 퍼스널 AI 에이전트에 접수되었습니다.",
                "duration_ms": 0,
            }
        ],
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def get_task(db: Session, task_id: str) -> Task | None:
    return db.get(Task, task_id)


def list_tasks(
    db: Session,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Task]:
    stmt = select(Task).order_by(Task.created_at.desc()).limit(min(limit, 200)).offset(offset)
    if status:
        stmt = stmt.where(Task.status == TaskStatus(status))
    return list(db.scalars(stmt))


def delete_task(db: Session, task: Task) -> None:
    db.delete(task)
    db.commit()


def record_stage(
    db: Session,
    task: Task,
    stage: str,
    *,
    status: str = "completed",
    detail: str = "",
    duration_ms: int | None = None,
) -> None:
    owner = stage_owner(stage)
    task.stage_log = list(task.stage_log or []) + [
        {
            "stage": stage,
            "label": STAGE_LABELS.get(stage, stage),
            **owner,
            "status": status,
            "at": _now().isoformat(),
            "detail": detail,
            "duration_ms": duration_ms,
        }
    ]
    if status == "completed" and stage not in (task.completed_stages or []):
        task.completed_stages = list(task.completed_stages or []) + [stage]


def set_stage(db: Session, task: Task, stage: str) -> None:
    task.current_stage = stage
    task.updated_at = _now()


def record_failure(db: Session, task: Task, stage: str, exc: Exception) -> None:
    owner = stage_owner(stage)
    task.status = TaskStatus.FAILED
    task.error = f"{type(exc).__name__}: {exc}"
    task.stage_log = list(task.stage_log or []) + [
        {
            "stage": stage,
            "label": STAGE_LABELS.get(stage, stage),
            **owner,
            "status": "failed",
            "at": _now().isoformat(),
            "detail": task.error,
            "duration_ms": None,
        }
    ]
    db.commit()


def stats(db: Session) -> dict:
    total = db.scalar(select(func.count(Task.id))) or 0
    pending = db.scalar(
        select(func.count(Task.id)).where(Task.status == TaskStatus.AWAITING_APPROVAL)
    ) or 0
    active = db.scalar(
        select(func.count(Task.id)).where(Task.status.in_([TaskStatus.PENDING, TaskStatus.RUNNING]))
    ) or 0
    approved = db.scalar(
        select(func.count(Task.id)).where(Task.status == TaskStatus.APPROVED)
    ) or 0
    rejected = db.scalar(
        select(func.count(Task.id)).where(Task.status == TaskStatus.REJECTED)
    ) or 0
    proposals = db.scalar(select(func.count(Proposal.id))) or 0
    evidence_count = db.scalar(select(func.count(Evidence.id))) or 0
    analysis_count = db.scalar(select(func.count(ScenarioAnalysis.id))) or 0

    final_scores = list(
        db.scalars(select(Verification.score).where(Verification.stage == "final"))
    )
    proposal_scores = list(
        db.scalars(select(Verification.score).where(Verification.stage == "proposal"))
    )
    scored = final_scores or proposal_scores
    average_score = round(sum(scored) / len(scored), 3) if scored else 0.0

    decided = approved + rejected
    approval_rate = round(approved / decided, 3) if decided else 0.0
    # Reliability blends "did a human accept it" with "did verification pass".
    reliability = round((approval_rate * 0.5 + average_score * 0.5) * 100, 1) if decided else round(average_score * 100, 1)

    from .evidence_cache_service import total_hits
    from .memory_service import dashboard_counts

    memory = dashboard_counts(db)

    return {
        "total_tasks": total,
        "pending_approvals": pending,
        "active_tasks": active,
        "generated_proposals": proposals,
        "approved_tasks": approved,
        "rejected_tasks": rejected,
        "reliability_score": reliability,
        "average_verification_score": average_score,
        "evidence_count": evidence_count,
        "analysis_count": analysis_count,
        "decided_tasks": memory["decided_tasks"],
        "reused_evidence_count": memory["reused_evidence_count"],
        "cache_hits": total_hits(db),
    }


def latest_impact(db: Session, task_id: str) -> FutureImpact | None:
    return db.scalars(
        select(FutureImpact)
        .where(FutureImpact.task_id == task_id)
        .order_by(FutureImpact.created_at.desc())
        .limit(1)
    ).first()
