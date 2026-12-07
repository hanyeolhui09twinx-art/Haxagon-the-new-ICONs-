"""System endpoints: health, dashboard stats, and the ASI composition map."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models.content import FUNNEL_STAGE_ORDER
from ..schemas.sovereignty import SovereigntyState, SovereigntyUpdate
from ..schemas.task import HealthResponse, StatsResponse
from ..security.auth import require_api_auth
from ..security.custos_gate import record_human_decision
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
        auth_required=settings.auth_required,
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
        "auth": {
            "required": settings.auth_required,
            "configured": bool(settings.auth_token),
        },
        # Preset, model and readiness only — never the token itself.
        "llm": {
            "provider": settings.llm_provider,
            "preset": settings.llm_preset,
            "model": settings.llm_model,
            "base_url": settings.llm_base_url,
            "ready": settings.llm_enabled,
            "status": settings.llm_ready_reason,
            "max_tokens": settings.llm_max_tokens,
        },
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
        # The paid template the content funnel points at. Configuration only:
        # a label, a price and an optional URL — no payment is ever initiated.
        "template": {
            "name": settings.template_name,
            "price_krw": settings.template_price_krw,
            "price_label": settings.template_price_label,
            "currency": settings.template_currency,
            "vat_included": True,
            "cta_url": settings.template_cta_url,
            "cta_enabled": bool(settings.template_cta_url),
            "note": (
                ""
                if settings.template_cta_url
                else "판매 페이지 URL이 설정되지 않아 CTA 링크는 숨김 상태입니다."
            ),
        },
        "content": {
            # A failed check always blocks publishing; this is not a toggle.
            "policy_strict": True,
            "funnel_stages": [stage.value for stage in FUNNEL_STAGE_ORDER],
        },
    }


@router.get("/sovereignty", response_model=SovereigntyState)
def sovereignty(db: Session = Depends(get_db)) -> SovereigntyState:
    """Local-first ownership, no paywall, and the opt-in contribution switch."""
    return SovereigntyState(**sovereignty_service.get_preferences(db))


@router.put(
    "/sovereignty",
    response_model=SovereigntyState,
    dependencies=[Depends(require_api_auth)],
)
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
    record_human_decision(
        db,
        actor="operator",
        action="update_sovereignty",
        resource="settings:sovereignty",
        decision="UPDATED",
        reason="자율성·기여 설정 변경",
        parameters=payload.model_dump(exclude_none=True),
    )
    return SovereigntyState(**state)
