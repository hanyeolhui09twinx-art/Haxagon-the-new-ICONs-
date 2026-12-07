"""Learned rules — the human-approval gate of the Learning ASI.

A Learning ASI that edits its own knowledge pack is a liability: one bad
generalisation becomes policy for every later task, and nothing in the record
says who allowed it. So the split is deliberate:

* ``extract`` only ever writes rows with ``status="pending"``.
* ``pending`` rows are invisible to the pipeline. They change nothing.
* Only an explicit human decision (``active``) makes a rule part of the active
  knowledge pack, and that decision is stored with who, when and why.
* ``retired`` rows stay in the table: retiring is a decision too, and it must be
  reviewable rather than deleted.

Each row carries the Evidence → Scenario → Recommendation contract, plus the
honesty fields the charter asks for: how many real decisions support it
(measured) and that the projection built on top of them is a heuristic.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base
from .task import _utcnow, new_id

RULE_STATUSES = ("pending", "active", "retired")
RULE_TYPES = ("prefer", "avoid", "require_check", "caution")
RULE_KINDS = (
    "constraint_preference",
    "parameter_preference",
    "rejection_reason",
    "verification_gate",
    "stage_failure",
)


class KnowledgeRule(Base):
    """One learned rule, in one of three states: pending → active → retired."""

    __tablename__ = "learning_rules"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rul_"))
    # Stable content key so re-extraction updates a candidate instead of
    # duplicating it: "constraint:backend:외부 인증 SaaS 사용 금지".
    key: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)

    kind: Mapped[str] = mapped_column(String(40), default="constraint_preference", nullable=False)
    rule_type: Mapped[str] = mapped_column(String(24), default="prefer", nullable=False)
    scope_domain: Mapped[str | None] = mapped_column(String(40), nullable=True)
    statement: Mapped[str] = mapped_column(Text, default="", nullable=False)

    status: Mapped[str] = mapped_column(String(16), default="pending", index=True, nullable=False)

    # --- honesty fields --------------------------------------------------
    # basis: what the evidence is. "measured" = the user's own recorded
    # decisions / verification rows / execution events.
    basis: Mapped[str] = mapped_column(String(16), default="measured", nullable=False)
    # projection: what the scenario and expected effect are. Always heuristic.
    projection: Mapped[str] = mapped_column(String(16), default="heuristic", nullable=False)
    support_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    approved_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # How the confidence was computed, so nobody has to guess whether 0.53 came
    # from a statistical bound or from a hand-picked number.
    confidence_method: Mapped[str] = mapped_column(
        String(48), default="wilson_lower_bound_90", nullable=False
    )

    # Evidence → Scenario → Recommendation, stored as the exact shapes the API
    # returns, so a stored rule and a served rule cannot drift apart.
    evidence: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    scenario: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    recommendation: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    source_event_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    # Written by the extractor, never by a human decision.
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)

    # Written only by the human gate.
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # How often an active rule was actually handed to the pipeline.
    applied_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<KnowledgeRule {self.id} {self.status} {self.key}>"
