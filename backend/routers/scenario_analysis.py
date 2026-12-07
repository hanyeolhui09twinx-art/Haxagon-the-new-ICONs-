"""Scenario analysis endpoints and the strict-chain validator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Evidence, ScenarioAnalysis, Task
from ..schemas.scenario_analysis import (
    ScenarioAnalysisDetailResponse,
    ScenarioAnalysisRequest,
    ScenarioAnalysisResponse,
    ScenarioValidationResponse,
)
from ..security.auth import require_api_auth
from ..services.analysis_service import store_analysis
from ..services.llm_provider import llm_provider

router = APIRouter(prefix="/api/scenario-analysis", tags=["scenario-analysis"])


def _errors(exc: ValidationError) -> list[str]:
    messages: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", []) if part != "__root__")
        text = error.get("msg", "invalid")
        messages.append(f"{location}: {text}" if location else text)
    return messages


@router.post(
    "/validate",
    response_model=ScenarioValidationResponse,
    dependencies=[Depends(require_api_auth)],
)
def validate_analysis(payload: dict[str, Any] = Body(...)) -> ScenarioValidationResponse:
    """Dry-run the strict contract without storing anything."""
    try:
        validated = ScenarioAnalysisRequest(**payload)
    except ValidationError as exc:
        return ScenarioValidationResponse(
            ok=False,
            errors=_errors(exc),
            evidence_count=len(payload.get("evidence", [])) if isinstance(payload, dict) else 0,
            scenario_count=len(payload.get("scenarios", [])) if isinstance(payload, dict) else 0,
            recommendation_count=len(payload.get("recommendations", [])) if isinstance(payload, dict) else 0,
        )
    return ScenarioValidationResponse(
        ok=True,
        evidence_count=len(validated.evidence),
        scenario_count=len(validated.scenarios),
        recommendation_count=len(validated.recommendations),
    )


@router.post(
    "",
    response_model=ScenarioAnalysisResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_api_auth)],
)
def create_analysis(
    payload: ScenarioAnalysisRequest,
    db: Session = Depends(get_db),
) -> ScenarioAnalysisResponse:
    if not payload.task_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "분석을 저장하려면 task_id가 필요합니다. 검사만 하려면 /validate 를 사용하세요.",
        )
    task = db.get(Task, payload.task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "과업을 찾을 수 없습니다.")

    evidence = list(db.scalars(select(Evidence).where(Evidence.task_id == task.id)))
    analysis = store_analysis(
        db,
        task,
        payload,
        evidence,
        engine_label="hybrid" if llm_provider.enabled else "local",
    )
    db.refresh(analysis)
    return ScenarioAnalysisResponse(
        ok=True,
        analysis=ScenarioAnalysisDetailResponse.model_validate(analysis),
        message="근거→시나리오→추천 사슬을 검증하고 저장했습니다.",
    )


@router.get("/task/{task_id}", response_model=ScenarioAnalysisDetailResponse)
def latest_for_task(task_id: str, db: Session = Depends(get_db)) -> ScenarioAnalysisDetailResponse:
    analysis = db.scalars(
        select(ScenarioAnalysis)
        .where(ScenarioAnalysis.task_id == task_id)
        .order_by(ScenarioAnalysis.created_at.desc())
        .limit(1)
    ).first()
    if analysis is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "시나리오 분석이 없습니다.")
    return ScenarioAnalysisDetailResponse.model_validate(analysis)


@router.get("/{analysis_id}", response_model=ScenarioAnalysisDetailResponse)
def get_analysis(analysis_id: str, db: Session = Depends(get_db)) -> ScenarioAnalysisDetailResponse:
    analysis = db.get(ScenarioAnalysis, analysis_id)
    if analysis is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "분석을 찾을 수 없습니다.")
    return ScenarioAnalysisDetailResponse.model_validate(analysis)
