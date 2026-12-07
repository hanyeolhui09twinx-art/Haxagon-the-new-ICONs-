"""Task aggregate — the unit of work that survives interruption.

A Task is not a prompt. It owns its state: which stage finished, what evidence
was collected, which proposal and verification exist, and whether a human
approved the result. Because everything is a row in the database, a crash or a
shutdown never loses progress: the next run resumes at ``current_stage``.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Enum as SAEnum, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:24]
    return f"{prefix}{raw}" if prefix else raw


class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION_REQUESTED = "revision_requested"
    FAILED = "failed"


class StageName(str, enum.Enum):
    """Ordered pipeline stages (Core Loop)."""

    INTAKE = "intake"
    EVIDENCE = "evidence"
    PLAN = "plan"
    PROPOSAL = "proposal"
    VERIFICATION = "verification"
    SCENARIO_ANALYSIS = "scenario_analysis"
    FUTURE_IMPACT = "future_impact"
    FINAL_VERIFICATION = "final_verification"
    # The Learning ASI reads the recorded history here and proposes rule
    # candidates. It never activates one: the approval stage after it is where a
    # human decides, and only then does a rule join the active knowledge pack.
    LEARNING = "learning"
    APPROVAL = "approval"
    DONE = "done"


STAGE_ORDER: tuple[StageName, ...] = (
    StageName.INTAKE,
    StageName.EVIDENCE,
    StageName.PLAN,
    StageName.PROPOSAL,
    StageName.VERIFICATION,
    StageName.SCENARIO_ANALYSIS,
    StageName.FUTURE_IMPACT,
    StageName.FINAL_VERIFICATION,
    StageName.LEARNING,
    StageName.APPROVAL,
    StageName.DONE,
)

STAGE_LABELS: dict[str, str] = {
    StageName.INTAKE.value: "접수",
    StageName.EVIDENCE.value: "근거 수집",
    StageName.PLAN.value: "계획",
    StageName.PROPOSAL.value: "생성",
    StageName.VERIFICATION.value: "검증",
    StageName.SCENARIO_ANALYSIS.value: "산업·시나리오 분석",
    StageName.FUTURE_IMPACT.value: "장기 영향 분석",
    StageName.FINAL_VERIFICATION.value: "최종 검증",
    StageName.LEARNING.value: "학습·규칙 추출",
    StageName.APPROVAL.value: "승인 대기",
    StageName.DONE.value: "완료",
}


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("tsk_"))
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)

    domain: Mapped[str] = mapped_column(String(40), default="general", nullable=False)
    task_type: Mapped[str] = mapped_column(String(40), default="feature", nullable=False)
    priority: Mapped[str] = mapped_column(String(16), default="normal", nullable=False)

    status: Mapped[TaskStatus] = mapped_column(
        SAEnum(TaskStatus, native_enum=False, length=32, values_callable=lambda e: [m.value for m in e]),
        default=TaskStatus.PENDING,
        nullable=False,
    )
    current_stage: Mapped[str] = mapped_column(String(40), default=StageName.INTAKE.value, nullable=False)
    completed_stages: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    stage_log: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    constraints: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    success_criteria: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    engine: Mapped[str] = mapped_column(String(24), default="local", nullable=False)
    # Which orchestrator owns this task. The default is the user's personal
    # agent that composes specialized ASI modules (see services/asi_registry.py).
    orchestrator: Mapped[str] = mapped_column(
        String(64), default="personal-agent-orchestrator", nullable=False
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    run_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Set to True when a human asks for a revised proposal; the Coding ASI then
    # regenerates while evidence and plan are preserved.
    needs_proposal: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approval_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)

    evidence: Mapped[list["Evidence"]] = relationship(  # noqa: F821
        back_populates="task",
        cascade="all, delete-orphan",
        # citation_index is the tie-breaker: a whole evidence set is stamped with
        # one timestamp, so without it the read-back order (and the numbered
        # citations built from it) could differ from the order it was written in.
        order_by="Evidence.created_at, Evidence.citation_index",
    )
    plan_steps: Mapped[list["PlanStep"]] = relationship(  # noqa: F821
        back_populates="task", cascade="all, delete-orphan", order_by="PlanStep.order_index"
    )
    proposals: Mapped[list["Proposal"]] = relationship(  # noqa: F821
        back_populates="task", cascade="all, delete-orphan", order_by="Proposal.created_at"
    )
    verifications: Mapped[list["Verification"]] = relationship(  # noqa: F821
        back_populates="task", cascade="all, delete-orphan", order_by="Verification.created_at"
    )
    scenario_analyses: Mapped[list["ScenarioAnalysis"]] = relationship(  # noqa: F821
        back_populates="task", cascade="all, delete-orphan", order_by="ScenarioAnalysis.created_at"
    )
    future_impacts: Mapped[list["FutureImpact"]] = relationship(  # noqa: F821
        back_populates="task", cascade="all, delete-orphan", order_by="FutureImpact.created_at"
    )

    # ------------------------------------------------------------------
    @property
    def latest_proposal(self):
        return self.proposals[-1] if self.proposals else None

    @property
    def latest_analysis(self):
        return self.scenario_analyses[-1] if self.scenario_analyses else None

    @property
    def latest_impact(self):
        return self.future_impacts[-1] if self.future_impacts else None

    @property
    def latest_verification(self):
        return self.verifications[-1] if self.verifications else None

    @property
    def stage_label(self) -> str:
        return STAGE_LABELS.get(self.current_stage, self.current_stage)

    @property
    def scenario_analysis(self):
        """Latest scenario analysis, exposed for the API serializer."""
        return self.scenario_analyses[-1] if self.scenario_analyses else None

    @property
    def future_impact(self):
        """Latest long-term impact, exposed for the API serializer."""
        return self.future_impacts[-1] if self.future_impacts else None

    @property
    def asi_trace(self) -> list[dict]:
        """Aggregate which specialized ASI handled which stage of this task."""
        aggregated: dict[str, dict] = {}
        for entry in self.stage_log or []:
            asi_id = entry.get("asi_id")
            if not asi_id:
                continue
            record = aggregated.setdefault(
                asi_id,
                {
                    "asi_id": asi_id,
                    "asi_name": entry.get("asi_name", asi_id),
                    "stages": [],
                    "last_status": "completed",
                },
            )
            stage = entry.get("stage")
            if stage and stage not in record["stages"]:
                record["stages"].append(stage)
            record["last_status"] = entry.get("status", "completed")
        return list(aggregated.values())

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Task {self.id} {self.status.value} @{self.current_stage}>"
