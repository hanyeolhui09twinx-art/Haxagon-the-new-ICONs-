"""One place where every request is checked: rate limit, auth, headers.

The middleware is the enforcement point, not the routers, because a policy that
lives only on the routes that exist today silently stops covering the route
someone adds tomorrow. Routers additionally declare the bearer dependency so
the OpenAPI schema documents it; this layer is what makes the policy complete.

Order inside the app matters: the security middleware is added *before* CORS so
CORS ends up outermost and a 401/429 still carries the CORS headers a separate
frontend needs to read the error.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from ..config import settings
from .auth import authenticate_request
from .rate_limit import client_key, rate_limiter

#: Paths that never count against the request budget. Health checks run on a
#: fixed interval and must not be throttled by unrelated traffic.
RATE_LIMIT_EXEMPT = frozenset({"/api/health"})

RATE_LIMIT_HEADERS = ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), microphone=(self), camera=()",
}


class SecurityMiddleware(BaseHTTPMiddleware):
    """Apply the rate budget, the bearer check, and baseline response headers."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        extra_headers: dict[str, str] = {}

        if path.startswith("/api") and path not in RATE_LIMIT_EXEMPT:
            result = rate_limiter.check(
                client_key(request.client.host if request.client else None),
                settings.rate_limit_per_min,
            )
            if result.limit > 0:
                extra_headers["X-RateLimit-Limit"] = str(result.limit)
                extra_headers["X-RateLimit-Remaining"] = str(result.remaining)
                extra_headers["X-RateLimit-Reset"] = str(result.reset_after)
            if not result.allowed:
                return JSONResponse(
                    status_code=429,
                    content={
                        "ok": False,
                        "detail": (
                            "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요. "
                            f"({result.limit}회/분 제한)"
                        ),
                        "retry_after": result.retry_after,
                    },
                    headers={**extra_headers, **SECURITY_HEADERS, "Retry-After": str(result.retry_after)},
                )

        try:
            authenticate_request(request)
        except HTTPException as exc:
            headers = {**extra_headers, **SECURITY_HEADERS, **(exc.headers or {})}
            return JSONResponse(
                status_code=exc.status_code,
                content={"ok": False, "detail": exc.detail},
                headers=headers,
            )

        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        for name, value in extra_headers.items():
            response.headers.setdefault(name, value)
        return response


def install_security(app: FastAPI) -> None:
    """Attach the security middleware (idempotent per app instance)."""
    app.add_middleware(SecurityMiddleware)
