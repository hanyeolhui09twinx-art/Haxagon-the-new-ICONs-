"""Evidence-before-action and the single-use grant (T-007 Part 1).

The gate used to answer a question. ``ALLOW`` was a note, and the caller was
free to ignore it: nothing bound the decision to the effect. These tests hold
the two things that close that gap:

* a side-effect action cannot execute without evidence, and a claim inside that
  evidence must be supported by the excerpt it came with;
* an ``ALLOW`` for an execution yields one grant, bound to this action, target,
  arguments, evidence and a short expiry, and it can be spent exactly once.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backend.models import CustosGrant
from backend.security.custos_gate import (
    DEFAULT_GRANT_TTL_SECONDS,
    SIDE_EFFECT_ACTIONS,
    CustosActionRequest,
    CustosApprovalExpired,
    CustosApprovalStore,
    CustosAuditLog,
    CustosEvidence,
    CustosEvidenceRejected,
    CustosEvidenceRequired,
    CustosGate,
    CustosGrantConsumed,
    CustosGrantExpired,
    CustosGrantInvalid,
    CustosGrantStore,
    CustosParameterError,
)

EXCERPT = (
    "배포 기록: 이번 배포에는 3분이 걸렸고, 테스트는 12개가 모두 통과했습니다."
)
CLAIM = "이번 배포에는 3분이 걸렸습니다"


def _evidence(**overrides) -> CustosEvidence:
    data = {"source": "https://example.com/notes/deploy", "excerpt": EXCERPT, "claim": CLAIM}
    data.update(overrides)
    return CustosEvidence(**data)


def _request(action: str = "delete_task", resource: str = "task:abc", **kwargs) -> CustosActionRequest:
    return CustosActionRequest(
        agent_id=kwargs.pop("agent_id", "personal-agent"),
        action=action,
        resource=resource,
        **kwargs,
    )


def _approved(db, request: CustosActionRequest, *, approve: bool = True) -> str:
    """Submit, have a person approve, return the approval id."""
    gate = CustosGate(db)
    pending = gate.submit(request).approval
    assert pending is not None
    gate.review(pending.id, reviewer="operator", approve=approve, note="ok")
    return pending.id


# --------------------------------------------------------------------------
# Evidence
# --------------------------------------------------------------------------
def test_evidence_object_keeps_only_digests_of_the_excerpt():
    evidence = _evidence()
    reference = evidence.reference()
    assert reference["source"].startswith("https://")
    assert len(reference["excerpt_digest"]) == 64
    assert "excerpt" not in reference
    assert EXCERPT not in str(reference)


def test_evidence_requires_a_usable_excerpt():
    with pytest.raises(CustosParameterError):
        _evidence(excerpt="짧음")
    with pytest.raises(CustosParameterError):
        _evidence(source="")


def test_request_digest_does_not_depend_on_evidence_but_evidence_digest_does():
    plain = _request()
    with_evidence = _request(evidence=(_evidence(),))
    assert plain.digest == with_evidence.digest
    assert plain.evidence_digest == ""
    assert len(with_evidence.evidence_digest) == 64
    other = _request(evidence=(_evidence(excerpt=EXCERPT + " 추가 문장입니다."),))
    assert other.evidence_digest != with_evidence.evidence_digest


def test_a_side_effect_action_cannot_execute_without_evidence(db):
    request = _request()
    approval_id = _approved(db, request)
    with pytest.raises(CustosEvidenceRequired):
        CustosGate(db).execute_approved(request, approval_id)


def test_evidence_whose_claim_its_excerpt_does_not_support_is_refused(db):
    request = _request(evidence=(_evidence(claim="이번 배포에는 40분이 걸렸습니다"),))
    approval_id = _approved(db, request)
    with pytest.raises(CustosEvidenceRejected) as rejected:
        CustosGate(db).execute_approved(request, approval_id)
    assert "40분" in str(rejected.value)


def test_evidence_without_a_claim_is_accepted(db):
    request = _request(evidence=(_evidence(claim=""),))
    approval_id = _approved(db, request)
    outcome = CustosGate(db).execute_approved(request, approval_id)
    assert outcome.grant is not None


def test_non_side_effect_actions_need_no_evidence(db):
    assert "read_task" not in SIDE_EFFECT_ACTIONS
    engine = CustosGate(db)
    outcome = engine.submit(_request("read_task", "task:abc"))
    assert outcome.decision.value == "ALLOW"


def test_the_excerpt_never_reaches_the_audit_log(db):
    request = _request(evidence=(_evidence(),))
    approval_id = _approved(db, request)
    CustosGate(db).execute_approved(request, approval_id)
    for entry in CustosAuditLog(db).entries(limit=20):
        assert "테스트는 12개" not in entry.parameters_preview
        assert "테스트는 12개" not in entry.reason


def test_expired_approval_cannot_be_spent(db):
    request = _request(evidence=(_evidence(),))
    store = CustosApprovalStore(db, ttl_seconds=-1)
    approval = store.create(request, "needs a human")
    approval.status = "approved"
    approval.reviewer = "operator"
    db.commit()
    with pytest.raises(CustosApprovalExpired):
        CustosGate(db).execute_approved(request, approval.id)


def test_evidence_rejected_before_the_allow_is_recorded(db):
    request = _request(evidence=(_evidence(claim="이번 배포에는 90분이 걸렸습니다"),))
    approval_id = _approved(db, request)
    before = CustosAuditLog(db).count()
    with pytest.raises(CustosEvidenceRejected):
        CustosGate(db).execute_approved(request, approval_id)
    # No ALLOW was written for an execution that never got its evidence right.
    assert CustosAuditLog(db).count() == before


# --------------------------------------------------------------------------
# Grants
# --------------------------------------------------------------------------
def _granted(db, request: CustosActionRequest | None = None):
    request = request or _request(evidence=(_evidence(),))
    approval_id = _approved(db, request)
    outcome = CustosGate(db).execute_approved(request, approval_id)
    assert outcome.grant is not None
    return request, outcome


def test_allow_issues_one_grant_bound_to_this_execution(db):
    request, outcome = _granted(db)
    grant = outcome.grant
    assert grant.action == "delete_task"
    assert grant.resource == "task:abc"
    assert grant.request_digest == request.digest
    assert grant.evidence_digest == request.evidence_digest
    assert grant.expires_at > datetime.now(timezone.utc).replace(tzinfo=None)
    row = db.get(CustosGrant, grant.id)
    assert row.status == "issued"
    assert row.token_hash != grant.token  # only a hash is stored


def test_the_grant_survives_a_round_trip_and_is_consumed_once(db):
    request, outcome = _granted(db)
    gate = CustosGate(db)
    consumed = gate.consume_grant(outcome.grant.token, request)
    assert consumed.status == "consumed"
    assert consumed.consumed_at is not None

    with pytest.raises(CustosGrantConsumed):
        gate.consume_grant(outcome.grant.token, request)


def test_a_grant_cannot_be_spent_on_a_different_target(db):
    _request_with_evidence, outcome = _granted(db)
    other = _request(resource="task:other", evidence=(_evidence(),))
    with pytest.raises(CustosGrantInvalid):
        CustosGate(db).consume_grant(outcome.grant.token, other)


def test_a_grant_cannot_be_spent_on_different_arguments(db):
    _request_with_evidence, outcome = _granted(db)
    other = _request(
        resource="task:abc", parameters={"note": "다른 매개변수"}, evidence=(_evidence(),)
    )
    with pytest.raises(CustosGrantInvalid):
        CustosGate(db).consume_grant(outcome.grant.token, other)


def test_a_grant_cannot_be_spent_on_different_evidence(db):
    _request_with_evidence, outcome = _granted(db)
    other = _request(
        evidence=(_evidence(excerpt=EXCERPT + " 다른 발췌입니다."),)
    )
    assert other.digest == outcome.request.digest  # same identity …
    with pytest.raises(CustosGrantInvalid):  # … different evidence
        CustosGate(db).consume_grant(outcome.grant.token, other)


def test_a_tampered_token_is_refused(db):
    request, outcome = _granted(db)
    grant_id, nonce, mac = outcome.grant.token.split(".")
    tampered = f"{grant_id}.{nonce}.{'0' * len(mac)}"
    with pytest.raises(CustosGrantInvalid):
        CustosGate(db).consume_grant(tampered, request)


def test_a_token_for_another_grant_id_is_refused(db):
    request, outcome = _granted(db)
    _other_request, other = _granted(db)
    other_id = other.grant.id
    _id, nonce, mac = outcome.grant.token.split(".")
    with pytest.raises(CustosGrantInvalid):
        CustosGate(db).consume_grant(f"{other_id}.{nonce}.{mac}", request)


def test_a_malformed_token_is_refused(db):
    request, _outcome = _granted(db)
    for token in ("", "grt_x", "a.b", "a.b.c.d"):
        with pytest.raises(CustosGrantInvalid):
            CustosGate(db).consume_grant(token, request)


def test_an_expired_grant_is_refused_and_marked(db):
    request = _request(evidence=(_evidence(),))
    approval_id = _approved(db, request)
    gate = CustosGate(db, grants=CustosGrantStore(db, ttl_seconds=-1))
    outcome = gate.execute_approved(request, approval_id)
    with pytest.raises(CustosGrantExpired):
        CustosGate(db).consume_grant(outcome.grant.token, request)
    assert db.get(CustosGrant, outcome.grant.id).status == "expired"


def test_default_grant_ttl_is_short():
    assert 0 < DEFAULT_GRANT_TTL_SECONDS <= 300


def test_a_second_look_does_not_reissue_into_a_reusable_token(db):
    request, outcome = _granted(db)
    store = CustosGrantStore(db)
    assert store.get(outcome.grant.id).status == "issued"
    store.consume(outcome.grant.token, request)
    assert store.get(outcome.grant.id).status == "consumed"
    assert len(store.recent()) == 1


def test_consumption_is_recorded_on_the_chain(db):
    request, outcome = _granted(db)
    CustosGate(db).consume_grant(outcome.grant.token, request)
    entries = CustosAuditLog(db).entries(limit=10)
    assert entries[0].decision == "CONSUMED"
    assert entries[0].action == "delete_task"
    assert CustosAuditLog(db).verify().ok is True


def test_a_forged_row_cannot_mint_a_token(db):
    """Editing the row's bindings invalidates the MAC the token carries."""
    request, outcome = _granted(db)
    row = db.get(CustosGrant, outcome.grant.id)
    row.resource = "task:other"
    db.commit()

    shifted = _request(resource="task:other", evidence=(_evidence(),))
    with pytest.raises(CustosGrantInvalid):
        CustosGate(db).consume_grant(outcome.grant.token, shifted)


