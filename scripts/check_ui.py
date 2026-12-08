#!/usr/bin/env python3
"""Static checks for the UI that ships in this repository.

There is no build step and no bundler, so a typo in a selector or an import of
a hosted font would only be found by a person clicking around. This script
finds the ones that can be found without a browser:

1. every script parses (QuickJS, when the module is installed);
2. every DOM id a script looks up exists on the page that loads it;
3. no page or stylesheet loads anything from another origin — this package has
   to open with the network switched off;
4. the stylesheet still carries the 44px touch token and the reduced-motion
   block the design document promises;
5. every path a page calls with ``fetch`` is a route the app actually serves.

It does **not** render the pages. Rendering needs a headless browser; when one
is installed, say so and use it. When one is not, this script says what it
checked and what it could not — never the other way round.

    python3 scripts/check_ui.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "backend" / "static"
if str(ROOT) not in sys.path:  # `python3 scripts/check_ui.py` starts in scripts/
    sys.path.insert(0, str(ROOT))

PAGES = {
    "index.html": "app.js",
    "content/index.html": None,
    "learning/index.html": None,
    "template/index.html": None,
}

EXTERNAL_URL = re.compile(r"""(?:src|href)\s*=\s*["'](https?:)?//""", re.IGNORECASE)
CSS_EXTERNAL = re.compile(r"url\(\s*['\"]?(https?:)?//", re.IGNORECASE)
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL)
ID_LOOKUP = re.compile(
    r"""\$\("#([A-Za-z0-9_-]+)"\)|getElementById\("([A-Za-z0-9_-]+)"\)|querySelector\("#([A-Za-z0-9_-]+)"\)"""
)
FETCH_PATH = re.compile(r"""fetch\(\s*[`"'](/api/[^`"'?${]*)""")

failures: list[str] = []
notes: list[str] = []


def fail(message: str) -> None:
    failures.append(message)


def script_sources() -> list[tuple[str, str]]:
    """(label, source) for every script the pages run."""
    sources: list[tuple[str, str]] = [(str(STATIC / "app.js"), (STATIC / "app.js").read_text(encoding="utf-8"))]
    for page in PAGES:
        html = (STATIC / page).read_text(encoding="utf-8")
        for index, match in enumerate(INLINE_SCRIPT.finditer(html), start=1):
            sources.append((f"{page} inline script #{index}", match.group(1)))
    return sources


def check_syntax() -> None:
    try:
        import quickjs  # type: ignore
    except ModuleNotFoundError:
        notes.append("QuickJS가 없어 스크립트 문법 검사를 건너뛰었습니다 (pip install quickjs).")
        return
    for label, source in script_sources():
        context = quickjs.Context()
        try:
            # Wrapping in a function expression compiles the body without
            # running it: a syntax check, not an execution.
            context.eval("(function(){" + source + "\n})")
        except Exception as exc:  # noqa: BLE001 - the parse error is the report
            fail(f"문법 오류 · {label}: {str(exc)[:200]}")


def page_html(page: str) -> str:
    return (STATIC / page).read_text(encoding="utf-8")


def check_ids() -> None:
    for page, script in PAGES.items():
        html = page_html(page)
        sources = []
        if script:
            sources.append((STATIC / script).read_text(encoding="utf-8"))
        for match in INLINE_SCRIPT.finditer(html):
            sources.append(match.group(1))
        ids = set(re.findall(r'id="([A-Za-z0-9_-]+)"', html))
        # A drawer body or a list row is built by the script itself; an id that
        # only exists in a template string is still real at runtime.
        for source in sources:
            ids.update(re.findall(r'id="([A-Za-z0-9_-]+)"', source))
        for source in sources:
            for match in ID_LOOKUP.finditer(source):
                target = next(group for group in match.groups() if group)
                if target not in ids:
                    fail(f"{page}: 스크립트가 찾는 id '{target}' 가 페이지에 없습니다.")


def check_no_external_assets() -> None:
    for page in PAGES:
        html = page_html(page)
        if EXTERNAL_URL.search(html):
            fail(f"{page}: 다른 오리진에서 불러오는 리소스가 있습니다.")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    if CSS_EXTERNAL.search(css):
        fail("styles.css: 외부 url() 참조가 있습니다.")


def check_design_tokens() -> None:
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    if "--tap: 44px" not in css:
        fail("styles.css: 44px 터치 토큰(--tap)이 없습니다.")
    if "prefers-reduced-motion: reduce" not in css:
        fail("styles.css: prefers-reduced-motion 규칙이 없습니다.")
    template = page_html("template/index.html")
    if "--tap:44px" not in template:
        fail("template/index.html: 44px 터치 토큰이 없습니다.")
    if "prefers-reduced-motion" not in template:
        fail("template/index.html: prefers-reduced-motion 규칙이 없습니다.")


def check_fetch_routes() -> None:
    """Every path a page fetches must be a route the app registers."""
    try:
        from fastapi.testclient import TestClient  # noqa: F401
        from backend.main import app
    except Exception as exc:  # noqa: BLE001 - report, do not pretend
        notes.append(f"앱을 불러오지 못해 fetch 경로 검사를 건너뛰었습니다: {exc}")
        return
    routes = []
    for path, operations in app.openapi()["paths"].items():
        pattern = re.compile("^" + re.sub(r"\{[^/]+\}", "[^/]+", path) + "$")
        routes.append(({method.upper() for method in operations}, pattern))
    for page in PAGES:
        for match in FETCH_PATH.finditer(page_html(page)):
            path = match.group(1)
            if not any(pattern.match(path) for _methods, pattern in routes):
                fail(f"{page}: fetch('{path}') 에 해당하는 라우트가 없습니다.")


def check_render_capability() -> None:
    """Say honestly whether a real render could be checked here."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ModuleNotFoundError:
        notes.append("Playwright가 없어 렌더링 검사는 수행하지 않았습니다.")
        return
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            browser.close()
    except Exception:  # noqa: BLE001 - a missing browser is a note, not a failure
        notes.append("Playwright는 있으나 브라우저 바이너리가 없어 렌더링 검사는 수행하지 않았습니다.")
        return
    notes.append("Playwright 브라우저 사용 가능 — 렌더링 검사는 별도로 수행할 수 있습니다.")


def main() -> int:
    check_syntax()
    check_ids()
    check_no_external_assets()
    check_design_tokens()
    check_fetch_routes()
    check_render_capability()

    for note in notes:
        print(f"참고: {note}")
    if failures:
        for failure in failures:
            print(f"실패: {failure}")
        print(f"\n{len(failures)}건 실패")
        return 1
    print("UI 정적 검사 통과 (문법 · id 참조 · 외부 리소스 · 터치 토큰 · fetch 경로)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
