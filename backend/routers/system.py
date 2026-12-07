"""System endpoints: health, dashboard stats, and the ASI composition map."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..schemas.sovereignty import SovereigntyState, SovereigntyUpdate
from ..schemas.task import HealthResponse, StatsResponse
from ..services import sovereignty_service, task_service
from ..services.asi_registry import ASI_MODULES, ORCHESTRATOR

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        version=settings.version,
        engine="hybrid" if settings.llm_enabled else "local",
        database="sqlite" if settings.sqlalchemy_url.startswith("sqlite") else "external",
        offline=not settings.llm_enabled,
    )


@router.get("/stats", response_model=StatsResponse)
def stats(db: Session = Depends(get_db)) -> StatsResponse:
    payload = task_service.stats(db)
    return StatsResponse(
        **payload,
        engine="hybrid" if settings.llm_enabled else "local",
        llm_enabled=settings.llm_enabled,
        version=settings.version,
    )


@router.get("/asi-modules")
def asi_modules() -> dict:
    """The composition of specialized ASIs that the personal agent routes to."""
    return {
        "orchestrator": ORCHESTRATOR,
        "modules": [module.as_dict() for module in ASI_MODULES],
        "thesis": "Personal AI Agent + Composition of Specialized ASIs = AGI",
        "principles": [
            "Task Driven (not Prompt Driven)",
            "Evidence → Scenario → Recommendation",
            "Human approval before anything real happens",
            "Offline-first: no cloud dependency for the core loop",
        ],
    }


@router.get("/meta")
def meta(db: Session = Depends(get_db)) -> dict:
    preferences = sovereignty_service.get_preferences(db)
    return {
        "name": settings.app_name,
        "version": settings.version,
        "offline": not settings.llm_enabled,
        "llm_enabled": settings.llm_enabled,
        "engine": "hybrid" if settings.llm_enabled else "local",
        "thesis": "Personal AI Agent + Composition of Specialized ASIs = AGI",
        "sovereignty": preferences,
        "stages": [
            "evidence",
            "plan",
            "proposal",
            "verification",
            "scenario_analysis",
            "future_impact",
            "final_verification",
            "learning",
            "approval",
        ],
    }


@router.get("/sovereignty", response_model=SovereigntyState)
def sovereignty(db: Session = Depends(get_db)) -> SovereigntyState:
    """Local-first ownership, no paywall, and the opt-in contribution switch."""
    return SovereigntyState(**sovereignty_service.get_preferences(db))


@router.put("/sovereignty", response_model=SovereigntyState)
def update_sovereignty(
    payload: SovereigntyUpdate,
    db: Session = Depends(get_db),
) -> SovereigntyState:
    """Change only the user's own preference row; nothing leaves the device."""
    try:
        state = sovereignty_service.update_preferences(
            db,
            contribution_enabled=payload.contribution_enabled,
            anonymous=payload.anonymous,
            approval_policy=payload.approval_policy,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return SovereigntyState(**state)
