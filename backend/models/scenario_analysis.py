"""Industry / scenario analysis and long-term impact records.

The relational shape mirrors the strict chain enforced by
``backend/schemas/scenario_analysis.py``:

    Evidence  ->  Scenario  ->  Recommendation

A scenario cannot exist without at least one evidence row, and a
recommendation cannot exist without at least one scenario (which in turn
carries evidence). The same ids are stored here so a saved analysis can be
re-validated at any time.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base
from .task import _utcnow, new_id


class ScenarioAnalysis(Base):
    __tablename__ = "scenario_analyses"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("scn_"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False)

    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    context: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    industry_analysis: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # Frozen snapshot of the citations this analysis was built from, so the
    # Sources & Provenance list survives even if the task is later edited.
    sources: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    engine: Mapped[str] = mapped_column(String(24), default="local", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    task: Mapped["Task"] = relationship(back_populates="scenario_analyses")  # noqa: F821
    scenarios: Mapped[list["ScenarioRecord"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="ScenarioRecord.order_index"
    )
    recommendations: Mapped[list["Recommendation"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="Recommendation.order_index"
    )


class ScenarioRecord(Base):
    __tablename__ = "scenarios"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        ForeignKey("scenario_analyses.id", ondelete="CASCADE"), index=True, nullable=False
    )
    task_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    probability: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    impact_type: Mapped[str] = mapped_column(String(16), default="neutral", nullable=False)
    horizon: Mapped[str] = mapped_column(String(24), default="mid_term", nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    citation_indices: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    assumptions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    leading_indicators: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    analysis: Mapped["ScenarioAnalysis"] = relationship(back_populates="scenarios")


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        ForeignKey("scenario_analyses.id", ondelete="CASCADE"), index=True, nullable=False
    )
    task_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    title: Mapped[str] = mapped_column(String(240), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    recommendation_type: Mapped[str] = mapped_column(String(16), default="consider", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    scenario_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    citation_indices: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    next_actions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    analysis: Mapped["ScenarioAnalysis"] = relationship(back_populates="recommendations")


class FutureImpact(Base):
    """Long-term impact scored per horizon (economic / technical / social / regulatory)."""

    __tablename__ = "future_impacts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("fim_"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False)
    analysis_id: Mapped[str | None] = mapped_column(String(40), nullable=True)

    horizons: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    economic_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    technical_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    social_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    regulatory_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    overall_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    impact_type: Mapped[str] = mapped_column(String(16), default="neutral", nullable=False)
    narrative: Mapped[str] = mapped_column(Text, default="", nullable=False)
    indicators: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    citation_indices: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    engine: Mapped[str] = mapped_column(String(24), default="local", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    task: Mapped["Task"] = relationship(back_populates="future_impacts")  # noqa: F821
