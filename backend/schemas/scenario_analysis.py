"""Strict Evidence -> Scenario -> Recommendation contract.

This module is the spine of HAXAGON's analysis stage. It is deliberately
unforgiving: a scenario that does not cite collected evidence is rejected, a
recommendation that does not cite a scenario is rejected, and a recommendation
may only rely on evidence that its own scenarios actually cite.

Nothing here talks to a database or a model provider, so the same contract is
used for the offline engine, an optional LLM, and the public API.
"""

from __future__ import annotations

import enum
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$"


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
class RecommendationType(str, enum.Enum):
    ADOPT = "adopt"
    CONSIDER = "consider"
    AVOID = "avoid"


class ImpactType(str, enum.Enum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"


class HorizonType(str, enum.Enum):
    NEAR_TERM = "near_term"
    MID_TERM = "mid_term"
    LONG_TERM = "long_term"


class EvidenceSourceType(str, enum.Enum):
    DOCUMENTATION = "documentation"
    BENCHMARK = "benchmark"
    INCIDENT = "incident"
    STANDARD = "standard"
    MARKET_DATA = "market_data"
    EXPERT_OPINION = "expert_opinion"
    TELEMETRY = "telemetry"
    SIMULATION = "simulation"


# ---------------------------------------------------------------------------
# Input models
# ---------------------------------------------------------------------------
class ScenarioEvidence(BaseModel):
    """One evidence item that downstream stages are allowed to cite."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    evidence_id: str = Field(pattern=_ID_PATTERN)
    title: str = Field(min_length=3, max_length=240)
    source: str = Field(min_length=2, max_length=240)
    source_type: EvidenceSourceType = EvidenceSourceType.EXPERT_OPINION
    source_reference: str | None = Field(default=None, max_length=500)
    citation_index: int = Field(default=0, ge=0, le=999)
    confidence: float = Field(ge=0.0, le=1.0)
    excerpt: str | None = Field(default=None, max_length=4000)
    observed_at: datetime | None = None
    simulated: bool = True

    @field_validator("excerpt")
    @classmethod
    def _no_empty_excerpt(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            return None
        return value


class ScenarioContext(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_title: str = Field(min_length=2, max_length=240)
    domain: str = Field(default="general", max_length=60)
    objective: str = Field(default="", max_length=4000)
    constraints: list[str] = Field(default_factory=list)
    timeframe_years: int = Field(default=3, ge=1, le=20)
    markets: list[str] = Field(default_factory=list)
    current_stack: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class Scenario(BaseModel):
    """A plausible future that must be anchored in at least one evidence row."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scenario_id: str = Field(pattern=_ID_PATTERN)
    title: str = Field(min_length=3, max_length=240)
    description: str = Field(min_length=20, max_length=4000)
    probability: float = Field(ge=0.0, le=1.0)
    impact_type: ImpactType = ImpactType.NEUTRAL
    horizon: HorizonType = HorizonType.MID_TERM
    evidence_ids: list[str] = Field(min_length=1, max_length=20)
    assumptions: list[str] = Field(default_factory=list)
    leading_indicators: list[str] = Field(default_factory=list)

    @field_validator("evidence_ids")
    @classmethod
    def _unique_evidence(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("시나리오의 evidence_ids에 중복된 근거가 있습니다.")
        return values


class Recommendation(BaseModel):
    """A decision that must trace through scenarios back to evidence."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    recommendation_id: str = Field(pattern=_ID_PATTERN)
    title: str = Field(min_length=3, max_length=240)
    rationale: str = Field(min_length=20, max_length=4000)
    recommendation_type: RecommendationType
    confidence: float = Field(ge=0.0, le=1.0)
    scenario_ids: list[str] = Field(min_length=1, max_length=20)
    evidence_ids: list[str] = Field(min_length=1, max_length=40)
    next_actions: list[str] = Field(default_factory=list)

    @field_validator("scenario_ids", "evidence_ids")
    @classmethod
    def _unique(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("참조 ID에 중복이 있습니다.")
        return values


class ScenarioAnalysisRequest(BaseModel):
    """The full analysis payload; cross-references are validated here."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_id: str | None = Field(default=None, max_length=40)
    context: ScenarioContext
    evidence: list[ScenarioEvidence] = Field(min_length=1, max_length=50)
    scenarios: list[Scenario] = Field(min_length=2, max_length=10)
    recommendations: list[Recommendation] = Field(min_length=1, max_length=10)
    analysis_summary: str | None = Field(default=None, max_length=4000)

    # -- cross-field enforcement ------------------------------------------
    @model_validator(mode="after")
    def _enforce_chain(self) -> "ScenarioAnalysisRequest":
        evidence_ids = [item.evidence_id for item in self.evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("evidence_id가 중복되었습니다.")

        known_evidence = set(evidence_ids)
        scenario_ids = [scenario.scenario_id for scenario in self.scenarios]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("scenario_id가 중복되었습니다.")
        known_scenarios = set(scenario_ids)

        for scenario in self.scenarios:
            unknown = set(scenario.evidence_ids) - known_evidence
            if unknown:
                raise ValueError(
                    f"시나리오 '{scenario.scenario_id}'가 존재하지 않는 근거를 인용합니다: "
                    f"{sorted(unknown)}"
                )

        total_probability = sum(scenario.probability for scenario in self.scenarios)
        if total_probability > 1.0001:
            raise ValueError(
                f"시나리오 확률의 합이 1.0을 넘습니다 ({total_probability:.2f})."
            )

        recommendation_ids = [rec.recommendation_id for rec in self.recommendations]
        if len(recommendation_ids) != len(set(recommendation_ids)):
            raise ValueError("recommendation_id가 중복되었습니다.")

        by_scenario = {scenario.scenario_id: scenario for scenario in self.scenarios}
        referenced_scenarios: set[str] = set()

        for rec in self.recommendations:
            unknown = set(rec.scenario_ids) - known_scenarios
            if unknown:
                raise ValueError(
                    f"추천 '{rec.recommendation_id}'가 존재하지 않는 시나리오를 인용합니다: "
                    f"{sorted(unknown)}"
                )
            unknown_ev = set(rec.evidence_ids) - known_evidence
            if unknown_ev:
                raise ValueError(
                    f"추천 '{rec.recommendation_id}'가 존재하지 않는 근거를 인용합니다: "
                    f"{sorted(unknown_ev)}"
                )

            # A recommendation may only use evidence its scenarios also cite:
            # no smuggling in extra evidence to justify a conclusion.
            allowed = set()
            for scenario_id in rec.scenario_ids:
                allowed.update(by_scenario[scenario_id].evidence_ids)
            smuggled = set(rec.evidence_ids) - allowed
            if smuggled:
                raise ValueError(
                    f"추천 '{rec.recommendation_id}'의 근거 {sorted(smuggled)}가 "
                    "인용한 시나리오에 포함되어 있지 않습니다."
                )

            linked = [by_scenario[sid] for sid in rec.scenario_ids]
            if rec.recommendation_type is RecommendationType.ADOPT and all(
                scenario.impact_type is ImpactType.NEGATIVE for scenario in linked
            ):
                raise ValueError(
                    f"추천 '{rec.recommendation_id}'는 부정적 시나리오만 인용하면서 "
                    "채택(adopt)을 권고할 수 없습니다."
                )
            if rec.recommendation_type is RecommendationType.AVOID and all(
                scenario.impact_type is ImpactType.POSITIVE for scenario in linked
            ):
                raise ValueError(
                    f"추천 '{rec.recommendation_id}'는 긍정적 시나리오만 인용하면서 "
                    "회피(avoid)를 권고할 수 없습니다."
                )
            if rec.confidence > max(scenario.probability for scenario in linked) + 0.25:
                raise ValueError(
                    f"추천 '{rec.recommendation_id}'의 확신도({rec.confidence:.2f})가 "
                    "근거 시나리오의 확률보다 지나치게 높습니다."
                )
            referenced_scenarios.update(rec.scenario_ids)

        orphan = known_scenarios - referenced_scenarios
        if orphan:
            raise ValueError(
                f"어떤 추천에도 연결되지 않은 시나리오가 있습니다: {sorted(orphan)}"
            )

        return self


# ---------------------------------------------------------------------------
# Output models
# ---------------------------------------------------------------------------
class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ScenarioEvidenceOut(ORMModel):
    evidence_id: str
    title: str
    source: str
    source_type: str
    confidence: float
    excerpt: str | None = None
    observed_at: datetime | None = None
    simulated: bool = True


class ScenarioOut(ORMModel):
    id: str
    title: str
    description: str
    probability: float
    impact_type: str
    horizon: str
    evidence_ids: list[str] = Field(default_factory=list)
    citation_indices: list[int] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    leading_indicators: list[str] = Field(default_factory=list)


class RecommendationOut(ORMModel):
    id: str
    title: str
    rationale: str
    recommendation_type: str
    confidence: float
    scenario_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    citation_indices: list[int] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class FutureImpactOut(ORMModel):
    id: str
    horizons: list[dict] = Field(default_factory=list)
    economic_score: float
    technical_score: float
    social_score: float
    regulatory_score: float
    overall_score: float
    impact_type: str
    narrative: str
    indicators: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    citation_indices: list[int] = Field(default_factory=list)


class SourceCitation(BaseModel):
    """One row of the Sources & Provenance list (Perplexity-style)."""

    model_config = ConfigDict(from_attributes=True)

    citation_index: int
    evidence_id: str
    title: str
    source: str
    source_type: str
    source_reference: str | None = None
    excerpt: str | None = None
    observed_at: datetime | None = None
    confidence: float = 0.0
    simulated: bool = True


class ScenarioAnalysisBase(ORMModel):
    id: str
    task_id: str
    summary: str
    context: dict = Field(default_factory=dict)
    industry_analysis: list[dict] = Field(default_factory=list)
    confidence: float
    engine: str
    created_at: datetime


class ScenarioAnalysisDetailResponse(ScenarioAnalysisBase):
    scenarios: list[ScenarioOut] = Field(default_factory=list)
    recommendations: list[RecommendationOut] = Field(default_factory=list)
    sources: list[SourceCitation] = Field(default_factory=list)
    future_impact: FutureImpactOut | None = None


class ScenarioSummary(ORMModel):
    """Compact row used in dashboard / list views."""

    id: str
    task_id: str
    summary: str
    confidence: float
    scenario_count: int = 0
    recommendation_count: int = 0
    created_at: datetime


class ScenarioAnalysisResponse(BaseModel):
    ok: bool = True
    analysis: ScenarioAnalysisDetailResponse | None = None
    message: str = ""


class ScenarioValidationResponse(BaseModel):
    ok: bool
    errors: list[str] = Field(default_factory=list)
    evidence_count: int = 0
    scenario_count: int = 0
    recommendation_count: int = 0


__all__ = [
    "EvidenceSourceType",
    "FutureImpactOut",
    "HorizonType",
    "ImpactType",
    "Recommendation",
    "RecommendationOut",
    "RecommendationType",
    "Scenario",
    "ScenarioAnalysisDetailResponse",
    "ScenarioAnalysisRequest",
    "ScenarioAnalysisResponse",
    "ScenarioContext",
    "ScenarioEvidence",
    "ScenarioEvidenceOut",
    "ScenarioOut",
    "ScenarioSummary",
    "ScenarioValidationResponse",
    "SourceCitation",
]
