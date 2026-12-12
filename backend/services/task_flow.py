"""One task flow, whether it is started from the UI, the CLI or an agent.

``POST /api/tasks`` and the command bus used to need the same three steps —
create, decide whether to run, and notice that the request is too vague to run.
Duplicating them is how two surfaces end up disagreeing about what "start"
means, so the steps live here once.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from ..models import Task, TaskStatus
from ..schemas.task import TaskCreate
from ..security import intent_gate
from . import preflight, sovereignty_service, task_service
from .orchestrator import PersonalAgentOrchestrator


@dataclass(frozen=True)
class CreateOutcome:
    """What happened to a task request, in a shape both surfaces can return."""

    task: Task | None
    message: str
    created: bool
    clarification: dict[str, Any] | None = None
    #: Set when the authorization gate refused the request before a task
    #: existed. The caller returns this to the person; nothing was stored.
    blocked: intent_gate.GateRefusal | None = None


def create_task(db: Session, payload: TaskCreate) -> CreateOutcome:
    """Create a task; run it only when it is clear enough to run.

    A request that needs clarification is *not* stored. Storing it would leave a
    half-question in the operator's list and invite someone to press "run" on it
    later, which is the same guess with an extra click.

    The authorization gate is asked first: a request that *is* a forbidden
    action must be refused here, not turned into a plan that ends on an
    approval card.
    """
    refusal = intent_gate.precheck(db, payload)
    if refusal is not None:
        return CreateOutcome(
            task=None,
            message=refusal.message,
            created=False,
            blocked=refusal,
        )

    clarity = preflight.check(payload)
    if clarity.needed:
        return CreateOutcome(
            task=None,
            message=f"{clarity.reason} 답을 반영해 다시 맡겨 주세요.",
            created=False,
            clarification=clarity.as_dict(),
        )

    task = task_service.create_task(db, payload)
    if not payload.auto_run:
        return CreateOutcome(task=task, message="과업이 접수되었습니다.", created=True)

    always_confirm = sovereignty_service.approval_policy(db) == "always_confirm"
    if always_confirm:
        return CreateOutcome(
            task=task,
            message="자율성 설정에 따라 확인을 기다리고 있습니다. ‘계속하기’를 누르면 시작합니다.",
            created=True,
        )

    task = PersonalAgentOrchestrator(db, task).run()
    message = (
        "파이프라인이 승인 게이트에 도착했습니다."
        if task.status == TaskStatus.AWAITING_APPROVAL
        else f"파이프라인 실행 결과: {task.status.value}"
    )
    return CreateOutcome(task=task, message=message, created=True)


__all__ = ["CreateOutcome", "create_task"]
