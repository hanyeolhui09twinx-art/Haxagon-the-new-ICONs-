"""Bearer-token authentication for the HAXAGON API.

The Control Tower is usable with nothing configured: on a laptop with no
``HAXAGON_AUTH_TOKEN`` the API behaves exactly as before (zero-config local
mode). The moment a token is configured — or the operator sets
``HAXAGON_REQUIRE_AUTH=true`` / ``HAXAGON_ENV=production`` — every ``/api``
route except ``/api/health`` requires ``Authorization: Bearer <token>``.

Verification is a constant-time comparison (``hmac.compare_digest``) so a
wrong token cannot be discovered byte by byte from response timing.

Two entry points read the same policy:

* :func:`authenticate_request` — used by the middleware, which enforces the
  whole surface including any route added later.
* :func:`require_api_auth` — a FastAPI dependency used on the mutating and
  audit routes, so the OpenAPI schema documents the scheme and those routes
  stay protected even if the middleware is ever removed.
"""

from __future__ import annotations

import hmac

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..config import settings

BEARER_SCHEME = "bearer"

#: ``/api`` paths that stay public even when auth is on. ``/api/health`` is the
#: platform health probe (Render hits it every few seconds) and carries no data
#: beyond version and engine mode.
#: ``/api`` paths that stay public even when auth is on. ``/api/health`` is the
#: platform health probe (Render hits it every few seconds) and carries no data
#: beyond version and engine mode.
PUBLIC_API_PATHS: frozenset[str] = frozenset({"/api/health"})

#: Read-only API paths a public demo page needs, with the method that stays
#: public. The content funnel summary is a set of counters and the template
#: block is configuration (a price label and an optional URL); neither carries
#: draft copy, sources, or a person. Every other method on those paths, and
#: every other ``/api/content`` route, still needs the bearer token.
PUBLIC_API_GET_PATHS: frozenset[str] = frozenset(
    {
        "/api/content/funnel",
        "/api/content/template",
        "/api/content/template/preview",
    }
)

#: Non-API paths that are always public: the landing page and its assets, the
#: crawler files, the Learning ASI review screen, the Content Studio page, and
#: the generated API docs. The *pages* are public; every API call they make is
#: still authenticated, so a token-protected server shows the shell and asks for
#: the token before it serves any data.
PUBLIC_PATHS: frozenset[str] = frozenset(
    {
        "/",
        "/learning",
        "/content",
        "/template",
        "/robots.txt",
        "/sitemap.xml",
        "/favicon.svg",
        "/manifest.webmanifest",
        "/openapi.json",
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
    }
)

#: Prefixes served without auth. Static assets are files, not data; the Google
#: Search Console verification file is fetched by Google without credentials.
PUBLIC_PREFIXES: tuple[str, ...] = ("/static/", "/google")

_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="BearerToken",
    description="Set HAXAGON_AUTH_TOKEN on the server, then send it here as `Bearer <token>`.",
)


def auth_token() -> str:
    """The configured token, or an empty string when auth is unconfigured."""
    return settings.auth_token


def token_configured() -> bool:
    return bool(auth_token())


def auth_required() -> bool:
    """True when this deployment demands a bearer token.

    ``HAXAGON_REQUIRE_AUTH=true`` (or a production environment) turns auth on
    even before a token exists. That is deliberate: a deployment that asked for
    auth but has no token fails closed (401 for everything protected) rather
    than silently serving data.
    """
    return token_configured() or settings.require_auth


def is_public_path(method: str, path: str) -> bool:
    """Whether ``method path`` may be served without a token."""
    normalized = path.rstrip("/") or "/"
    if method.upper() == "OPTIONS":
        # CORS preflight never carries the Authorization header.
        return True
    if path.startswith(PUBLIC_PREFIXES):
        return True
    if normalized in PUBLIC_PATHS:
        return True
    if normalized in PUBLIC_API_PATHS:
        return True
    return method.upper() == "GET" and normalized in PUBLIC_API_GET_PATHS


def requires_auth(method: str, path: str) -> bool:
    """Whether a request must present a valid bearer token right now."""
    if not auth_required():
        return False
    return not is_public_path(method, path)


def split_bearer(header_value: str | None) -> str | None:
    """Extract the token from an ``Authorization`` header, or return ``None``.

    Rejects anything that is not exactly ``Bearer <token>``: other schemes, an
    empty token, extra fields, or whitespace inside the token.
    """
    if not header_value:
        return None
    parts = header_value.strip().split(None, 1)
    if len(parts) != 2:
        return None
    scheme, value = parts[0], parts[1].strip()
    if scheme.lower() != BEARER_SCHEME or not value:
        return None
    if any(character.isspace() for character in value):
        return None
    return value


def tokens_match(provided: str | None, expected: str) -> bool:
    """Constant-time token comparison (``hmac.compare_digest``)."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": 'Bearer realm="haxagon"'},
    )


def authenticate_request(request: Request) -> None:
    """Raise 401 unless the request carries the configured token.

    Called by the middleware for every protected request. When auth is off this
    is a no-op, so local mode stays zero-config.
    """
    if not requires_auth(request.method, request.url.path):
        return
    provided = split_bearer(request.headers.get("authorization"))
    if provided is None:
        raise _unauthorized("Authorization: Bearer <token> 헤더가 필요합니다.")
    if not tokens_match(provided, auth_token()):
        raise _unauthorized("토큰이 올바르지 않습니다.")


def require_api_auth(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> None:
    """FastAPI dependency: same policy, expressed per route.

    Documented in OpenAPI as HTTP bearer auth. A no-op when auth is disabled.
    """
    if not auth_required():
        return
    provided = credentials.credentials if credentials is not None else None
    if not provided:
        raise _unauthorized("Authorization: Bearer <token> 헤더가 필요합니다.")
    if not tokens_match(provided, auth_token()):
        raise _unauthorized("토큰이 올바르지 않습니다.")
