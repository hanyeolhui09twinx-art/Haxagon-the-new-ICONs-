"""Plan steps and generated proposals."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base
from .task import _utcnow, new_id


class PlanStep(Base):
    """One ordered step of the execution plan (persisted before generation)."""

    __tablename__ = "plan_steps"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("pln_"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False)

    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    estimated_effort: Mapped[str] = mapped_column(String(40), default="1d", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="planned", nullable=False)

    task: Mapped["Task"] = relationship(back_populates="plan_steps")  # noqa: F821


class Proposal(Base):
    """A generated artifact: the code / design the loop produced."""

    __tablename__ = "proposals"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("prp_"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False)

    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    approach: Mapped[str] = mapped_column(Text, default="", nullable=False)

    # [{"path": "...", "language": "python", "code": "...", "purpose": "..."}]
    artifacts: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    risks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    engine: Mapped[str] = mapped_column(String(24), default="local", nullable=False)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    task: Mapped["Task"] = relationship(back_populates="proposals")  # noqa: F821
