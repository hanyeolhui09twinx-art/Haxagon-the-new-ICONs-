"""Evidence — every downstream claim must point back to one of these rows."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base
from .task import _utcnow, new_id


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("evd_"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False)

    title: Mapped[str] = mapped_column(String(240), nullable=False)
    source: Mapped[str] = mapped_column(String(240), nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), default="expert_opinion", nullable=False)
    # Verifiable pointer: a repo path with a JSON anchor, a task field, or a
    # local table. Never a bare claim.
    source_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # [1], [2], ... within the task, assigned when evidence is collected.
    citation_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.6, nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    uri: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    # True when the row is produced by the built-in offline knowledge pack
    # rather than a measured/live source. The UI shows this explicitly.
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # True when the content came from the cross-task Evidence Cache.
    from_cache: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    task: Mapped["Task"] = relationship(back_populates="evidence")  # noqa: F821

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Evidence {self.id} {self.title[:30]!r}>"
