"""Claim grounding (T-007 Part 1) — the comparison, on its own.

Every case here is a real judgement about whether a sentence's content is in
the excerpt it cites. The rules are deterministic and call no model, so these
tests are the specification: Korean number forms that mean the same thing must
compare equal, and forms that mean different things must not be waved through
by a shared number label.
"""

from __future__ import annotations

import pytest

from backend.security.grounding import (
    GROUNDING_VERSION,
    content_tokens,
    coverage_report,
    extract_values,
    ground,
    ground_any,
    normalize_text,
    quoted_phrases,
    token_coverage,
)

NOTE = (
    "측정 기록: 기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다. "
    "1주 차에는 3편만 만들고 1편만 판매 페이지로 보냈습니다."
)


def _values(text: str) -> list[tuple[str, str]]:
    return [(str(value.amount), value.kind) for value in extract_values(text)]


# --------------------------------------------------------------------------
# Korean numbers
# --------------------------------------------------------------------------
def test_korean_number_forms_normalise_to_one_value():
    assert _values("3만 원") == _values("30,000원")
    assert _values("1시간") == _values("60분")  # both are 3600 seconds
    assert _values("한 번") == _values("1회")
    assert _values("30퍼센트") == _values("30%")
    assert _values("1억 원") == _values("100,000,000원")
    assert _values("1억 2,300만 원") == _values("123,000,000원")


def test_a_scale_word_alone_is_not_a_value():
    # "만" in "만약" or "1만큼" must not become money.
    assert _values("만약 그렇다면 3개를 확인합니다") == [("3", "count")]


def test_years_are_not_treated_as_quantities():
    assert extract_values("지난 2024년에 쓴 글") == ()
    assert extract_values("3년 뒤") != ()


def test_full_width_digits_and_commas_compare_equal():
    assert _values("３０,０００원") == _values("30000원")


def test_rounding_only_at_the_precision_the_claim_stated():
    # 33% may ground 33.3%, but 33.33% may not quietly ground 33.4%.
    assert ground("전환율은 33%입니다", "측정 결과 전환율 33.3%로 집계되었습니다.").status == "grounded"
    assert (
        ground("전환율은 33.33%입니다", "측정 결과 전환율 33.4%로 집계되었습니다.").status
        == "number_missing"
    )


# --------------------------------------------------------------------------
# The comparison itself
# --------------------------------------------------------------------------
def test_supported_sentence_is_grounded():
    verdict = ground("기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다", NOTE)
    assert verdict.grounded is True
    assert verdict.status == "grounded"
    assert verdict.coverage > 0.5


def test_number_that_the_excerpt_does_not_contain_is_refused():
    verdict = ground("기획은 90분 걸립니다", NOTE)
    assert verdict.grounded is False
    assert verdict.status == "number_missing"
    assert "90분" in verdict.missing_numbers


def test_sentence_the_excerpt_does_not_support_is_refused():
    verdict = ground("구독자는 매달 자동 결제로 갱신됩니다", NOTE)
    assert verdict.status == "low_overlap"
    assert verdict.shared == ()


def test_a_missing_excerpt_cannot_back_a_citation():
    verdict = ground("기획은 30분 걸립니다", "")
    assert verdict.status == "no_excerpt"
    assert verdict.grounded is False


def test_a_verbatim_quotation_is_checked_exactly():
    grounded = ground("첫 화면 문구는 '기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다'입니다", NOTE)
    assert grounded.grounded is True
    fabricated = ground("첫 화면 문구는 '기획은 5분이면 끝납니다'입니다", NOTE)
    assert fabricated.status == "number_missing"
    invented = ground("첫 화면 문구는 '모두가 만족했습니다'입니다", NOTE)
    assert invented.status == "quote_missing"


def test_quotes_are_extracted_from_korean_and_straight_marks():
    assert quoted_phrases("문구는 ‘아주 좋습니다’였습니다") == ("아주 좋습니다",)
    assert quoted_phrases('문구는 "아주 좋습니다"였습니다') == ("아주 좋습니다",)
    assert quoted_phrases("「아주 좋습니다」") == ("아주 좋습니다",)


def test_ground_any_accepts_the_first_excerpt_that_supports_the_claim():
    verdict = ground_any("기획은 30분 걸립니다", ["관계 없는 문장만 있는 발췌입니다 정말로", NOTE])
    assert verdict.grounded is True
    empty = ground_any("기획은 30분 걸립니다", [])
    assert empty.grounded is False


# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------
def test_korean_particles_are_stripped_so_the_same_word_matches():
    assert "템플릿" in content_tokens("템플릿으로 끝냅니다")
    assert set(content_tokens("기획은 30분")) & set(content_tokens(NOTE))


def test_stopwords_and_single_characters_are_not_content():
    tokens = content_tokens("그리고 이 그 수")
    assert tokens == ()


def test_coverage_is_a_ratio_of_the_claims_own_words():
    assert token_coverage("기획은 30분", NOTE) == 1.0
    assert token_coverage("전혀 관계 없는 문장", NOTE) == 0.0


def test_normalisation_collapses_spacing_and_width():
    assert normalize_text("  기획은  30분 ") == "기획은 30분"


def test_coverage_report_is_json_friendly_and_versioned():
    report = coverage_report(["기획은 30분", "구독 갱신은 자동입니다"], NOTE)
    assert report["version"] == GROUNDING_VERSION
    assert report["total"] == 2
    assert report["grounded"] == 1
    assert report["claims"][0]["grounded"] is True


@pytest.mark.parametrize("claim", ["", "   "])
def test_an_empty_claim_is_not_a_pass(claim):
    assert ground(claim, NOTE).status == "empty_claim"
