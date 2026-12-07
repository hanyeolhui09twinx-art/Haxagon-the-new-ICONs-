"""API authentication and rate limiting (T-002, Part 1).

Every test states the deployment it is testing: local mode with no token, a
deployment with a token configured, and a deployment that demands auth but has
no token yet (which must fail closed).
"""

from __future__ import annotations

import inspect

import pytest

from backend.config import Settings, settings
from backend.security.auth import (
    auth_required,
    is_public_path,
    requires_auth,
    split_bearer,
    tokens_match,
)
from backend.security.rate_limit import SlidingWindowLimiter

PROTECTED_REQUESTS = [
    ("GET", "/api/tasks"),
    ("GET", "/api/stats"),
    ("GET", "/api/meta"),
    ("GET", "/api/memory/events"),
    ("PUT", "/api/sovereignty"),
    ("POST", "/api/learning/extract"),
    ("POST", "/api/scenario-analysis/validate"),
]


def _call(client, method: str, path: str, token: str | None = None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return client.request(method, path, headers=headers, **kwargs)


# --------------------------------------------------------------------------
# Local mode: nothing configured, nothing changes for the user
# --------------------------------------------------------------------------
def test_local_mode_needs_no_token(client, sample_task_payload):
    assert auth_required() is False
    response = client.post("/api/tasks", json=sample_task_payload)
    assert response.status_code == 201


def test_local_mode_reports_auth_not_required(client):
    body = client.get("/api/health").json()
    assert body["auth_required"] is False


# --------------------------------------------------------------------------
# Token configured: everything under /api except health needs it
# --------------------------------------------------------------------------
@pytest.mark.parametrize(("method", "path"), PROTECTED_REQUESTS)
def test_protected_routes_return_401_without_token(client, method, path):
    settings.auth_token = "s3cret-token-value"
    response = _call(client, method, path, json={} if method in {"POST", "PUT"} else None)
    assert response.status_code == 401
    assert response.json()["detail"]
    assert response.headers["WWW-Authenticate"].startswith("Bearer")


def test_valid_token_reaches_the_handler(client, sample_task_payload):
    settings.auth_token = "s3cret-token-value"
    response = _call(client, "POST", "/api/tasks", token="s3cret-token-value", json=sample_task_payload)
    assert response.status_code == 201
    assert response.json()["ok"] is True


@pytest.mark.parametrize(
    "authorization",
    [
        "Bearer wrong-token",
        "Basic s3cret-token-value",
        "Bearer",
        "Bearer ",
        "s3cret-token-value",
        "Bearer s3cret token",
    ],
)
def test_malformed_or_wrong_authorization_is_rejected(client, authorization):
    settings.auth_token = "s3cret-token-value"
    response = client.get("/api/tasks", headers={"Authorization": authorization})
    assert response.status_code == 401


def test_surrounding_whitespace_in_the_header_is_tolerated(client):
    settings.auth_token = "s3cret-token-value"
    response = client.get("/api/tasks", headers={"Authorization": "  Bearer   s3cret-token-value  "})
    assert response.status_code == 200


def test_token_comparison_uses_hmac_compare_digest():
    source = inspect.getsource(tokens_match)
    assert "hmac.compare_digest" in source
    assert "==" not in source


def test_tokens_match_is_false_for_empty_values():
    assert tokens_match(None, "token") is False
    assert tokens_match("", "token") is False
    assert tokens_match("token", "") is False
    assert tokens_match("token", "token") is True


def test_split_bearer_accepts_only_bearer_scheme():
    assert split_bearer("Bearer abc") == "abc"
    assert split_bearer("bearer abc") == "abc"
    assert split_bearer("Token abc") is None
    assert split_bearer("Bearer") is None
    assert split_bearer(None) is None


def test_health_and_landing_page_stay_public_with_token_set(client):
    settings.auth_token = "s3cret-token-value"
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/robots.txt").status_code == 200
    assert client.get("/sitemap.xml").status_code == 200
    assert client.get("/favicon.svg").status_code == 200
    assert client.get("/manifest.webmanifest").status_code == 200
    assert client.get("/learning").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_openapi_documents_the_bearer_scheme(client):
    schema = client.get("/openapi.json").json()
    schemes = schema["components"]["securitySchemes"]
    assert "BearerToken" in schemes
    assert schemes["BearerToken"]["scheme"] == "bearer"


# --------------------------------------------------------------------------
# Fail closed: auth demanded, no token configured
# --------------------------------------------------------------------------
def test_require_auth_without_token_fails_closed(client):
    settings.auth_token = ""
    settings.require_auth = True
    response = client.get("/api/tasks")
    assert response.status_code == 401
    # The health probe stays reachable so a platform can report the problem.
    assert client.get("/api/health").status_code == 200


def test_production_environment_requires_auth_by_default(monkeypatch):
    monkeypatch.setenv("HAXAGON_ENV", "production")
    monkeypatch.delenv("HAXAGON_REQUIRE_AUTH", raising=False)
    monkeypatch.delenv("HAXAGON_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("HAXAGON_API_TOKEN", raising=False)
    assert Settings().require_auth is True


def test_api_token_alias_is_accepted(monkeypatch):
    monkeypatch.delenv("HAXAGON_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("HAXAGON_API_TOKEN", "alias-token")
    assert Settings().auth_token == "alias-token"


# --------------------------------------------------------------------------
# Path policy
# --------------------------------------------------------------------------
def test_requires_auth_follows_the_public_allowlist():
    settings.auth_token = "s3cret-token-value"
    assert requires_auth("GET", "/api/tasks") is True
    assert requires_auth("POST", "/api/tasks") is True
    assert requires_auth("GET", "/api/health") is False
    assert requires_auth("GET", "/") is False
    assert requires_auth("OPTIONS", "/api/tasks") is False
    assert is_public_path("GET", "/learning") is True
    assert is_public_path("GET", "/static/styles.css") is True


# --------------------------------------------------------------------------
# Rate limiting
# --------------------------------------------------------------------------
def test_rate_limit_returns_429_after_the_budget(client):
    settings.rate_limit_per_min = 3
    for _ in range(3):
        response = client.get("/api/meta")
        assert response.status_code == 200
        assert response.headers["X-RateLimit-Limit"] == "3"
    blocked = client.get("/api/meta")
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert "너무 많습니다" in blocked.json()["detail"]


def test_rate_limit_is_disabled_at_zero(client):
    settings.rate_limit_per_min = 0
    for _ in range(10):
        assert client.get("/api/meta").status_code == 200


def test_health_endpoint_is_exempt_from_rate_limiting(client):
    settings.rate_limit_per_min = 2
    for _ in range(6):
        assert client.get("/api/health").status_code == 200


def test_rate_limit_window_slides():
    now = [1000.0]
    limiter = SlidingWindowLimiter(window_seconds=60.0, clock=lambda: now[0])
    assert limiter.check("client", 2).allowed is True
    assert limiter.check("client", 2).allowed is True
    blocked = limiter.check("client", 2)
    assert blocked.allowed is False
    assert blocked.retry_after == 60
    now[0] += 61
    assert now[0] and limiter.check("client", 2).allowed is True


def test_rate_limit_is_per_client():
    now = [1000.0]
    limiter = SlidingWindowLimiter(window_seconds=60.0, clock=lambda: now[0])
    assert limiter.check("a", 1).allowed is True
    assert limiter.check("a", 1).allowed is False
    assert limiter.check("b", 1).allowed is True


# --------------------------------------------------------------------------
# Response headers
# --------------------------------------------------------------------------
def test_security_headers_are_present(client):
    response = client.get("/api/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


# --------------------------------------------------------------------------
# CORS: the preflight for every method the API actually serves
# --------------------------------------------------------------------------
def test_cors_preflight_allows_the_methods_the_api_serves(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import create_app

    monkeypatch.setattr(settings, "cors_origins", ["https://app.example"])
    with TestClient(create_app()) as cors_client:
        preflight = cors_client.options(
            "/api/sovereignty",
            headers={
                "Origin": "https://app.example",
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
    allowed = preflight.headers.get("access-control-allow-methods", "")
    assert "PUT" in allowed
    assert "POST" in allowed and "DELETE" in allowed
