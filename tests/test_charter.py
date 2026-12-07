"""Founding charter: the philosophy is a tested part of the product, not a slogan.

The charter has to stay the same in three places the reader actually meets it —
`docs/FOUNDING_CHARTER.md`, the README, and the `상세·설정` tab of the served UI —
and it has to stay honest about what v1 does not do yet.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHARTER = ROOT / "docs" / "FOUNDING_CHARTER.md"
README = ROOT / "README.md"

FIVE_PRINCIPLES = [
    "모든 주권은 민간",
    "기부와 순환",
    "착취",
    "평등권과 자유권",
    "창피한 일",
]

DESIGN_DECISIONS = [
    "로컬 우선",
    "데이터 주권",
    "무과금",
    "인간 승인",
    "환원",
]


def test_founding_charter_document_states_all_five_principles():
    text = CHARTER.read_text(encoding="utf-8")

    assert text.startswith("# HAXAGON 창립 헌장")
    for principle in FIVE_PRINCIPLES:
        assert principle in text, principle


def test_charter_connects_each_principle_to_a_design_decision():
    text = CHARTER.read_text(encoding="utf-8")

    for decision in DESIGN_DECISIONS:
        assert decision in text, decision

    # The mapping table names real places in the repository, not vague claims.
    assert "backend/static/index.html" in text
    assert "backend/services/sovereignty_service.py" in text
    assert "docs/OPEN-SOURCE.md" in text


def test_charter_is_honest_about_what_v1_does_not_do_yet():
    text = CHARTER.read_text(encoding="utf-8")

    assert "아직 약속인 것" in text
    assert "transport: none" in text  # contribution toggle really sends nothing
    # Auth is opt-in: a single operator token, with no accounts/roles/SSO.
    assert "선택형" in text
    assert "사용자 계정·역할·SSO는 없" in text
    assert "초기화" in text  # free-plan Render disk is volatile


def test_readme_links_the_charter_before_the_principles():
    text = README.read_text(encoding="utf-8")

    assert "## 창립 헌장" in text
    assert "docs/FOUNDING_CHARTER.md" in text
    assert text.index("## 창립 헌장") < text.index("## 핵심 원칙")
    assert "아래 다섯 원칙은 위 헌장에서 바로 나옵니다." in text


def test_settings_tab_carries_the_charter_in_plain_language(client):
    html = client.get("/").text

    # The charter appears where the user reads the design principles and data ownership.
    assert "설계 원칙" in html
    assert "데이터 주권" in html
    assert "창립 헌장 — 다섯 문장" in html
    assert "모든 주권은 민간에게서 나옵니다" in html
    assert "착취해서는 안 됩니다" in html
    assert "창립 헌장 문서" in html


def test_charter_panels_do_not_disturb_the_three_tab_surface(client):
    html = client.get("/").text

    # The simple surface the user asked for stays exactly as it was.
    for label in ("홈", "내 작업", "상세·설정"):
        assert f">{label}</button>" in html
    assert "무엇을 도와드릴까요?" in html
    assert html.count('id="view-') == 3
    for view_id in ('id="view-home"', 'id="view-tasks"', 'id="view-settings"'):
        assert view_id in html

    # Charter copy stays in the settings view, not on the home screen.
    settings_at = html.index('id="view-settings"')
    assert html.index("창립 헌장 — 다섯 문장") > settings_at
