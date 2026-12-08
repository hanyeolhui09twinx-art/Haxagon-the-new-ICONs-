"""Authorization gate and audit-log endpoints.

This is the surface a reviewer opens when they want to know *why* the agent was
allowed to do something. Everything here is auth-protected as soon as a token is
configured, because the audit log names actors and decisions.

Routes
------
``POST /api/agent/actions``
    An agent submits one action request. The answer is ALLOW (200), BLOCK (403),
    or HUMAN_APPROVAL (202, with an approval id).
``GET  /api/agent/approvals``
    Approvals still waiting for a person, expired ones excluded.
``POST /api/agent/approvals/{id}/review``
    Approve or reject one. Recorded on the audit chain.
``GET  /api/agent/grants``
    The execution grants issued so far, with their state. No tokens: only a
    hash of each is stored, so there is nothing here to replay.
``GET  /api/audit-logs``
    Newest-first entries plus a full chain verification.
``GET  /api/audit-logs/verify``
    Just the verification result, for a monitor or a CI check.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas.gate import (
    AgentActionRequest,
    AgentActionResponse,
    ApprovalListResponse,
    ApprovalOut,
    ApprovalReviewRequest,
    AuditEventOut,
    AuditLogResponse,
    AuditRef,
    ChainOut,
    ExecutionOut,
    GrantListResponse,
    GrantOut,
)
from ..security.auth import require_api_auth
from ..security.custos_gate import (
    CustosActionRequest,
    CustosApprovalConflict,
    CustosApprovalExpired,
    CustosApprovalNotFound,
    CustosApprovalStore,
    CustosAuditLog,
    CustosDecision,
    CustosGate,
    CustosGrantStore,
    CustosParameterError,
    record_rejected_request,
)

router = APIRouter(prefix="/api", tags=["governance"], dependencies=[Depends(require_api_auth)])


def _execution(decision: CustosDecision) -> ExecutionOut:
    if decision is CustosDecision.ALLOW:
        return ExecutionOut(
            status="simulated",
            detail=(
                "게이트가 실행 권한을 확인하고 감사 기록을 남겼습니다. "
                "이 게이트는 도구 자격 증명을 갖지 않으므로 실제 외부 실행은 일어나지 않습니다."
            ),
        )
    if decision is CustosDecision.HUMAN_APPROVAL:
        return ExecutionOut(status="not_executed", detail="사람의 승인을 기다리는 동안 실행되지 않습니다.")
    return ExecutionOut(status="not_executed", detail="정책이 차단했으므로 실행되지 않습니다.")


@router.post("/agent/actions", response_model=AgentActionResponse)
def submit_agent_action(
    payload: AgentActionRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> AgentActionResponse:
    try:
        request = CustosActionRequest(
            agent_id=payload.agent_id,
            action=payload.action,
            resource=payload.resource,
            parameters=payload.parameters,
            request_id=payload.request_id,
        )
    except CustosParameterError as exc:
        record_rejected_request(
            db,
            agent_id=payload.agent_id,
            action=payload.action,
            resource=payload.resource,
            parameters=payload.parameters,
            reason=str(exc),
            actor=payload.actor,
        )
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    outcome = CustosGate(db).submit(request, actor=payload.actor)
    if outcome.decision is CustosDecision.BLOCK:
        response.status_code = status.HTTP_403_FORBIDDEN
    elif outcome.decision is CustosDecision.HUMAN_APPROVAL:
        response.status_code = status.HTTP_202_ACCEPTED

    return AgentActionResponse(
        ok=outcome.decision is not CustosDecision.BLOCK,
        decision=outcome.decision.value,
        reason=outcome.reason,
        request_id=request.effective_request_id,
        request_digest=request.digest,
        audit=AuditRef(seq=outcome.audit_seq, hash=outcome.audit_hash),
        approval=ApprovalOut.model_validate(outcome.approval) if outcome.approval else None,
        execution=_execution(outcome.decision),
    )


@router.get("/agent/approvals", response_model=ApprovalListResponse)
def list_approvals(db: Session = Depends(get_db)) -> ApprovalListResponse:
    pending = CustosApprovalStore(db).pending()
    return ApprovalListResponse(
        ok=True, pending=[ApprovalOut.model_validate(item) for item in pending]
    )


@router.post("/agent/approvals/{approval_id}/review", response_model=ApprovalOut)
def review_approval(
    approval_id: str,
    payload: ApprovalReviewRequest,
    db: Session = Depends(get_db),
) -> ApprovalOut:
    try:
        approval = CustosGate(db).review(
            approval_id,
            reviewer=payload.reviewer,
            approve=payload.approve,
            note=payload.note,
        )
    except CustosApprovalNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "승인 요청을 찾을 수 없습니다.") from exc
    except CustosApprovalExpired as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "승인 기한이 지났습니다.") from exc
    except CustosApprovalConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "이미 처리된 승인 요청입니다.") from exc
    return ApprovalOut.model_validate(approval)


@router.get("/agent/grants", response_model=GrantListResponse)
def list_grants(
    limit: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
) -> GrantListResponse:
    rows = CustosGrantStore(db).recent(limit=limit)
    return GrantListResponse(ok=True, grants=[GrantOut.model_validate(row) for row in rows])


@router.get("/audit-logs/verify", response_model=ChainOut)
def verify_audit_log(db: Session = Depends(get_db)) -> ChainOut:
    result = CustosAuditLog(db).verify()
    return ChainOut(
        ok=result.ok, entries=result.entries, detail=result.detail, head_hash=result.head_hash
    )


@router.get("/audit-logs", response_model=AuditLogResponse)
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
) -> AuditLogResponse:
    log = CustosAuditLog(db)
    events = log.entries(limit=limit, offset=offset, action=action)
    verification = log.verify()
    return AuditLogResponse(
        ok=True,
        total=log.count(action=action),
        chain=ChainOut(
            ok=verification.ok,
            entries=verification.entries,
            detail=verification.detail,
            head_hash=verification.head_hash,
        ),
        events=[AuditEventOut.model_validate(event) for event in events],
    )
