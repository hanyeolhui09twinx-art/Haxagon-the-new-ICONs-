"""Content workflow API: generate, inspect, request publication, track the funnel.

The surface is deliberately narrow and honest about what each verb does:

``POST /api/content/generate``
    Draft + policy check. Free on a zero-config install; bearer-protected when a
    token is configured.
``GET  /api/content/artifacts`` / ``{id}``
    Read back what was stored — including the policy verdict and the digest.
``POST /api/content/artifacts/{id}/publish``
    ``202`` with an approval id when the Custos gate wants a person, ``200``
    with the publish package once that person's approval matches the digest.
    A policy failure is ``422``, and a gate refusal is ``403``.
``POST /api/content/funnel`` / ``GET /api/content/funnel``
    The five stages (``stage_view`` → ``hook_view`` → ``retention_3s`` →
    ``cta_click`` → ``template_lead``). The summary is a counter, never a
    person: it carries no titles, copy or session ids.

Nothing here uploads to Instagram, YouTube or TikTok. The package is a reviewed
file; the gate holds no publishing credentials.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.content import CONTENT_STATUSES
from ..schemas.content import (
    ContentArtifactResponse,
    ContentGenerateRequest,
    ContentListResponse,
    FunnelEventRequest,
    FunnelEventResponse,
    FunnelSummaryResponse,
    PublishPackageResponse,
)
from ..security.auth import require_api_auth
from ..security.custos_gate import record_rejected_request
from ..services import content_service
from ..services.content_service import (
    ContentDigestMismatch,
    ContentNotFound,
    ContentPolicyBlocked,
    ContentPublishBlocked,
)

router = APIRouter(prefix="/api/content", tags=["content"])


def _failed_checks(verdict: dict) -> list[dict]:
    return [item for item in verdict.get("checks", []) if not item.get("passed")]


def _audit_refusal(db: Session, artifact_id: str, reason: str, digest: str = "") -> None:
    """Record a refused publish attempt on the same hash chain as an approval.

    A refusal is a decision too: without this link, the log would show only the
    publishes that went through and hide how often policy stopped one.
    """
    record_rejected_request(
        db,
        agent_id="personal-agent",
        action="publish_content",
        resource=f"content:{artifact_id}"[:200],
        parameters={"content_id": artifact_id, "content_digest": digest},
        reason=reason,
    )


@router.post(
    "/generate",
    response_model=ContentArtifactResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_api_auth)],
)
def generate_content(
    payload: ContentGenerateRequest,
    db: Session = Depends(get_db),
) -> ContentArtifactResponse:
    try:
        row = content_service.generate_content(db, payload)
    except ContentPublishBlocked as exc:
        # Drafting is an ALLOW action; a BLOCK here means the policy table was
        # changed, and the honest answer is a refusal rather than a 500.
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    return content_service.to_response(row)


@router.get(
    "/artifacts",
    response_model=ContentListResponse,
    dependencies=[Depends(require_api_auth)],
)
def list_artifacts(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ContentListResponse:
    if status_filter and status_filter not in CONTENT_STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"알 수 없는 상태: {status_filter}")
    total, rows = content_service.list_artifacts(
        db, status_filter=status_filter, limit=limit, offset=offset
    )
    return ContentListResponse(
        total=total, artifacts=[content_service.to_response(row) for row in rows]
    )


@router.get(
    "/artifacts/{artifact_id}",
    response_model=ContentArtifactResponse,
    dependencies=[Depends(require_api_auth)],
)
def get_artifact(artifact_id: str, db: Session = Depends(get_db)) -> ContentArtifactResponse:
    row = content_service.get_artifact(db, artifact_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "콘텐츠를 찾을 수 없습니다.")
    return content_service.to_response(row)


@router.post(
    "/artifacts/{artifact_id}/publish",
    response_model=PublishPackageResponse,
    responses={
        200: {"description": "A person approved this digest; the package is ready."},
        202: {"description": "A human approval is pending for this exact request."},
        403: {"description": "The Custos gate refused the request."},
        422: {"description": "Policy check failed, or the row no longer matches its digest."},
    },
    dependencies=[Depends(require_api_auth)],
)
def publish_artifact(
    artifact_id: str,
    response: Response,
    db: Session = Depends(get_db),
) -> PublishPackageResponse:
    row = content_service.get_artifact(db, artifact_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "콘텐츠를 찾을 수 없습니다.")

    try:
        result = content_service.publish_content(db, artifact_id)
    except ContentDigestMismatch as exc:
        _audit_refusal(db, artifact_id, f"integrity check failed: {exc}", row.artifact_digest)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"message": str(exc), "reason": "digest_mismatch"},
        ) from exc
    except ContentPolicyBlocked as exc:
        _audit_refusal(db, artifact_id, f"policy check failed: {exc}", row.artifact_digest)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "message": str(exc),
                "reason": "policy_failed",
                "failed_checks": _failed_checks(exc.verdict),
                "verdict": exc.verdict["verdict"],
                "score": exc.verdict["score"],
            },
        ) from exc
    except ContentPublishBlocked as exc:
        _audit_refusal(db, artifact_id, f"gate refused: {exc}", row.artifact_digest)
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc

    db.refresh(row)
    awaiting = result["status"] == "awaiting_approval"
    if awaiting:
        response.status_code = status.HTTP_202_ACCEPTED
    template = content_service.template_block()
    message = (
        "사람의 승인을 기다리고 있습니다. 승인 대기열에서 이 요청을 확인해 주세요."
        if awaiting
        else "승인된 발행 준비물을 만들었습니다. 실제 업로드는 검토한 사람이 직접 합니다."
    )
    if awaiting and not template["enabled"]:
        message += " (판매 페이지 URL이 설정되지 않아 CTA 링크는 숨김 상태입니다.)"

    return PublishPackageResponse(
        ok=True,
        status=result["status"],
        message=message,
        artifact=content_service.to_response(row),
        approval=content_service.approval_ref(result["approval"]),
        audit=result["audit"] or {},
        package=result["package"],
        reused=bool(result.get("reused")),
    )


@router.post(
    "/funnel",
    response_model=FunnelEventResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_api_auth)],
)
def record_funnel_event(
    payload: FunnelEventRequest,
    db: Session = Depends(get_db),
) -> FunnelEventResponse:
    try:
        event = content_service.record_funnel_event(db, payload)
    except ContentNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return FunnelEventResponse(
        id=event.id,
        stage=event.stage.value,
        content_id=event.content_id,
        created_at=event.created_at,
    )


@router.get("/funnel", response_model=FunnelSummaryResponse)
def funnel_summary(
    content_id: str | None = Query(default=None, max_length=40),
    days: int | None = Query(default=None, ge=1, le=365),
    db: Session = Depends(get_db),
) -> FunnelSummaryResponse:
    payload = content_service.funnel_summary(db, content_id=content_id, days=days)
    return FunnelSummaryResponse(**payload)


@router.get("/template")
def template() -> dict:
    """The offer the CTA points at — configuration, so the UI need not hardcode it."""
    block = content_service.template_block()
    # Publishing never skips a failed check; there is no lenient mode to report.
    return {"ok": True, "template": block, "policy_strict": True}


@router.get("/template/preview")
def template_preview() -> dict:
    """What this server's engine produces right now, for the fixed example.

    Public on purpose: the landing page is what a stranger sees first, and a
    preview behind a token teaches them nothing. The input is the constant
    ``PREVIEW_REQUEST`` — no request parameter reaches the generator — and the
    call stores nothing (no artifact row, no gate record, no funnel event), so
    an anonymous visitor can read a preview but cannot fill the database with
    drafts or into the approval queue.

    Everything the page shows comes from this response, including the check
    list and the digest: the landing claims nothing the engine does not do.
    """
    result = content_service.preview_artifact(content_service.PREVIEW_REQUEST)
    artifact = result["artifact"]
    verdict = result["verdict"]
    return {
        "ok": True,
        "stored": False,
        "engine": "local",
        "llm_used": False,
        "preview": {
            "topic": artifact["topic"],
            "audience": artifact["audience"],
            "platform": artifact["platform"],
            "hook_0_5s": artifact["hook_0_5s"],
            "retention_3s": artifact["retention_3s"],
            "body": artifact["body"],
            "sources": artifact["sources"],
            "sources_verified": artifact["sources_verified"],
            "sources_note": artifact["sources_note"],
            "ai_disclosure": artifact["ai_disclosure"],
            "cta": artifact["cta"]["text"],
            "hashtags": artifact["hashtags"],
            "digest": result["digest"],
        },
        "policy": {
            "version": artifact["policy_version"],
            "passed": verdict["passed"],
            "verdict": verdict["verdict"],
            "score": verdict["score"],
            "notes": verdict["notes"],
            "checks": verdict["checks"],
            "checked_at": verdict["checked_at"],
        },
        # Which citation was compared with which excerpt, and what the comparison
        # said. The landing page shows it, so a visitor can see the rule working
        # instead of being asked to trust a passed check.
        "grounding": content_service.citation_report(artifact),
    }