# --------------------------------------------------------------------------
# The same contract through the content workflow
# --------------------------------------------------------------------------
def test_publishing_spends_its_grant_and_the_package_says_so(db):
    from backend.schemas.content import ContentGenerateRequest, ContentSource
    from backend.services import content_service as cs

    payload = ContentGenerateRequest(
        topic="AI로 콘텐츠 만들어 첫 판매까지",
        key_points=["기획은 30분, 촬영은 한 번입니다 [출처 1]"],
        sources=[
            ContentSource(
                title="콘텐츠 제작 시간 측정 노트",
                url="https://example.com/notes/time",
                excerpt="실측 기록: 기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다.",
            )
        ],
    )
    row = cs.generate_content(db, payload)
    assert row.policy_passed is True, row.policy_notes

    pending = cs.publish_content(db, row.id)["approval"]
    CustosGate(db).review(pending.id, reviewer="operator", approve=True, note="ok")

    result = cs.publish_content(db, row.id)
    assert result["status"] == "publish_ready"
    grant = result["package"]["grant"]
    assert grant["single_use"] is True
    assert grant["status"] == "consumed"
    assert grant["consumed_at"] is not None
    assert grant["evidence_digest"]
    assert db.get(CustosGrant, grant["id"]).status == "consumed"


def test_a_content_draft_without_excerpts_cannot_become_publishable(db):
    from backend.schemas.content import ContentGenerateRequest, ContentSource
    from backend.services import content_service as cs

    row = cs.generate_content(
        db,
        ContentGenerateRequest(
            topic="출처만 있고 발췌는 없는 초안",
            key_points=["정리하면 세 단계입니다. 첫째는 주제 정하기, 둘째는 근거 모으기, 셋째는 검토입니다."],
            sources=[ContentSource(title="발췌 없는 출처", url="https://example.com/source")],
        ),
    )
    assert row.policy_passed is True  # nothing was cited, so nothing is ungrounded
    pending = cs.publish_content(db, row.id)["approval"]
    CustosGate(db).review(pending.id, reviewer="operator", approve=True, note="ok")

    with pytest.raises(cs.ContentPublishBlocked) as blocked:
        cs.publish_content(db, row.id)
    assert "발췌" in str(blocked.value)


def test_grants_are_listable_without_exposing_a_token(client):
    client.post(
        "/api/agent/actions",
        json={"agent_id": "personal-agent", "action": "delete_task", "resource": "task:abc"},
    )
    body = client.get("/api/agent/grants").json()
    assert body["ok"] is True
    assert body["grants"] == []  # nothing was executed, so nothing was granted

    # The endpoint exists and is shaped as documented even when empty.
    assert client.get("/api/agent/grants?limit=1").status_code == 200
