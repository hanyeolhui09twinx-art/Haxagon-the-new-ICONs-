"""Task endpoints — the Control Tower's API surface."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import TaskStatus
from ..schemas.task import (
    ApprovalRequest,
    RunResponse,
    TaskCreate,
    TaskDetail,
    TaskSummary,
)
from ..security.auth import require_api_auth
from ..security.custos_gate import record_human_decision
from ..services import task_flow, task_service
from ..services.orchestrator import PersonalAgentOrchestrator, decide

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _detail(task) -> TaskDetail:
    return TaskDetail.model_validate(task)


@router.post(
    "",
    response_model=RunResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_api_auth)],
)
def create_task(
    payload: TaskCreate,
    response: Response,
    db: Session = Depends(get_db),
) -> RunResponse:
    outcome = task_flow.create_task(db, payload)
    if not outcome.created:
        # 202: nothing was stored and nothing ran. The body carries the questions
        # that would let the next attempt run.
        response.status_code = status.HTTP_202_ACCEPTED
        return RunResponse(
            ok=True,
            message=outcome.message,
            task=None,
            status="needs_clarification",
            clarification=outcome.clarification,
        )
    if outcome.task is None:  # pragma: no cover - a created outcome always carries one
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "과업 생성 결과가 비어 있습니다.")
    return RunResponse(
        ok=outcome.task.status != TaskStatus.FAILED,
        message=outcome.message,
        task=_detail(outcome.task),
    )


@router.get("", response_model=list[TaskSummary])
def list_tasks(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[TaskSummary]:
    if status_filter:
        try:
            TaskStatus(status_filter)
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"알 수 없는 상태: {status_filter}") from exc
    tasks = task_service.list_tasks(db, status=status_filter, limit=limit, offset=offset)
    return [TaskSummary.model_validate(task) for task in tasks]


@router.get("/{task_id}", response_model=TaskDetail)
def get_task(task_id: str, db: Session = Depends(get_db)) -> TaskDetail:
    task = task_service.get_task(db, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "과업을 찾을 수 없습니다.")
    return _detail(task)


@router.post(
    "/{task_id}/run",
    response_model=RunResponse,
    dependencies=[Depends(require_api_auth)],
)
def run_task(task_id: str, db: Session = Depends(get_db)) -> RunResponse:
    task = task_service.get_task(db, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "과업을 찾을 수 없습니다.")
    if task.status in {TaskStatus.APPROVED, TaskStatus.REJECTED}:
        raise HTTPException(status.HTTP_409_CONFLICT, "이미 종료된 과업입니다.")
    task = PersonalAgentOrchestrator(db, task).run()
    return RunResponse(
        ok=task.status != TaskStatus.FAILED,
        message=f"{task.current_stage} 단계 · {task.status.value}",
        task=_detail(task),
    )


@router.post(
    "/{task_id}/decision",
    response_model=RunResponse,
    dependencies=[Depends(require_api_auth)],
)
def decide_task(task_id: str, payload: ApprovalRequest, db: Session = Depends(get_db)) -> RunResponse:
    task = task_service.get_task(db, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "과업을 찾을 수 없습니다.")
    try:
        task = decide(
            db,
            task,
            decision=payload.decision,
            note=payload.note,
            approver=payload.approver,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    # The operator's decision joins the same hash-chained audit log as the
    # agent's gated actions, so one history answers "who allowed this".
    record_human_decision(
        db,
        actor=payload.approver,
        action="decide_task",
        resource=f"task:{task.id}",
        decision={"approve": "APPROVED", "reject": "REJECTED", "revision": "REVISION_REQUESTED"}[
            payload.decision
        ],
        reason=payload.note,
    )

    message = {
        "approve": "승인되었습니다.",
        "reject": "거절되었습니다.",
        "revision": "수정 요청을 기록하고 코딩 ASI가 다시 생성했습니다.",
    }[payload.decision]

    if payload.decision == "revision":
        task = PersonalAgentOrchestrator(db, task).run()
        message = "수정 제안이 생성되어 다시 승인 게이트에 도착했습니다."

    return RunResponse(ok=True, message=message, task=_detail(task))


@router.get("/{task_id}/export")
def export_task(task_id: str, db: Session = Depends(get_db)) -> JSONResponse:
    """Full, portable JSON record: evidence, checks, decisions, citations.

    This is the zero-lock-in path: a team can archive or migrate a decision
    without asking HAXAGON for anything.
    """
    task = task_service.get_task(db, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "과업을 찾을 수 없습니다.")
    detail = _detail(task)
    payload = {
        "schema": "haxagon.task.v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "task": detail.model_dump(mode="json"),
    }
    return JSONResponse(
        payload,
        headers={"Content-Disposition": f'attachment; filename="haxagon-{task.id}.json"'},
    )


@router.delete(
    "/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_api_auth)],
)
def delete_task(task_id: str, db: Session = Depends(get_db)) -> None:
    task = task_service.get_task(db, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "과업을 찾을 수 없습니다.")
    task_service.delete_task(db, task)
    record_human_decision(
        db,
        actor="operator",
        action="delete_task",
        resource=f"task:{task_id}",
        decision="DELETED",
        reason="UI에서 과업을 삭제했습니다.",
    )
