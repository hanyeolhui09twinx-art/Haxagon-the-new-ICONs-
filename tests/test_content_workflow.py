"""Content workflow through the Custos gate (T-003, Part 2).

What is asserted here is the *authority* boundary: drafting is the agent's own
work, publishing is a person's decision, and an approval cannot be spent on a
different artifact or a different digest. Status transitions are checked as
strictly as decisions, because a row that reaches ``publish_ready`` without an
approval would make the whole gate decorative.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from backend.models import CustosApproval
from backend.security.custos_gate import (
    MAX_PARAMETERS_BYTES,
    CustosActionRequest,
    CustosApprovalConflict,
    CustosAuditLog,
    CustosDecision,
    CustosGate,
    CustosParameterError,
    canonical_json,
)
from backend.schemas.content import ContentGenerateRequest, ContentSource
from backend.services import content_service as cs

SOURCES = [
    ContentSource(
        title="콘텐츠 제작 시간 측정 노트",
        url="https://example.com/notes/time",
        excerpt="실측 기록: 기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다. 다음 편도 같은 순서로 만들었습니다.",
    ),
    ContentSource(
        title="1인 창업 첫 주 판매 기록",
        url="https://example.com/records/first-week",
        excerpt="1주 차 판매 기록: 첫 주에는 3편만 만들고 1편만 판매 페이지로 보냈습니다. 나머지는 반응을 본 뒤로 미뤘습니다.",
    ),
]
POINTS = [
    "기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다 [출처 1]",
    "첫 주에는 3편만 만들고 1편만 판매 페이지로 보냅니다 [출처 2]",
]


def _payload(**overrides) -> ContentGenerateRequest:
    data = {
        "topic": "AI로 콘텐츠 만들어 첫 판매까지",
        "audience": "퇴근 후 1인 사업을 준비하는 사람",
        "key_points": list(POINTS),
        "sources": list(SOURCES),
    }
    data.update(overrides)
    return ContentGenerateRequest(**data)


def _checked_artifact(db, **overrides):
    row = cs.generate_content(db, _payload(**overrides))
    assert row.policy_passed is True, row.policy_notes
    return row


def _approve(db, approval_id: str, approve: bool = True, note: str = "") -> None:
    CustosGate(db).review(approval_id, reviewer="operator", approve=approve, note=note)


# --------------------------------------------------------------------------
# Drafting is allowed; publishing is not
# --------------------------------------------------------------------------
def test_generate_content_is_allowed_by_policy(db):
    outcome = CustosGate(db).submit(
        CustosActionRequest(
            agent_id="personal-agent",
            action="generate_content",
            resource="content:draft",
            parameters={"topic": "초안", "channels": ["instagram"]},
        )
    )
    assert outcome.decision is CustosDecision.ALLOW
    chain = CustosAuditLog(db).verify()
    assert chain.ok is True and chain.entries == 1


def test_generation_is_recorded_on_the_audit_chain(db):
    """``generate_content`` is an ALLOW action, and an ALLOW still leaves a link."""
    row = _checked_artifact(db)
    log = CustosAuditLog(db)
    entries = log.entries(limit=10)
    assert entries[0].action == "generate_content"
    assert entries[0].decision == "ALLOW"
    assert entries[0].resource == "content:draft"
    assert log.verify().ok is True

    # The draft's facts are named in the entry, so "what was this made from"
    # has an answer later; the approval preview shows the parameters redacted.
    assert row.topic in entries[0].parameters_preview


def test_publish_content_requires_a_human(db):
    request = CustosActionRequest(
        agent_id="personal-agent",
        action="publish_content",
        resource="content:cnt_x",
        parameters={"content_id": "cnt_x", "content_digest": "a" * 64},
    )
    outcome = CustosGate(db).submit(request)
    assert outcome.decision is CustosDecision.HUMAN_APPROVAL
    assert outcome.approval is not None
    assert outcome.approval.request_digest == request.digest


def test_publish_content_outside_the_content_scope_is_blocked(db):
    outcome = CustosGate(db).submit(
        CustosActionRequest(
            agent_id="personal-agent", action="publish_content", resource="task:abc"
        )
    )
    assert outcome.decision is CustosDecision.BLOCK


# --------------------------------------------------------------------------
# Status transitions around the approval
# --------------------------------------------------------------------------
def test_publish_before_approval_stays_awaiting_and_builds_no_package(db):
    row = _checked_artifact(db)
    result = cs.publish_content(db, row.id)

    assert result["status"] == "awaiting_approval"
    assert result["package"] is None
    assert result["approval"].status == "pending"
    db.refresh(row)
    assert row.status == "awaiting_approval"
    assert row.publish_package is None
    assert row.approval_id == result["approval"].id

    # Nothing in the audit chain claims content was published.
    entries = CustosAuditLog(db).entries(limit=50)
    decisions = {(entry.action, entry.decision) for entry in entries}
    assert ("publish_content", "ALLOW") not in decisions


def test_rejected_approval_does_not_produce_a_package(db):
    row = _checked_artifact(db)
    pending = cs.publish_content(db, row.id)["approval"]
    _approve(db, pending.id, approve=False, note="문구가 마음에 들지 않습니다")

    result = cs.publish_content(db, row.id)
    assert result["status"] == "awaiting_approval"
    assert result["package"] is None
    db.refresh(row)
    assert row.status == "awaiting_approval"
    assert row.publish_package is None


def test_approved_matching_digest_builds_the_package(db):
    row = _checked_artifact(db)
    pending = cs.publish_content(db, row.id)["approval"]
    _approve(db, pending.id)

    result = cs.publish_content(db, row.id)
    assert result["status"] == "publish_ready"
    package = result["package"]
    assert package["content_digest"] == row.artifact_digest
    assert package["approval"]["id"] == pending.id
    assert package["approval"]["reviewer"] == "operator"
    assert package["approval"]["request_digest"] == pending.request_digest
    assert "19,000원(VAT 포함)" in package["cta"]["text"]
    assert package["policy"]["verdict"] == "pass"
    assert {channel["platform"] for channel in package["channels"]} == {
        "instagram",
        "youtube_shorts",
        "tiktok",
    }
    # The package is honest about what it is: a file, not an upload.
    assert "직접" in package["note"] and "자격 증명" in package["note"]

    db.refresh(row)
    assert row.status == "publish_ready"
    assert row.approved_by == "operator"
    assert row.approved_at is not None

    chain = CustosAuditLog(db).verify()
    assert chain.ok is True
    assert chain.entries >= 3  # HUMAN_APPROVAL, review_approval, ALLOW


def test_publish_after_approval_is_idempotent(db):
    row = _checked_artifact(db)
    pending = cs.publish_content(db, row.id)["approval"]
    _approve(db, pending.id)
    first = cs.publish_content(db, row.id)
    audit_before = CustosAuditLog(db).count()

    second = cs.publish_content(db, row.id)
    assert second["status"] == "publish_ready"
    assert second["reused"] is True
    assert second["package"]["content_digest"] == first["package"]["content_digest"]
    assert CustosAuditLog(db).count() == audit_before


# --------------------------------------------------------------------------
# The approval is bound to one request
# --------------------------------------------------------------------------
def test_approval_cannot_be_reused_for_another_artifact(db):
    first = _checked_artifact(db, topic="첫 번째 콘텐츠 주제")
    second = _checked_artifact(db, topic="두 번째 콘텐츠 주제")
    approval = cs.publish_content(db, first.id)["approval"]
    _approve(db, approval.id)

    other_request = CustosActionRequest(
        agent_id="personal-agent",
        action="publish_content",
        resource=f"content:{second.id}",
        parameters=cs.publish_parameters(second, second.artifact_digest),
    )
    with pytest.raises(CustosApprovalConflict):
        CustosGate(db).execute_approved(other_request, approval.id)

    # The second artifact still needs its own person.
    result = cs.publish_content(db, second.id)
    assert result["status"] == "awaiting_approval"
    assert result["approval"].id != approval.id


def test_gate_parameters_stay_far_under_the_16kb_cap(db):
    row = _checked_artifact(db)
    pending = cs.publish_content(db, row.id)["approval"]
    parameters = cs.publish_parameters(row, row.artifact_digest)

    assert set(parameters) == {"content_id", "content_digest", "title", "channels"}
    assert parameters["content_digest"] == row.artifact_digest
    encoded = canonical_json(parameters)
    assert len(encoded.encode("utf-8")) < MAX_PARAMETERS_BYTES
    # The body never travels through the gate (it would blow the cap and put
    # unpublished copy into the approval preview).
    assert row.body not in encoded
    assert row.body not in pending.parameters_preview


def test_the_16kb_cap_is_unchanged(db):
    with pytest.raises(CustosParameterError):
        CustosActionRequest(
            agent_id="personal-agent",
            action="publish_content",
            resource="content:cnt_big",
            parameters={"content_id": "cnt_big", "blob": "가" * 20_000},
        )


# --------------------------------------------------------------------------
# Policy failures and tampering come before the gate
# --------------------------------------------------------------------------
def test_policy_failed_artifact_never_asks_a_human(db):
    row = cs.generate_content(db, _payload(sources=[]))
    assert row.policy_passed is False

    with pytest.raises(cs.ContentPolicyBlocked) as blocked:
        cs.publish_content(db, row.id)
    assert "sources_present" in {item["id"] for item in blocked.value.verdict["checks"] if not item["passed"]}

    db.refresh(row)
    assert row.status == "policy_failed"
    assert row.publish_package is None
    approvals = db.execute(select(CustosApproval)).scalars().all()
    assert approvals == []


def test_tampered_json_is_refused_before_the_gate(db):
    row = _checked_artifact(db)
    row.artifact = {**row.artifact, "body": row.body + " 승인 뒤에 끼워 넣은 문장."}
    db.commit()

    with pytest.raises(cs.ContentDigestMismatch):
        cs.publish_content(db, row.id)
    assert db.execute(select(CustosApproval)).scalars().all() == []


def test_tampered_column_is_refused_before_the_gate(db):
    row = _checked_artifact(db)
    row.body = row.body + " 다른 문장."
    db.commit()

    with pytest.raises(cs.ContentDigestMismatch):
        cs.publish_content(db, row.id)


def test_unknown_artifact_is_a_clean_error(db):
    with pytest.raises(cs.ContentNotFound):
        cs.publish_content(db, "cnt_missing")


# ==========================================================================
# HTTP surface (Part 3): the same boundaries, seen through the API
# ==========================================================================
def _generate(client, **overrides) -> dict:
    payload = {
        "topic": "AI로 콘텐츠 만들어 첫 판매까지",
        "audience": "퇴근 후 1인 사업을 준비하는 사람",
        "key_points": list(POINTS),
        "sources": [source.model_dump() for source in SOURCES],
    }
    payload.update(overrides)
    response = client.post("/api/content/generate", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _review(client, approval_id: str, approve: bool = True) -> dict:
    response = client.post(
        f"/api/agent/approvals/{approval_id}/review",
        json={"reviewer": "operator", "approve": approve, "note": "확인했습니다"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_generate_endpoint_returns_a_checked_artifact(client):
    body = _generate(client)
    assert body["policy"]["passed"] is True
    assert body["status"] == "checked"
    assert body["hook_0_5s"]
    assert body["retention_3s"]
    assert body["sources_verified"] is True
    assert len(body["artifact_digest"]) == 64
    assert body["cta_url"] == ""


def test_publish_endpoint_goes_202_then_200(client):
    artifact = _generate(client)
    pending = client.post(f"/api/content/artifacts/{artifact['id']}/publish")
    assert pending.status_code == 202, pending.text
    pending_body = pending.json()
    assert pending_body["status"] == "awaiting_approval"
    assert pending_body["package"] is None
    assert pending_body["artifact"]["status"] == "awaiting_approval"
    approval_id = pending_body["approval"]["id"]
    assert pending_body["approval"]["status"] == "pending"

    _review(client, approval_id)

    ready = client.post(f"/api/content/artifacts/{artifact['id']}/publish")
    assert ready.status_code == 200, ready.text
    body = ready.json()
    assert body["status"] == "publish_ready"
    assert body["package"]["content_digest"] == artifact["artifact_digest"]
    assert body["package"]["approval"]["id"] == approval_id
    assert body["artifact"]["status"] == "publish_ready"
    assert body["artifact"]["approved_by"] == "operator"

    chain = client.get("/api/audit-logs/verify").json()
    assert chain["ok"] is True
    entries = client.get("/api/audit-logs?action=publish_content").json()["events"]
    assert any(entry["decision"] == "HUMAN_APPROVAL" for entry in entries)
    assert any(entry["decision"] == "ALLOW" for entry in entries)


def test_publish_endpoint_refuses_policy_failures_with_422(client):
    artifact = _generate(client, sources=[], key_points=[])
    response = client.post(f"/api/content/artifacts/{artifact['id']}/publish")
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["reason"] == "policy_failed"
    failed = {item["id"] for item in detail["failed_checks"]}
    assert {"sources_present", "body_present"} <= failed

    stored = client.get(f"/api/content/artifacts/{artifact['id']}").json()
    assert stored["status"] == "policy_failed"
    assert stored["publish_package"] is None
    # The refusal itself is on the audit chain.
    events = client.get("/api/audit-logs?action=publish_content").json()["events"]
    assert any(entry["decision"] == "BLOCK" for entry in events)


def test_publish_endpoint_refuses_a_tampered_row(client, db):
    artifact = _generate(client)
    row = cs.get_artifact(db, artifact["id"])
    row.artifact = {**row.artifact, "body": row.body + " 끼워 넣은 문장."}
    db.commit()

    response = client.post(f"/api/content/artifacts/{artifact['id']}/publish")
    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "digest_mismatch"


def test_publish_unknown_artifact_is_404(client):
    assert client.post("/api/content/artifacts/cnt_missing/publish").status_code == 404
    assert client.get("/api/content/artifacts/cnt_missing").status_code == 404


def test_artifact_list_filters_by_status(client):
    _generate(client)
    _generate(client, sources=[])
    everything = client.get("/api/content/artifacts").json()
    assert everything["total"] == 2
    checked = client.get("/api/content/artifacts?status=checked").json()
    assert checked["total"] == 1
    assert checked["artifacts"][0]["status"] == "checked"
    assert client.get("/api/content/artifacts?status=nonsense").status_code == 422


# --------------------------------------------------------------------------
# Funnel
# --------------------------------------------------------------------------
def test_funnel_summary_keeps_all_five_stages_in_order(client):
    artifact = _generate(client)
    for stage in ("stage_view", "stage_view", "stage_view", "hook_view", "retention_3s", "cta_click"):
        response = client.post(
            "/api/content/funnel",
            json={"stage": stage, "content_id": artifact["id"], "channel": "instagram"},
        )
        assert response.status_code == 201, response.text

    summary = client.get("/api/content/funnel").json()
    assert [item["stage"] for item in summary["stages"]] == [
        "stage_view",
        "hook_view",
        "retention_3s",
        "cta_click",
        "template_lead",
    ]
    counts = {item["stage"]: item["count"] for item in summary["stages"]}
    assert counts["stage_view"] == 3
    assert counts["template_lead"] == 0  # zero-filled, not missing
    assert summary["views"] == 3
    assert summary["conversion"]["hook_view_rate"] == pytest.approx(0.3333)
    assert summary["total"] == 6

    scoped = client.get(f"/api/content/funnel?content_id={artifact['id']}").json()
    assert scoped["content_id"] == artifact["id"]
    assert scoped["views"] == 3


def test_invalid_funnel_stage_is_422(client):
    response = client.post("/api/content/funnel", json={"stage": "checkout_start"})
    assert response.status_code == 422


def test_funnel_event_for_unknown_content_is_404(client):
    response = client.post(
        "/api/content/funnel", json={"stage": "stage_view", "content_id": "cnt_missing"}
    )
    assert response.status_code == 404


# --------------------------------------------------------------------------
# Meta / template configuration
# --------------------------------------------------------------------------
def test_meta_exposes_the_template_block(client):
    body = client.get("/api/meta").json()
    template = body["template"]
    assert template["price_krw"] == 19000
    assert template["price_label"] == "19,000원(VAT 포함)"
    assert template["currency"] == "KRW"
    assert template["vat_included"] is True
    assert template["cta_enabled"] is False
    assert template["cta_url"] == ""
    assert body["content"]["funnel_stages"] == [
        "stage_view",
        "hook_view",
        "retention_3s",
        "cta_click",
        "template_lead",
    ]


def test_template_endpoint_is_readable_without_a_token(client):
    body = client.get("/api/content/template").json()
    assert body["ok"] is True
    assert body["template"]["label"] == "19,000원(VAT 포함)"
    assert body["policy_strict"] is True


def test_configured_cta_url_turns_the_link_on(client):
    from backend.config import settings

    saved = settings.template_cta_url
    settings.template_cta_url = "https://example.com/template"
    try:
        body = client.get("/api/content/template").json()
        assert body["template"]["enabled"] is True
        assert body["template"]["url"] == "https://example.com/template"
        artifact = _generate(client)
        assert artifact["cta_url"] == "https://example.com/template"
    finally:
        settings.template_cta_url = saved


# --------------------------------------------------------------------------
# Auth on vs. the free demo
# --------------------------------------------------------------------------
def test_free_demo_flow_needs_no_token(client):
    """Zero-config install: the whole funnel works, approval included."""
    artifact = _generate(client)
    pending = client.post(f"/api/content/artifacts/{artifact['id']}/publish").json()
    _review(client, pending["approval"]["id"])
    ready = client.post(f"/api/content/artifacts/{artifact['id']}/publish")
    assert ready.status_code == 200
    assert ready.json()["artifact"]["status"] == "publish_ready"


def test_auth_enabled_protects_the_workflow_but_not_the_read_only_counters(client):
    from backend.config import settings

    settings.auth_token = "s3cret-token-value"

    protected = [
        ("POST", "/api/content/generate", {"topic": "토큰 없이 생성"}),
        ("GET", "/api/content/artifacts", None),
        ("POST", "/api/content/funnel", {"stage": "stage_view"}),
        ("POST", "/api/content/artifacts/cnt_x/publish", None),
    ]
    for method, path, payload in protected:
        response = client.request(method, path, json=payload)
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"

    # A public demo page still gets the counters and the price label.
    assert client.get("/api/content/funnel").status_code == 200
    assert client.get("/api/content/template").status_code == 200

    headers = {"Authorization": "Bearer s3cret-token-value"}
    response = client.post(
        "/api/content/generate",
        json={
            "topic": "AI로 콘텐츠 만들어 첫 판매까지",
            "key_points": list(POINTS),
            "sources": [source.model_dump() for source in SOURCES],
        },
        headers=headers,
    )
    assert response.status_code == 201
