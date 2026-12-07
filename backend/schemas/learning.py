"""Learning ASI schemas — the Evidence → Scenario → Recommendation contract.

The three blocks are separate models on purpose: it must be impossible to serve
a recommendation whose evidence was dropped, and obvious in the payload which
part is measured and which part is a heuristic projection.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RuleEvidence(BaseModel):
    """What really happened. Counts only ever come from recorded rows."""

    model_config = ConfigDict(extra="allow")

    kind: str = "measured"
    label: str = "실측"
    source: str = ""
    query: str = ""
    support_count: int = 0
    approved: int = 0
    rejected: int = 0
    task_ids: list[str] = Field(default_factory=list)
    titles: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)
    window: dict = Field(default_factory=dict)
    detail: str = ""
    classification: str | None = None


class RuleScenario(BaseModel):
    """What would happen. Always a heuristic, with its assumption stated."""

    model_config = ConfigDict(extra="allow")

    kind: str = "heuristic"
    assumption: str = ""
    if_applied: str = ""
    if_ignored: str = ""
    expected_effect: dict = Field(default_factory=dict)


class RuleRecommendation(BaseModel):
    model_config = ConfigDict(extra="allow")

    action: str = "hold"
    label: str = ""
    reason: str = ""
    requires_human_approval: bool = True
    auto_applied: bool = False


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    key: str
    kind: str
    rule_type: str
    scope_domain: str | None = None
    statement: str
    status: str

    basis: str
    projection: str
    support_count: int
    approved_count: int
    rejected_count: int
    confidence: float
    confidence_method: str = "wilson_lower_bound_90"

    evidence: RuleEvidence
    scenario: RuleScenario
    recommendation: RuleRecommendation
    source_event_ids: list[str] = Field(default_factory=list)

    first_seen_at: datetime
    updated_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_note: str | None = None
    applied_count: int = 0
    last_applied_at: datetime | None = None


class RuleListResponse(BaseModel):
    rules: list[RuleOut]
    counts: dict[str, int]
    gate: dict
    honesty: dict
    engine: str


class RuleDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "retire", "reject"]
    note: str = Field(default="", max_length=4000)
    approver: str = Field(default="operator", max_length=120)

    @field_validator("note")
    @classmethod
    def _note_required_for_retire(cls, value: str, info):
        decision = info.data.get("decision")
        if decision in {"retire", "reject"} and len(value.strip()) < 2:
            raise ValueError("철회 또는 보류에는 사유를 2자 이상 적어 주세요.")
        return value.strip()


class RuleDecisionResponse(BaseModel):
    ok: bool = True
    message: str = ""
    rule: RuleOut


class ExtractResponse(BaseModel):
    ok: bool = True
    engine: str
    trigger: str = "manual"
    examined: dict = Field(default_factory=dict)
    created: int = 0
    updated: int = 0
    missing: int = 0
    pending: int = 0
    active: int = 0
    retired: int = 0
    auto_applied: int = 0
    basis: str = "measured"
    projection: str = "heuristic"
    event_id: str | None = None
    skipped: bool = False
    candidates: list[dict] = Field(default_factory=list)


class LearningSummaryResponse(BaseModel):
    counts: dict[str, int]
    last_extraction_at: datetime | None = None
    last_extraction_payload: dict = Field(default_factory=dict)
    pending_preview: list[str] = Field(default_factory=list)
    active_applied: int = 0
    engine: str
    gate: dict
    honesty: dict
