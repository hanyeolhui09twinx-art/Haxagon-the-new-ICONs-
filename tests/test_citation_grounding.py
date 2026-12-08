"""Citations are compared with their excerpt (T-007 Part 1).

The policy checker used to accept a ``[출처 N]`` marker that merely pointed
inside the source list. These tests are written from the attacker's side: the
sentences below are exactly the ones that used to pass while saying something
the source never said.
"""

from __future__ import annotations

import pytest

from backend.schemas.content import ContentGenerateRequest, ContentSource
from backend.services import content_service
from backend.services.content_policy import verify_citations

EXCERPT = (
    "실측 기록: 기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다. "
    "1주 차에는 3편만 만들고 1편만 판매 페이지로 보냈습니다."
)


def _sources(**overrides) -> list[dict]:
    data = {
        "title": "콘텐츠 제작 시간 측정 노트",
        "url": "https://example.com/notes/time",
        "excerpt": EXCERPT,
    }
    data.update(overrides)
    return [data]


def _payload(sources: list[dict], points: list[str]) -> ContentGenerateRequest:
    return ContentGenerateRequest(
        topic="AI로 콘텐츠 만들어 첫 판매까지",
        audience="퇴근 후 1인 사업을 준비하는 사람",
        key_points=points,
        sources=[ContentSource(**source) for source in sources],
    )


def _failed(verdict: dict) -> set[str]:
    return {item["id"] for item in verdict["checks"] if not item["passed"]}


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------
def test_a_supported_citation_is_grounded():
    report = verify_citations("기획은 30분 걸립니다 [출처 1]", _sources())
    assert report.passed is True
    assert report.findings[0].status == "grounded"


def test_a_fabricated_number_is_reported_with_the_number():
    report = verify_citations("이 방법으로 월 300만 원을 법니다 [출처 1]", _sources())
    assert report.passed is False
    assert report.findings[0].status == "number_missing"
    assert "300만 원" in report.detail


def test_a_source_without_an_excerpt_cannot_back_a_citation():
    report = verify_citations("기획은 30분 걸립니다 [출처 1]", _sources(excerpt=""))
    assert report.passed is False
    assert report.findings[0].status == "no_excerpt"


def test_a_citation_past_the_list_is_reported_as_unknown():
    report = verify_citations("정리하면 세 단계입니다 [출처 7]", _sources())
    assert report.passed is False
    assert report.findings[0].status == "unknown_source"


def test_a_draft_with_no_citation_has_nothing_to_report():
    report = verify_citations("정리하면 세 단계입니다.", _sources())
    assert report.passed is True
    assert report.checked == 0
    assert "인용 표기 없음" in report.detail


def test_one_supported_citation_carries_a_sentence_with_two():
    report = verify_citations("기획은 30분 걸립니다 [출처 1][출처 2]", _sources() + [{
        "title": "관계 없는 두 번째 출처",
        "url": "https://example.com/other",
        "excerpt": "이 발췌는 첫 문장과 아무 관련이 없는 내용만 담고 있습니다.",
    }])
    assert report.passed is True
    statuses = {finding.citation: finding.status for finding in report.findings}
    assert statuses["[출처 1]"] == "grounded"
    assert statuses["[출처 2]"] != "grounded"  # recorded, not hidden


def test_the_artifact_timestamp_language_is_not_a_claim():
    # "3초" is the artifact's own beat marker, so it is not a number the excerpt
    # has to contain; the figure that does need grounding is 30분.
    report = verify_citations("3초 지점: 기획은 30분입니다 [출처 1]", _sources())
    assert report.passed is True
    assert report.findings[0].status == "grounded"


# --------------------------------------------------------------------------
# Through the checker the gate reads
# --------------------------------------------------------------------------
def test_checker_fails_a_draft_whose_citation_its_source_does_not_support(db):
    row = content_service.generate_content(
        db,
        _payload(_sources(), ["구독자는 매달 자동 결제로 갱신됩니다 [출처 1]"]),
    )
    assert row.policy_passed is False
    assert "citations_grounded" in {item["id"] for item in row.policy_checks if not item["passed"]}


def test_checker_fails_a_draft_that_cites_a_source_without_an_excerpt(db):
    row = content_service.generate_content(
        db,
        _payload(_sources(excerpt=""), ["기획은 30분 걸립니다 [출처 1]"]),
    )
    assert row.policy_passed is False
    failed = {item["id"]: item["detail"] for item in row.policy_checks if not item["passed"]}
    assert "citations_grounded" in failed
    assert "발췌" in failed["citations_grounded"]


def test_checker_passes_a_draft_whose_citation_is_supported(db):
    row = content_service.generate_content(
        db,
        _payload(_sources(), ["기획은 30분, 촬영은 한 번입니다 [출처 1]"]),
    )
    assert row.policy_passed is True, row.policy_notes
    assert row.status == "checked"


def test_the_verdict_names_the_sentence_and_the_reason(db):
    row = content_service.generate_content(
        db,
        _payload(_sources(), ["기획은 90분, 촬영은 열 번입니다 [출처 1]"]),
    )
    detail = next(item for item in row.policy_checks if item["id"] == "citations_grounded")
    assert detail["passed"] is False
    assert "90분" in detail["detail"]


# --------------------------------------------------------------------------
# The public preview demonstrates it
# --------------------------------------------------------------------------
def test_preview_ships_a_grounded_citation_and_its_report(client):
    body = client.get("/api/content/template/preview").json()
    assert body["grounding"]["passed"] is True
    assert body["grounding"]["checked"] >= 1
    assert body["preview"]["sources"][0]["excerpt"]


def test_a_published_package_carries_the_claim_comparison(db):
    row = content_service.generate_content(
        db, _payload(_sources(), ["기획은 30분, 촬영은 한 번입니다 [출처 1]"])
    )
    assert content_service.citation_report(row.artifact)["passed"] is True


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        ("기획은 30분입니다 [출처 1]", "grounded"),
        ("기획은 3시간입니다 [출처 1]", "number_missing"),
        ("경쟁사보다 10배 빠릅니다 [출처 1]", "number_missing"),
    ],
)
def test_report_status_is_stable_for_the_same_claim(claim, expected):
    assert verify_citations(claim, _sources()).findings[0].status == expected
