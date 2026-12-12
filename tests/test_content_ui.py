"""The Content Studio page (T-003, Part 4).

The page is a shell: every number it shows comes from the API. So the tests
check the two things a shell can get wrong — that it is served publicly (so a
token-protected server can still show it and ask for the token), and that the
endpoints it calls are routes that actually exist.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.config import settings
from backend.main import app

PAGE = Path(__file__).resolve().parent.parent / "backend" / "static" / "content" / "index.html"
TOWER = Path(__file__).resolve().parent.parent / "backend" / "static" / "index.html"


def _route_regex(path: str) -> re.Pattern[str]:
    return re.compile("^" + re.sub(r"\{[^/]+\}", "[^/]+", path) + "$")


def _routes() -> list[tuple[set[str], re.Pattern[str]]]:
    """The OpenAPI document is the route table FastAPI itself publishes."""
    routes = []
    for path, operations in app.openapi()["paths"].items():
        methods = {method.upper() for method in operations}
        routes.append((methods, _route_regex(path)))
    return routes


#: What the page calls, with the exact methods. A path here that no route
#: matches is a broken button, and this fails before a person clicks it.
PAGE_CALLS = [
    ("GET", "/api/content/template"),
    ("GET", "/api/content/funnel"),
    ("POST", "/api/content/funnel"),
    ("POST", "/api/content/generate"),
    ("GET", "/api/content/artifacts/cnt_example"),
    ("POST", "/api/content/artifacts/cnt_example/publish"),
    ("POST", "/api/agent/approvals/apr_example/review"),
]


@pytest.mark.parametrize(("method", "path"), PAGE_CALLS)
def test_every_call_the_page_makes_is_a_real_route(method: str, path: str):
    matches = [pattern for methods, pattern in _routes() if method in methods]
    assert any(pattern.match(path) for pattern in matches), f"{method} {path} has no route"


def test_page_is_served(client):
    response = client.get("/content")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    for marker in (
        'id="topic"',
        'id="points"',
        'id="sources"',
        'id="generate"',
        'id="publish"',
        'id="checks"',
        'id="approval-box"',
        'id="package"',
        'id="template-price"',
        'id="funnel"',
        "/static/session-token.js",
    ):
        assert marker in html, marker
    assert "0.5초 훅" in html and "3초 리텐션" in html


def test_page_asks_for_a_token_through_the_shared_helper(client):
    html = client.get("/content").text
    assert "HaxagonAuth" in html
    assert 'id="haxagon-token-dialog"' not in html  # the dialog is built by the helper
    assert "promptToken" in html
    # Only local scripts: a page that needs no network to work.
    assert re.findall(r'<script src="([^"]+)"', html) == ["/static/session-token.js"]


def test_page_and_control_tower_are_public_even_with_auth_on(client):
    settings.auth_token = "s3cret-token-value"
    for path in ("/content", "/learning", "/"):
        assert client.get(path).status_code == 200, path


def test_page_data_calls_stay_protected_when_auth_is_on(client):
    settings.auth_token = "s3cret-token-value"
    assert client.post("/api/content/generate", json={"topic": "테스트 주제"}).status_code == 401
    assert client.get("/api/content/artifacts").status_code == 401


def test_control_tower_links_to_the_two_screens(client):
    html = client.get("/").text
    assert 'href="/content"' in html
    assert 'href="/learning"' in html
    # One thin line, not a new tab row: the search bar stays the only input.
    assert 'class="hero-links"' in html


def test_page_does_not_hardcode_the_price_or_the_funnel(client):
    html = PAGE.read_text(encoding="utf-8")
    assert "19,000" not in html  # comes from /api/content/template
    assert "19000" not in html
    assert "가격 정보 없음" in html  # the only fallback copy
    assert html.count("<script>") == 1


def test_static_helpers_are_local(client):
    assert client.get("/static/session-token.js").status_code == 200


def test_the_approval_card_is_unhidden_when_there_is_an_approval():
    """P0-3: ``#approval-card`` started ``hidden`` and nothing removed it.

    The publish flow told the person the buttons were "아래 3번 카드" while
    section 3 stayed ``display:none``, so a pending approval could never be
    approved from the page at all.
    """
    html = PAGE.read_text(encoding="utf-8")
    assert 'class="card hidden" id="approval-card"' in html, "the card still starts hidden"

    sync = html.split("function syncApprovalCard", 1)[1].split("function renderApproval", 1)[0]
    assert 'getElementById("approval-card")' in sync
    assert "card.classList.toggle(\"hidden\"" in sync

    render = html.split("function renderApproval", 1)[1].split("function renderPackage", 1)[0]
    assert "box.classList.remove(\"hidden\")" in render
    assert "syncApprovalCard()" in render

    package_render = html.split("function renderPackage", 1)[1].split("function renderFunnel", 1)[0]
    assert "syncApprovalCard()" in package_render
