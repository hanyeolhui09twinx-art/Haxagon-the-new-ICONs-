"""Content policy checker (T-003, Part 1).

The checker is the only thing standing between a draft and a publish request,
so every case here is a *real* refusal: a missing 0.5 s hook, a body with no
source, an uncited number, a PII leak, an exaggerated claim. A checker that can
be talked past is worse than none, because the audit log would then say the
artifact passed.
"""

from __future__ import annotations

import pytest

from backend.schemas.content import ContentGenerateRequest, ContentSource
from backend.services import content_service
from backend.services.content_service import (
    assemble_artifact,
    check_policy,
    content_digest,
    generate_content,
)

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
    "반응이 없으면 문구를 바꾸고, 반응이 오면 같은 형식을 다시 씁니다",
]


def _payload(**overrides) -> ContentGenerateRequest:
    data = {
        "topic": "AI로 콘텐츠 만들어 첫 판매까지",
        "audience": "퇴근 후 1인 사업을 준비하는 사람",
        "platform": "instagram",
        "key_points": list(POINTS),
        "sources": list(SOURCES),
    }
    data.update(overrides)
    return ContentGenerateRequest(**data)


def _artifact(**overrides) -> dict:
    payload = _payload()
    artifact = assemble_artifact(
        payload,
        hook=content_service._local_hook(payload),
        retention=content_service._local_retention(payload),
        body=content_service._local_body(payload),
    )
    artifact.update(overrides)
    return artifact


def _failed(verdict: dict) -> set[str]:
    return {item["id"] for item in verdict["checks"] if not item["passed"]}


# --------------------------------------------------------------------------
# The clean case
# --------------------------------------------------------------------------
def test_complete_draft_passes_every_check():
    verdict = check_policy(_artifact())
    assert verdict["passed"] is True
    assert verdict["verdict"] == "pass"
    assert verdict["score"] == 1.0
    assert verdict["sources_verified"] is True
    assert _failed(verdict) == set()


def test_generated_row_carries_the_required_fields(db):
    row = generate_content(db, _payload())
    assert row.status == "checked"
    assert row.policy_passed is True
    assert row.hook_0_5s and len(row.hook_0_5s) <= 80
    assert "3초" in row.retention_3s
    assert row.body
    assert row.ai_disclosure and "AI" in row.ai_disclosure
    assert "19,000원(VAT 포함)" in row.cta
    assert {channel["platform"] for channel in row.channels} == {
        "instagram",
        "youtube_shorts",
        "tiktok",
    }
    assert row.sources and row.sources_verified is True
    assert len(row.artifact_digest) == 64
    assert row.artifact["hook_0_5s"] == row.hook_0_5s


# --------------------------------------------------------------------------
# Missing required fields
# --------------------------------------------------------------------------
def test_missing_hook_fails():
    verdict = check_policy(_artifact(hook_0_5s=""))
    assert verdict["passed"] is False
    assert "hook_0_5s" in _failed(verdict)


def test_overlong_hook_fails():
    verdict = check_policy(_artifact(hook_0_5s="가" * 81))
    assert verdict["passed"] is False
    assert "hook_0_5s" in _failed(verdict)


def test_missing_retention_beat_fails():
    verdict = check_policy(_artifact(retention_3s=""))
    assert "retention_3s" in _failed(verdict)


def test_missing_ai_disclosure_fails():
    verdict = check_policy(_artifact(ai_disclosure=""))
    assert "ai_disclosure" in _failed(verdict)


def test_no_sources_marks_unverified_and_fails(db):
    row = generate_content(db, _payload(sources=[]))
    assert row.status == "policy_failed"
    assert row.policy_passed is False
    assert row.sources_verified is False
    failed = {item["id"] for item in row.policy_checks if not item["passed"]}
    assert "sources_present" in failed
    assert "sources_valid" in failed


def test_no_key_points_leaves_the_body_empty_and_fails(db):
    row = generate_content(db, _payload(key_points=[]))
    assert row.body == ""
    assert row.policy_passed is False
    assert "body_present" in {item["id"] for item in row.policy_checks if not item["passed"]}


