"""Verification records — one per pass (proposal gate and final gate)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base
from .task import _utcnow, new_id


class Verification(Base):
    __tablename__ = "verifications"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ver_"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False)
    proposal_id: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # "proposal" (after generation) or "final" (after impact analysis)
    stage: Mapped[str] = mapped_column(String(24), default="proposal", nullable=False)
    verdict: Mapped[str] = mapped_column(String(16), default="warn", nullable=False)  # pass | warn | fail
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # [{"id": "...", "label": "...", "passed": true, "detail": "..."}]
    checks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    task: Mapped["Task"] = relationship(back_populates="verifications")  # noqa: F821
