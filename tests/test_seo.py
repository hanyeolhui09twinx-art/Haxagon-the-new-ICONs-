"""SEO surface: robots.txt, sitemap.xml, and landing-page metadata.

These are what a crawler (Googlebot, Bingbot, social previews) actually sees,
so they are asserted against the served responses rather than the source file.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from backend.config import settings

SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

GOOGLE_VERIFICATION_FILE = "/google359d76d517f13dd8.html"
GOOGLE_VERIFICATION_TOKEN = "XlAa48WYfZkCrmX5huAj8iodhlfpGtWDDXCEKSPCGQw"
GOOGLE_VERIFICATION_BODY = "google-site-verification: google359d76d517f13dd8.html"


class _HeadParser(HTMLParser):
    """Collect <title> and every <meta> tag keyed by name/property/http-equiv."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: (value or "") for key, value in attrs}
        if tag == "meta":
            key = values.get("name") or values.get("property") or values.get("http-equiv")
            if key:
                self.meta[key.lower()] = values.get("content", "")
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data


def _parse_head(html: str) -> _HeadParser:
    parser = _HeadParser()
    parser.feed(html)
    return parser


def test_robots_txt_allows_crawling_and_points_to_sitemap(client):
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")

    body = response.text
    assert "User-agent: *" in body
    assert "Allow: /" in body
    assert "Sitemap: http://testserver/sitemap.xml" in body


def test_robots_txt_uses_public_base_url(client, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://haxagon.example.com")
    body = client.get("/robots.txt").text
    assert "Sitemap: https://haxagon.example.com/sitemap.xml" in body
    assert "testserver" not in body


def test_sitemap_is_valid_xml_with_the_landing_page(client):
    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")

    root = ET.fromstring(response.text)
    assert root.tag == f"{SITEMAP_NS}urlset"

    locations = [loc.text for loc in root.iter(f"{SITEMAP_NS}loc")]
    # The Control Tower UI, and the one page that describes the paid offer.
    assert locations == ["http://testserver/", "http://testserver/template"]
    # Interactive API docs are not a landing page and must stay out.
    assert "/docs" not in response.text


def test_sitemap_uses_public_base_url(client, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://haxagon.example.com")
    root = ET.fromstring(client.get("/sitemap.xml").text)
    locations = [loc.text for loc in root.iter(f"{SITEMAP_NS}loc")]
    assert locations == [
        "https://haxagon.example.com/",
        "https://haxagon.example.com/template",
    ]


def test_landing_page_has_seo_and_opengraph_metadata(client):
    head = _parse_head(client.get("/").text)

    assert "HAXAGON" in head.title
    assert "Control Tower" in head.title

    description = head.meta["description"]
    assert any("\uac00" <= ch <= "\ud7a3" for ch in description), "Korean copy expected"
    assert "local-first" in description.lower()
    assert 80 <= len(description) <= 350

    assert "HAXAGON" in head.meta["keywords"]
    assert "퍼스널 AI 에이전트" in head.meta["keywords"]
    assert "특화 ASI" in head.meta["keywords"]
    assert "index" in head.meta["robots"] and "follow" in head.meta["robots"]

    assert "HAXAGON" in head.meta["og:title"]
    assert head.meta["og:type"] == "website"
    assert head.meta["og:description"]
    assert head.meta["og:site_name"]


def test_landing_page_carries_google_site_verification_meta(client):
    head = _parse_head(client.get("/").text)
    assert head.meta["google-site-verification"] == GOOGLE_VERIFICATION_TOKEN


def test_google_site_verification_file_is_served_at_the_site_root(client):
    response = client.get(GOOGLE_VERIFICATION_FILE)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    # Google compares the body, so it must arrive byte-for-byte: no HTML wrapper,
    # no added metadata and no trailing newline.
    assert response.text == GOOGLE_VERIFICATION_BODY
    assert response.content == GOOGLE_VERIFICATION_BODY.encode("utf-8")
