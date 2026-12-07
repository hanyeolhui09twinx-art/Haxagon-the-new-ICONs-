"""Learning ASI endpoints — propose candidates, and the human gate that promotes.

Two rules of this surface:

* ``POST /extract`` can only make ``pending`` rows. The response says
  ``auto_applied: 0`` so a caller cannot mistake extraction for activation.
* ``POST /rules/{id}/decision`` is the only path to ``active``, and it records
  who decided and why.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import RULE_STATUSES
from ..schemas.learning import (
    ExtractResponse,
    LearningSummaryResponse,
    RuleDecisionRequest,
    RuleDecisionResponse,
    RuleListResponse,
    RuleOut,
)
from ..security.auth import require_api_auth
from ..security.custos_gate import record_human_decision
from ..services import learning_service

router = APIRouter(prefix="/api/learning", tags=["learning"])

HONESTY = {
    "basis": "measured",
    "projection": "heuristic",
    "note": "근거 건수는 실제 승인·거절·검증·실행 기록에서 센 값이고, 기대 효과는 근거 건수에 붙인 휴리스틱 추정입니다.",
}


def _gate() -> dict:
    return {
        "auto_apply": False,
        "promotion": "사람이 승인한 규칙만 active로 승격됩니다.",
        "states": list(RULE_STATUSES),
        "min_support": learning_service.MIN_SUPPORT,
        "promote_at": learning_service.PROMOTE_AT,
    }


@router.get("/rules", response_model=RuleListResponse)
def list_rules(
    status_filter: str | None = Query(default=None, alias="status"),
    domain: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> RuleListResponse:
    if status_filter and status_filter != "all" and status_filter not in RULE_STATUSES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"status는 all, {', '.join(RULE_STATUSES)} 중 하나여야 합니다.",
        )
    rules = learning_service.list_rules(db, status=status_filter, domain=domain, limit=limit)
    return RuleListResponse(
        rules=[RuleOut.model_validate(rule) for rule in rules],
        counts=learning_service.status_counts(db),
        gate=_gate(),
        honesty=HONESTY,
        engine=learning_service.ENGINE_LABEL,
    )


@router.get("/summary", response_model=LearningSummaryResponse)
def summary(db: Session = Depends(get_db)) -> LearningSummaryResponse:
    payload = learning_service.summary(db)
    payload["gate"] = _gate()
    return LearningSummaryResponse(**payload)


@router.get("/rules/{rule_id}", response_model=RuleOut)
def get_rule(rule_id: str, db: Session = Depends(get_db)) -> RuleOut:
    rule = learning_service.get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "규칙을 찾을 수 없습니다.")
    return RuleOut.model_validate(rule)


@router.post(
    "/extract",
    response_model=ExtractResponse,
    dependencies=[Depends(require_api_auth)],
)
def extract(
    apply: bool = Query(
        default=False,
        description="true를 보내도 자동 적용이 아니라, 추출 결과를 다시 한 번 조회하라는 뜻입니다.",
    ),
    db: Session = Depends(get_db),
) -> ExtractResponse:
    """Extract rule candidates from recorded history.

    ``apply`` exists only to make the intent explicit at the call site; there is
    no code path here that activates a rule. Promotion always needs a human
    decision on a specific rule id.
    """
    result = learning_service.extract(db, trigger="api")
    db.commit()
    if apply:
        result["note"] = "자동 적용은 지원하지 않습니다. 후보를 확인한 뒤 규칙별로 결정해 주세요."
    return ExtractResponse(**result)


@router.post(
    "/rules/{rule_id}/decision",
    response_model=RuleDecisionResponse,
    dependencies=[Depends(require_api_auth)],
)
def decide_rule(
    rule_id: str,
    payload: RuleDecisionRequest,
    db: Session = Depends(get_db),
) -> RuleDecisionResponse:
    rule = learning_service.get_rule(db, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "규칙을 찾을 수 없습니다.")
    try:
        rule = learning_service.decide(
            db,
            rule,
            decision=payload.decision,
            note=payload.note,
            approver=payload.approver,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    record_human_decision(
        db,
        actor=payload.approver,
        action="decide_rule",
        resource=f"rule:{rule.id}",
        decision={"approve": "APPROVED", "retire": "RETIRED", "reject": "REJECTED"}[
            payload.decision
        ],
        reason=payload.note,
    )

    message = (
        "규칙을 활성 지식팩으로 승격했습니다. 다음 과업부터 이 규칙이 근거로 붙습니다."
        if payload.decision == "approve"
        else "규칙을 철회했습니다. 이 규칙은 다시 적용되지 않으며 기록은 남습니다."
    )
    return RuleDecisionResponse(ok=True, message=message, rule=RuleOut.model_validate(rule))
