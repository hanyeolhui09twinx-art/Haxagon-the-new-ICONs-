"""The web UI when a token is configured (T-002, Part 1 UI gate).

The Control Tower and the Learning ASI screen must work unchanged with no
token, and must attach `Authorization: Bearer …` to every API call when the
server asks for one. These tests check the pieces that make that true: the
shared helper is served, both pages load it before their own script, and the
settings screen exposes a real input instead of a dead badge.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "backend" / "static"


def test_token_helper_is_served(client):
    response = client.get("/static/session-token.js")
    assert response.status_code == 200
    body = response.text
    assert "global.HaxagonAuth" in body and "})(window);" in body
    assert "Authorization" in body and "Bearer" in body
    assert "sessionStorage" in body and "localStorage" in body
    # The helper must never print or transmit the token anywhere else.
    assert "console.log" not in body


def test_control_tower_loads_the_helper_before_its_own_script():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    helper = html.index("/static/session-token.js")
    app = html.index("/static/app.js")
    assert helper < app


def test_learning_screen_loads_the_helper():
    html = (STATIC / "learning" / "index.html").read_text(encoding="utf-8")
    assert "/static/session-token.js" in html
    assert "auth.headers" in html
    assert "401" in html


def test_app_js_attaches_the_token_and_retries_once_on_401():
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "auth.headers(" in source
    assert "response.status === 401" in source
    assert "promptToken" in source
    # A retry loop would hammer the server; exactly one retry is allowed.
    assert "allowRetry = true" in source and "api(path, options, false)" in source


def test_settings_screen_has_a_real_token_input(client):
    html = client.get("/").text
    for element_id in (
        "auth-token-input",
        "auth-token-save",
        "auth-token-clear",
        "auth-token-remember",
        "auth-badge",
    ):
        assert f'id="{element_id}"' in html, element_id
    assert 'type="password"' in html
    assert "HAXAGON_AUTH_TOKEN" in html


def test_meta_reports_the_auth_requirement(client):
    settings_fields = client.get("/api/meta").json()["auth"]
    assert settings_fields == {"required": False, "configured": False}
