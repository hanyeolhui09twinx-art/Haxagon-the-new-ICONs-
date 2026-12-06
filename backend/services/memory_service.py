"""Task Memory and the Evidence Cache.

Every finished task leaves two reusable assets behind:

* **Task Memory** — what was decided in this domain, and how verification
  scored it. Later tasks receive that as an evidence row, so the agent starts
  from the user's own history instead of a blank page.
* **Evidence Cache** — the curated knowledge items that recur across tasks.
  Reuse is measured (not assumed) and surfaced on the dashboard.

The effect is compounding: more tasks → richer memory → better first drafts
and fewer repeated checks. It is *not* lock-in: the memory is a SQLite table
the user can read, copy, or delete.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from ..models import Evidence, Task, TaskStatus

MAX_MEMORY_TASKS = 8


def decided_tasks(db: Session, task: Task) -> list[Task]:
    """Prior decided tasks in the same domain, newest first."""
    return list(
        db.scalars(
            select(Task)
            .where(
                Task.id != task.id,
                Task.domain == task.domain,
                Task.status.in_([TaskStatus.APPROVED, TaskStatus.REJECTED]),
            )
            .order_by(Task.decided_at.desc())
            .limit(MAX_MEMORY_TASKS)
        )
    )


def memory_snapshot(db: Session, task: Task) -> dict[str, Any]:
    prior = decided_tasks(db, task)
    approved = [item for item in prior if item.status is TaskStatus.APPROVED]
    rejected = [item for item in prior if item.status is TaskStatus.REJECTED]

    scores = [
        float(item.confidence)
        for item in prior
        if item.confidence is not None and item.confidence > 0
    ]
    average_confidence = round(sum(scores) / len(scores), 3) if scores else 0.0

    reused = reused_evidence_count(db)
    return {
        "task_id": task.id,
        "domain": task.domain,
        "prior_tasks": len(prior),
        "approved": len(approved),
        "rejected_count": len(rejected),
        "average_confidence": average_confidence,
        "reused_evidence_count": reused,
        "approved_titles": [item.title for item in approved[:5]],
        "rejected_tasks": rejected,
    }


def reused_evidence_count(db: Session) -> int:
    """Knowledge items that appear in more than one task's evidence set."""
    rows = db.execute(
        select(Evidence.title, func.count(distinct(Evidence.task_id)).label("tasks"))
        .group_by(Evidence.title)
        .having(func.count(distinct(Evidence.task_id)) > 1)
    ).all()
    return int(sum(row.tasks - 1 for row in rows))


def memory_evidence_draft(db: Session, task: Task) -> dict[str, Any] | None:
    """Turn the user's own history into a citable evidence row.

    Returns None on the first task in a domain, so nothing is invented when
    there is no history to draw on.
    """
    snapshot = memory_snapshot(db, task)
    if snapshot["prior_tasks"] == 0:
        return None

    approved = snapshot["approved_titles"]
    rejected = snapshot["rejected_tasks"]
    rejected_titles = [item.title for item in rejected[:3]]

    excerpt_bits = [
        f"{snapshot['domain']} 도메인 선행 결정 {snapshot['prior_tasks']}건",
        f"승인 {snapshot['approved']} · 거절 {snapshot['rejected_count']}",
    ]
    if snapshot["average_confidence"]:
        excerpt_bits.append(f"평균 확신도 {snapshot['average_confidence']:.2f}")

    content_lines = ["이 사용자의 로컬 과업 기록에서 추출했습니다."]
    if approved:
        content_lines.append("승인된 과업: " + ", ".join(approved))
    if rejected_titles:
        content_lines.append("거절된 과업: " + ", ".join(rejected_titles))
    content_lines.append(
        "선행 결정을 반복 검토하지 않도록, 같은 도메인의 검증 점수와 승인 여부를 참고한다."
    )

    return {
        "title": f"과업 메모리: {snapshot['domain']} 도메인 선행 결정",
        "source": "HAXAGON Task Memory (로컬 SQLite)",
        "source_type": "telemetry",
        "source_reference": (
            f"sqlite://data/haxagon.db#tasks?domain={snapshot['domain']}"
            "&status=approved,rejected"
        ),
        "confidence": 0.75,
        "excerpt": " · ".join(excerpt_bits),
        "content": "\n".join(content_lines),
        "uri": None,
        "tags": ["task_memory", "history", task.domain],
        "is_simulated": False,
    }


def dashboard_counts(db: Session) -> dict[str, int]:
    decided = db.scalar(
        select(func.count(Task.id)).where(
            Task.status.in_([TaskStatus.APPROVED, TaskStatus.REJECTED])
        )
    ) or 0
    return {
        "decided_tasks": int(decided),
        "reused_evidence_count": reused_evidence_count(db),
    }
