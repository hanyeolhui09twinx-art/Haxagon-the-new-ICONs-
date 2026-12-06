"""Persistence for a validated scenario analysis.

Keeping this in one place means the API and the orchestrator store exactly the
same shape, with the same id mapping and the same strict request model.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..models import (
    Evidence,
    Recommendation,
    ScenarioAnalysis,
    ScenarioRecord,
    Task,
    new_id,
)
from ..schemas.scenario_analysis import ScenarioAnalysisRequest
from ..services import future_impact_service as engine


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def store_analysis(
    db: Session,
    task: Task,
    validated: ScenarioAnalysisRequest,
    evidence: list[Evidence],
    *,
    engine_label: str = "local",
    summary_text: str | None = None,
) -> ScenarioAnalysis:
    analysis_id = new_id("scn_")
    short = analysis_id[4:16]
    scenario_map = {
        scenario.scenario_id: f"{short}-{scenario.scenario_id}" for scenario in validated.scenarios
    }

    cited: list[str] = []
    for scenario in validated.scenarios:
        for evidence_id in scenario.evidence_ids:
            if evidence_id not in cited:
                cited.append(evidence_id)
    confidence_by_id = {item.id: item.confidence for item in evidence}
    citation_by_id = {item.id: item.citation_index for item in evidence}
    confidence = (
        round(sum(confidence_by_id.get(evidence_id, 0.5) for evidence_id in cited) / len(cited), 3)
        if cited
        else 0.0
    )

    scenario_dicts = [
        {
            "scenario_id": scenario_map[scenario.scenario_id],
            "title": scenario.title,
            "description": scenario.description,
            "probability": scenario.probability,
            "impact_type": scenario.impact_type.value,
            "horizon": scenario.horizon.value,
            "evidence_ids": list(scenario.evidence_ids),
            "citation_indices": sorted(
                {citation_by_id[eid] for eid in scenario.evidence_ids if citation_by_id.get(eid)}
            ),
            "assumptions": list(scenario.assumptions),
            "leading_indicators": list(scenario.leading_indicators),
        }
        for scenario in validated.scenarios
    ]

    sources = [
        {
            "citation_index": item.citation_index or index,
            "evidence_id": item.evidence_id,
            "title": item.title,
            "source": item.source,
            "source_type": item.source_type.value,
            "source_reference": item.source_reference,
            "excerpt": item.excerpt,
            "observed_at": item.observed_at.isoformat() if item.observed_at else None,
            "confidence": item.confidence,
            "simulated": item.simulated,
        }
        for index, item in enumerate(validated.evidence, start=1)
    ]

    analysis = ScenarioAnalysis(
        id=analysis_id,
        task_id=task.id,
        summary=summary_text if summary_text is not None else (validated.analysis_summary or ""),
        context=validated.context.model_dump(mode="json"),
        industry_analysis=engine.industry_analysis(task, evidence, scenario_dicts),
        sources=sources,
        confidence=confidence,
        engine=engine_label,
        created_at=_now(),
    )
    db.add(analysis)
    db.flush()

    for index, scenario in enumerate(validated.scenarios):
        db.add(
            ScenarioRecord(
                id=scenario_map[scenario.scenario_id],
                analysis_id=analysis.id,
                task_id=task.id,
                order_index=index,
                title=scenario.title,
                description=scenario.description,
                probability=scenario.probability,
                impact_type=scenario.impact_type.value,
                horizon=scenario.horizon.value,
                evidence_ids=list(scenario.evidence_ids),
                citation_indices=sorted(
                    {citation_by_id[eid] for eid in scenario.evidence_ids if citation_by_id.get(eid)}
                ),
                assumptions=list(scenario.assumptions),
                leading_indicators=list(scenario.leading_indicators),
            )
        )

    for index, rec in enumerate(validated.recommendations):
        db.add(
            Recommendation(
                id=f"{short}-{rec.recommendation_id}",
                analysis_id=analysis.id,
                task_id=task.id,
                order_index=index,
                title=rec.title,
                rationale=rec.rationale,
                recommendation_type=rec.recommendation_type.value,
                confidence=rec.confidence,
                scenario_ids=[scenario_map[sid] for sid in rec.scenario_ids],
                evidence_ids=list(rec.evidence_ids),
                citation_indices=sorted(
                    {citation_by_id[eid] for eid in rec.evidence_ids if citation_by_id.get(eid)}
                ),
                next_actions=list(rec.next_actions),
            )
        )

    db.commit()
    db.refresh(analysis)
    return analysis


def analysis_payload_counts(validated: ScenarioAnalysisRequest) -> dict[str, Any]:
    return {
        "evidence_count": len(validated.evidence),
        "scenario_count": len(validated.scenarios),
        "recommendation_count": len(validated.recommendations),
    }
