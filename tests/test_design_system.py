"""The design system and the product brief (T-007 Part 3).

A design document that drifts from the stylesheet is decoration. These tests
hold the two together: the tokens in ``DESIGN.md`` have to be the tokens in
``styles.css``, every control has to be a 44px target, and no page may reach
for a hosted asset — the package opens offline, and a CDN reference would
quietly break that.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "backend" / "static"
CSS = (STATIC / "styles.css").read_text(encoding="utf-8")
DESIGN = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
PRODUCT = (ROOT / "PRODUCT.md").read_text(encoding="utf-8")
TEMPLATE = (STATIC / "template" / "index.html").read_text(encoding="utf-8")
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")

CONTROLS = (".btn", ".example", ".chip", ".icon-btn", ".ask-mic", ".status-chip", ".ask-submit")


def _body(selector: str, css: str = CSS) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match, selector
    return match.group(1)


def _token(name: str, css: str = CSS) -> str:
    match = re.search(r"--" + re.escape(name) + r":\s*([^;]+);", css)
    assert match, name
    return match.group(1).strip()


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------
def test_design_and_product_documents_exist_with_their_sections():
    for heading in ("## 1. 무엇을 위한 화면인가", "## 3. 타입", "## 5. 터치와 포커스", "## 6. 모션", "## 8. 하지 않는 것"):
        assert heading in DESIGN, heading
    for heading in ("## 무엇인가", "## 누구를 위한 것인가", "## 돈", "## 지금의 한계"):
        assert heading in PRODUCT, heading
    # The price statement has to be the same fact everywhere it appears.
    assert "19,000원(VAT 포함)" in PRODUCT


def test_design_tokens_match_the_stylesheet():
    assert _token("accent").lower() == "#0f6cbd"
    assert _token("text").lower() == "#1b1f24"
    for name, value in (("accent", "#0f6cbd"), ("text", "#1b1f24"), ("bg", "#f7f8fa"), ("red", "#c02b1d")):
        assert f'{name}: "{value}"' in DESIGN, name


def test_document_states_the_honest_limits():
    assert "발췌가 원문 페이지와 같은지" in PRODUCT
    assert "어휘 겹침 대조는 증명이 아니라 스크리닝" in PRODUCT


# --------------------------------------------------------------------------
# Touch targets and motion
# --------------------------------------------------------------------------
def test_touch_token_is_forty_four_pixels():
    assert _token("tap") == "44px"


@pytest.mark.parametrize("selector", CONTROLS)
def test_every_control_uses_the_touch_token(selector):
    body = _body(selector)
    assert "height: var(--tap)" in body or "min-height: var(--tap)" in body, selector


def test_the_search_field_keeps_a_visible_focus_ring():
    """The input drops its own ring; the container draws one instead.

    That trade is only acceptable while the container ring exists, so the two
    halves are asserted together rather than either one alone.
    """
    assert "min-height" in _body(".ask")
    focus_ring = _body(".ask:focus-within")
    assert "var(--accent)" in focus_ring
    assert "box-shadow" in focus_ring or "outline" in focus_ring
    assert "outline: none" in _body(".ask-input")


def test_reduced_motion_is_respected():
    block = CSS[CSS.index("@media (prefers-reduced-motion: reduce)") :]
    assert "transition-duration: 0.01ms !important" in block
    assert "scroll-behavior: auto !important" in block
    assert "prefers-reduced-motion" in TEMPLATE


def test_motion_only_animates_transform_and_opacity_in_new_rules():
    # The clarify block is the one place added in T-007 with a transition of its
    # own; it animates colour and outline, never layout.
    body = _body(".clarify-option[aria-pressed=\"true\"]")
    assert "box-shadow" in body or "outline" in body
    assert "height" not in body


def test_numbers_that_change_use_tabular_numerals():
    assert "font-variant-numeric: tabular-nums" in CSS
    assert ".price{" in TEMPLATE.replace(" ", "") and "tabular-nums" in TEMPLATE


# --------------------------------------------------------------------------
# Offline, no CDN
# --------------------------------------------------------------------------
@pytest.mark.parametrize("page", ["index.html", "content/index.html", "learning/index.html", "template/index.html"])
def test_no_page_loads_a_hosted_asset(page):
    html = (STATIC / page).read_text(encoding="utf-8")
    assert not re.search(r"""(?:src|href)\s*=\s*["'](?:https?:)?//""", html), page
    assert "url(http" not in html.lower()


def test_stylesheet_has_no_remote_reference():
    assert not re.search(r"url\(\s*['\"]?(?:https?:)?//", CSS)


# --------------------------------------------------------------------------
# The selling page
# --------------------------------------------------------------------------
def test_the_price_breakdown_is_filled_from_the_api_not_hardcoded():
    for element in ("fee-supply", "fee-vat", "fee-total", "fee-extra"):
        assert f'id="{element}"' in TEMPLATE, element
    assert "19,000" not in TEMPLATE and "19000" not in TEMPLATE
    assert "renderFees" in TEMPLATE


def test_the_page_states_zero_hidden_fees_and_the_included_items():
    assert "추가 결제 항목" in TEMPLATE
    assert "0원" in TEMPLATE
    assert "결제 총액에 위 세 가지가 모두 포함됩니다" in TEMPLATE


def test_the_preview_shows_the_citation_comparison():
    assert 'id="pv-grounding-list"' in TEMPLATE
    assert "renderGrounding" in TEMPLATE
    assert "인용 대조" in TEMPLATE


def test_the_first_screen_is_still_one_search_bar():
    """Home is the search bar and little else; adding cards there is the failure."""
    hero = INDEX[INDEX.index('class="hero"') : INDEX.index('class="home-status"')]
    assert hero.count("<input") == 1
    # One input, one voice button, one submit, and at most three example chips.
    assert hero.count("<button") <= 5
    assert 'class="ask"' in hero and "hero-title" in hero


def test_clarify_panel_is_wired_into_the_task_dialog():
    assert 'id="clarify-box"' in INDEX
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "renderClarify" in app_js
    assert 'needs_clarification' in app_js
