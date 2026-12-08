"""The template offer page (T-005) and the preview behind it.

The page's claim is deliberately narrow: the offer state is configuration and
the preview is what *this* server's engine produced a moment ago. These tests
hold it to that.

* the price never appears in the file (it comes from the API, so a price change
  cannot leave an old number in the copy),
* the preview is the real checker's output, not a stored sample,
* the public call writes nothing: no artifact row, no funnel event,
* no request input reaches the generator, so an anonymous caller cannot make
  the server draft arbitrary copy,
* every call the page makes is a route that exists.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import func, select

from backend.config import settings
from backend.main import app
from backend.models.content import ContentArtifact, FunnelMetric
from backend.services import content_service

PAGE = Path(__file__).resolve().parent.parent / "backend" / "static" / "template" / "index.html"
PREVIEW_ROUTE = "/api/content/template/preview"

#: Everything the page fetches, with the exact method. A path here with no
#: route is a broken button, and this fails before a visitor clicks it.
PAGE_CALLS = [
    ("GET", "/api/content/template"),
    ("GET", PREVIEW_ROUTE),
]


def _route_regex(path: str) -> re.Pattern[str]:
    return re.compile("^" + re.sub(r"\{[^/]+\}", "[^/]+", path) + "$")


@pytest.mark.parametrize(("method", "path"), PAGE_CALLS)
def test_every_call_the_page_makes_is_a_real_route(method: str, path: str) -> None:
    for route_path, operations in app.openapi()["paths"].items():
        if method in {name.upper() for name in operations} and _route_regex(route_path).match(path):
            return
    raise AssertionError(f"{method} {path} has no route")


def test_page_is_served_with_the_sections_it_claims(client) -> None:
    response = client.get("/template")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")

    html = response.text
    for marker in (
        'id="price"',
        'id="offer-state"',
        'id="preview"',
        'id="preview-run"',
        'id="pv-checks"',
        'id="inside-notice"',
        'id="not-title"',
        'id="data-title"',
        'href="/content"',
        'href="/"',
    ):
        assert marker in html, marker
    # The limits are stated as their own section, not as fine print.
    assert "SNS 자동 업로드가 아닙니다" in html
    assert "팩트체크 도구가 아닙니다" in html
    assert "결제 기능이 없습니다" in html
    assert "성과를 보장하지 않습니다" in html


def test_page_and_preview_are_public_even_with_auth_on(client) -> None:
    settings.auth_token = "s3cret-token-value"

    assert client.get("/template").status_code == 200
    assert client.get(PREVIEW_ROUTE).status_code == 200
    # The rest of the content surface stays behind the token.
    assert client.get("/api/content/artifacts").status_code == 401
    assert client.post("/api/content/generate", json={"topic": "테스트 주제"}).status_code == 401


def test_preview_returns_this_engines_real_output(client) -> None:
    expected = content_service.preview_artifact(content_service.PREVIEW_REQUEST)
    body = client.get(PREVIEW_ROUTE).json()

    assert body["ok"] is True
    assert body["stored"] is False
    assert body["engine"] == "local"
    assert body["llm_used"] is False

    preview = body["preview"]
    assert preview["hook_0_5s"] == expected["artifact"]["hook_0_5s"]
    assert preview["retention_3s"] == expected["artifact"]["retention_3s"]
    assert preview["body"] == expected["artifact"]["body"]
    assert preview["digest"] == expected["digest"]
    assert len(preview["digest"]) == 64


def test_preview_passes_every_check_in_the_policy_table(client) -> None:
    body = client.get(PREVIEW_ROUTE).json()
    policy = body["policy"]

    # The example on the landing page must be one the checker actually accepts;
    # a preview that failed its own check would be an odd thing to sell.
    assert policy["passed"] is True
    assert policy["verdict"] == "pass"
    assert policy["version"] == content_service.POLICY_VERSION

    expected_ids = [item["id"] for item in content_service.check_policy(
        content_service.preview_artifact(content_service.PREVIEW_REQUEST)["artifact"]
    )["checks"]]
    assert [item["id"] for item in policy["checks"]] == expected_ids
    assert len(policy["checks"]) == 15
    assert all(item["passed"] for item in policy["checks"])


def test_preview_cites_a_source_a_visitor_can_open(client) -> None:
    preview = client.get(PREVIEW_ROUTE).json()["preview"]

    assert preview["sources"], "the preview must show at least one source"
    source = preview["sources"][0]
    assert source["url"].startswith("https://github.com/hanyeolhui09twinx-art/")
    assert preview["sources_verified"] is True
    # And it says exactly what "verified" means here: the sentence is compared
    # with the excerpt the author supplied, not with the live page.
    assert "발췌" in preview["sources_note"] and "원문 페이지" in preview["sources_note"]


def test_preview_writes_nothing(db, client) -> None:
    before_artifacts = db.scalar(select(func.count()).select_from(ContentArtifact))
    before_funnel = db.scalar(select(func.count()).select_from(FunnelMetric))

    assert client.get(PREVIEW_ROUTE).status_code == 200
    assert client.get(PREVIEW_ROUTE).status_code == 200

    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ContentArtifact)) == before_artifacts
    assert db.scalar(select(func.count()).select_from(FunnelMetric)) == before_funnel


def test_preview_is_reproducible(client) -> None:
    first = client.get(PREVIEW_ROUTE).json()
    second = client.get(PREVIEW_ROUTE).json()

    # Only the check timestamp may differ: the copy, the digest and the verdict
    # are deterministic, which is what lets the page call it a preview.
    assert first["preview"] == second["preview"]
    assert first["policy"]["checks"] == second["policy"]["checks"]


def test_no_request_input_reaches_the_generator(client) -> None:
    plain = client.get(PREVIEW_ROUTE).json()

    # A query string is ignored: the payload is the module constant.
    crafted = client.get(
        PREVIEW_ROUTE + "?topic=%EC%95%85%EC%84%B1%20%ED%99%8D%EB%B3%B4&platform=tiktok"
    ).json()
    assert crafted["preview"] == plain["preview"]

    # And the route is read-only: there is nothing to post to.
    assert client.post(PREVIEW_ROUTE, json={"topic": "악성 홍보"}).status_code == 405


def test_the_count_written_on_the_page_matches_the_checker(client) -> None:
    """The page says "정책 검사 15항목" — so the checker really has to have 15.

    A hardcoded count in sales copy is exactly the kind of number that goes
    stale the moment a check is added, so it is asserted here rather than left
    to trust.
    """
    html = PAGE.read_text(encoding="utf-8")
    actual = len(
        content_service.preview_artifact(content_service.PREVIEW_REQUEST)["verdict"]["checks"]
    )
    assert f"정책 검사 {actual}항목" in html


def test_page_does_not_hardcode_the_price_or_the_offer_state(client) -> None:
    html = PAGE.read_text(encoding="utf-8")

    assert "19,000" not in html
    assert "19000" not in html
    assert "가격 정보 없음" in html  # the only fallback copy
    # The page ships exactly one inline script and no external one.
    assert html.count("<script>") == 1
    assert "<script src=" not in html


def test_page_carries_seo_metadata(client) -> None:
    html = client.get("/template").text

    assert "<title>" in html and "HAXAGON" in html
    assert 'name="robots" content="index, follow"' in html
    assert 'property="og:title"' in html
    assert 'property="og:description"' in html
    description = re.search(r'name="description" content="([^"]+)"', html)
    assert description is not None
    assert 80 <= len(description.group(1)) <= 400
    assert any("\uac00" <= ch <= "\ud7a3" for ch in description.group(1)), "Korean copy expected"
