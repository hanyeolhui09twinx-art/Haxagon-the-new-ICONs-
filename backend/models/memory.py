"""Append-only task memory events.

The summary of a task (``stage_log``, ``current_stage``, a one-line detail) is
what the Control Tower shows. It is deliberately short, which means it loses
context: which evidence titles were collected, what a verification check
actually said, why a human rejected the work.

``memory_events`` keeps the raw record instead. Every event is written once and
never updated or removed — the table is an append-only log, so a later query can
reconstruct context that any summary dropped. An FTS5 index over the same rows
(``memory_events_fts``, created in ``services/memory_index.py``) makes the log
searchable at query time in Korean text, and aggregation runs over the same
rows instead of a pre-computed rollup.

Append-only is enforced, not just documented: ORM ``before_update`` and
``before_delete`` hooks raise, so no code path can quietly rewrite history.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text, event as sa_event
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base
from .task import _utcnow, new_id


class MemoryEvent(Base):
    __tablename__ = "memory_events"

    id: Mapped[str] = mapped_column(String(48), primary_key=True, default=lambda: new_id("evt_"))
    # Deliberately not a foreign key: the log outlives the task row it describes.
    task_id: Mapped[str | None] = mapped_column(String(40), index=True, nullable=True)
    task_title: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    domain: Mapped[str] = mapped_column(String(40), default="general", nullable=False)

    # task_created | stage_completed | stage_failed | evidence_collected |
    # proposal_generated | verification_passed | verification_failed |
    # decision_approved | decision_rejected | decision_revision |
    # learning_extracted | rule_approved | rule_retired
    event_type: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    stage: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="recorded", nullable=False)
    actor: Mapped[str] = mapped_column(String(120), default="orchestrator", nullable=False)

    title: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Honesty field: "measured" when the row records something that really
    # happened (a task, a verification result, a human decision),
    # "heuristic" when it carries a projection or a guess.
    basis: Mapped[str] = mapped_column(String(16), default="measured", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<MemoryEvent {self.id} {self.event_type} {self.task_id}>"


def _reject_rewrite(*_args, **_kwargs):  # pragma: no cover - defensive branch
    raise RuntimeError(
        "memory_events는 append-only 로그입니다. 기존 사건을 수정하거나 삭제할 수 없습니다."
    )


sa_event.listen(MemoryEvent, "before_update", _reject_rewrite)
sa_event.listen(MemoryEvent, "before_delete", _reject_rewrite)