# --------------------------------------------------------------------------
# Anti-hallucination: numbers need a source, citations must exist
# --------------------------------------------------------------------------
def test_uncited_number_fails():
    verdict = check_policy(_artifact(body="이 방법으로 월 300만 원을 법니다."))
    assert "no_unsourced_numbers" in _failed(verdict)
    detail = next(item for item in verdict["checks"] if item["id"] == "no_unsourced_numbers")
    assert "300" in detail["detail"]


def test_cited_number_passes():
    verdict = check_policy(
        _artifact(body="이 방법으로 월 300만 원을 법니다 [출처 2]. 다시 확인한 수치입니다.")
    )
    assert "no_unsourced_numbers" not in _failed(verdict)


def test_citation_pointing_at_a_missing_source_fails():
    verdict = check_policy(_artifact(body="정리하면 세 단계입니다 [출처 7]."))
    assert "citations_exist" in _failed(verdict)


def test_citation_index_inside_the_source_list_passes():
    verdict = check_policy(_artifact(body="정리하면 세 단계입니다 [출처 2]."))
    assert "citations_exist" not in _failed(verdict)


# --------------------------------------------------------------------------
# PII, secrets, advertising claims, placeholders
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("문의는 010-1234-5678로 주세요.", "KOREAN_PHONE"),
        ("메일은 writer@example.com 입니다.", "EMAIL"),
        ("주민번호 900101-1234567 확인", "KOREAN_RRN"),
        ("api_key=abcdef123456 로 접속", "ASSIGNED_SECRET"),
        ("토큰 ghp_" + "a" * 36 + " 사용", "GITHUB_TOKEN"),
    ],
)
def test_pii_and_secret_leak_fails(text, label):
    verdict = check_policy(_artifact(body=text))
    assert "no_pii_or_secrets" in _failed(verdict)
    detail = next(item for item in verdict["checks"] if item["id"] == "no_pii_or_secrets")
    assert label in detail["detail"]


@pytest.mark.parametrize(
    "claim",
    ["이 방법은 수익 보장입니다.", "무조건 팔립니다.", "부작용 없음.", "최저가 보장, 업계 1위."],
)
def test_advertising_claim_fails(claim):
    verdict = check_policy(_artifact(body=claim))
    assert "no_forbidden_claims" in _failed(verdict)


def test_placeholder_fails():
    verdict = check_policy(_artifact(body="TODO: 본문을 채우세요. " + "가" * 40))
    assert "no_placeholder" in _failed(verdict)


# --------------------------------------------------------------------------
# Channel limits and the template CTA
# --------------------------------------------------------------------------
def test_caption_over_the_platform_limit_fails(db):
    long_points = ["가" * 280 for _ in range(8)]
    row = generate_content(db, _payload(key_points=long_points))
    assert row.policy_passed is False
    assert "channel_limits" in {item["id"] for item in row.policy_checks if not item["passed"]}


def test_cta_without_the_template_price_fails():
    artifact = _artifact()
    artifact["cta"] = {"text": "지금 구독하세요.", "template": artifact["cta"]["template"]}
    verdict = check_policy(artifact)
    assert "cta_template" in _failed(verdict)


def test_cta_link_is_disabled_without_a_configured_url():
    artifact = _artifact()
    template = artifact["cta"]["template"]
    assert template["enabled"] is False
    assert template["url"] == ""
    assert "판매 페이지" in template["note"]


# --------------------------------------------------------------------------
# Digest binds the exact bytes
# --------------------------------------------------------------------------
def test_digest_changes_when_the_body_changes():
    artifact = _artifact()
    first = content_digest(artifact)
    artifact["body"] = artifact["body"] + " 추가 문장."
    assert content_digest(artifact) != first


def test_digest_is_stable_for_the_same_artifact():
    artifact = _artifact()
    assert content_digest(artifact) == content_digest(dict(artifact))
