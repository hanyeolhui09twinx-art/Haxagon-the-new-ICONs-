"""Task API schemas: create, summary, detail, approval."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .evidence import EvidenceOut
from .proposal import PlanStepOut, ProposalOut
from .scenario_analysis import FutureImpactOut, ScenarioAnalysisDetailResponse
from .verification import VerificationOut

DOMAINS = ("general", "security", "backend", "frontend", "data", "automation", "platform")
TASK_TYPES = ("feature", "bugfix", "architecture", "migration", "research", "audit", "automation")
PRIORITIES = ("low", "normal", "high", "critical")


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=240)
    description: str = Field(default="", max_length=8000)
    domain: str = Field(default="general")
    task_type: str = Field(default="feature")
    priority: str = Field(default="normal")
    constraints: list[str] = Field(default_factory=list, max_length=30)
    success_criteria: list[str] = Field(default_factory=list, max_length=30)
    auto_run: bool = True

    @field_validator("domain")
    @classmethod
    def _domain(cls, value: str) -> str:
        if value not in DOMAINS:
            raise ValueError(f"domain은 다음 중 하나여야 합니다: {', '.join(DOMAINS)}")
        return value

    @field_validator("task_type")
    @classmethod
    def _task_type(cls, value: str) -> str:
        if value not in TASK_TYPES:
            raise ValueError(f"task_type은 다음 중 하나여야 합니다: {', '.join(TASK_TYPES)}")
        return value

    @field_validator("priority")
    @classmethod
    def _priority(cls, value: str) -> str:
        if value not in PRIORITIES:
            raise ValueError(f"priority는 다음 중 하나여야 합니다: {', '.join(PRIORITIES)}")
        return value

    @field_validator("constraints", "success_criteria")
    @classmethod
    def _clean_list(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value and value.strip()]
        if len(cleaned) > 15:
            raise ValueError("항목은 최대 15개까지 입력할 수 있습니다.")
        return cleaned


class TaskSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    status: str
    current_stage: str
    stage_label: str = ""
    completed_stages: list[str] = Field(default_factory=list)
    domain: str
    task_type: str
    priority: str
    confidence: float = 0.0
    revision_count: int = 0
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class StageEvent(BaseModel):
    stage: str
    label: str = ""
    status: str = "completed"
    at: datetime | None = None
    detail: str = ""
    duration_ms: int | None = None


class TaskDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str = ""
    domain: str
    task_type: str
    priority: str
    status: str
    current_stage: str
    stage_label: str = ""
    completed_stages: list[str] = Field(default_factory=list)
    stage_log: list[dict] = Field(default_factory=list)
    asi_trace: list[dict] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    success_criteria: list[str] = Field(default_factory=list)
    engine: str = "local"
    error: str | None = None
    revision_count: int = 0
    run_count: int = 0
    confidence: float = 0.0

    approved_by: str | None = None
    approval_note: str | None = None
    decided_at: datetime | None = None

    created_at: datetime
    updated_at: datetime

    evidence: list[EvidenceOut] = Field(default_factory=list)
    plan_steps: list[PlanStepOut] = Field(default_factory=list)
    proposals: list[ProposalOut] = Field(default_factory=list)
    verifications: list[VerificationOut] = Field(default_factory=list)
    scenario_analysis: ScenarioAnalysisDetailResponse | None = None
    future_impact: FutureImpactOut | None = None


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject", "revision"]
    note: str = Field(default="", max_length=4000)
    approver: str = Field(default="operator", max_length=120)

    @field_validator("note")
    @classmethod
    def _note_required_for_negative(cls, value: str, info):
        decision = info.data.get("decision")
        if decision in {"reject", "revision"} and len(value.strip()) < 2:
            raise ValueError("거절 또는 수정 요청에는 사유를 2자 이상 적어 주세요.")
        return value.strip()


class RunResponse(BaseModel):
    ok: bool = True
    message: str = ""
    task: TaskDetail | None = None
    #: "created" when a task exists, "needs_clarification" when the request was
    #: answered with questions instead of being stored, "awaiting_gate_approval"
    #: when the authorization gate asked for a person before anything runs.
    status: str = "created"
    clarification: dict | None = None
    #: The gate's answer, when it spoke before a task was created.
    gate: dict | None = None


class StatsResponse(BaseModel):
    total_tasks: int = 0
    pending_approvals: int = 0
    active_tasks: int = 0
    generated_proposals: int = 0
    approved_tasks: int = 0
    rejected_tasks: int = 0
    reliability_score: float = 0.0
    average_verification_score: float = 0.0
    evidence_count: int = 0
    analysis_count: int = 0
    decided_tasks: int = 0
    reused_evidence_count: int = 0
    cache_hits: int = 0
    engine: str = "local"
    llm_enabled: bool = False
    version: str = "1.0.0"


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    engine: str
    database: str
    offline: bool
    #: Whether protected API routes need ``Authorization: Bearer <token>``.
    #: Public on purpose: the UI asks /api/health before it holds a token.
    auth_required: bool = False
