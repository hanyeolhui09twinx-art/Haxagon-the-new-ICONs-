"""HAXAGON Control Tower — FastAPI application entry point.

One process serves both the API and the Control Tower UI, backed by a local
SQLite file. That is what makes the same build usable as:

* a web service behind Docker / a small VM (always on), and
* a downloaded package that runs on a laptop with no network at all.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from html import escape as html_escape
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from .config import settings
from .database import init_db
from .routers import (
    audit_router,
    content_router,
    learning_router,
    memory_router,
    scenario_analysis_router,
    system_router,
    tasks_router,
)
from .security.middleware import install_security
from .security.redaction import install_log_redaction

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_FILE = STATIC_DIR / "index.html"
# Learning ASI review screen. Served on its own path so it never competes with
# the Control Tower's single-page surface (and never merges into its files).
LEARNING_FILE = STATIC_DIR / "learning" / "index.html"
# Content Studio: draft → policy check → human approval → publish package, with
# the five-stage funnel. Its own path for the same reason as /learning.
CONTENT_FILE = STATIC_DIR / "content" / "index.html"

# Google Search Console "HTML file" ownership verification. Google fetches this
# exact path at the site root and compares the body byte-for-byte, so the file
# under ``static/`` is the single source of truth and is served unchanged.
GOOGLE_VERIFICATION_PATH = "/google359d76d517f13dd8.html"
GOOGLE_VERIFICATION_FILE = STATIC_DIR / "google359d76d517f13dd8.html"


def public_base_url(request: Request) -> str:
    """Absolute origin for crawler-facing files.

    Order: ``PUBLIC_BASE_URL`` (or Render's ``RENDER_EXTERNAL_URL``) first,
    then the request origin (which honours proxy headers), so the same build
    emits correct URLs on a laptop, in Docker and on a hosted platform.
    """
    if settings.public_base_url:
        return settings.public_base_url
    return str(request.base_url).rstrip("/")


ROBOTS_TXT = """User-agent: *
Allow: /

# The API and the interactive API docs are not landing pages.
Disallow: /api/
Disallow: /docs
Disallow: /redoc

Sitemap: {base}/sitemap.xml
"""

SITEMAP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>{base}/</loc>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
</urlset>
"""


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    # Every log line under the `haxagon` logger is redacted before it is
    # written, so a token quoted in a warning cannot end up in a log file.
    install_log_redaction()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        description=(
            "Personal AI Agent orchestrating specialized ASI modules: "
            "Coding, Verification, Industry Intelligence, Future Impact, Governance. "
            "Task-driven, evidence-first, offline-capable."
        ),
        lifespan=lifespan,
    )

    # Security runs before CORS is added, so CORS stays the outermost layer and
    # a 401/429 response still carries the headers a separate frontend reads.
    install_security(app)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=False,
            # PUT was missing here while PUT /api/sovereignty existed: a
            # separate frontend's preflight for it used to fail.
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )

    app.include_router(system_router)
    app.include_router(tasks_router)
    app.include_router(scenario_analysis_router)
    app.include_router(learning_router)
    app.include_router(memory_router)
    app.include_router(content_router)
    app.include_router(audit_router)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def control_tower() -> FileResponse:
        return FileResponse(INDEX_FILE, media_type="text/html")

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")

    @app.get("/learning", include_in_schema=False)
    def learning_review() -> FileResponse:
        """Human approval gate for learned rules, plus raw-memory search."""
        return FileResponse(LEARNING_FILE, media_type="text/html")

    @app.get("/content", include_in_schema=False)
    def content_studio() -> FileResponse:
        """Content workflow: draft, policy check, approval, publish package, funnel."""
        return FileResponse(CONTENT_FILE, media_type="text/html")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest() -> FileResponse:
        return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get(GOOGLE_VERIFICATION_PATH, include_in_schema=False)
    def google_site_verification() -> FileResponse:
        """Search Console HTML-file verification at the site root.

        The response is the verification file itself (53 bytes, no added
        markup or newline), which is what Google's checker expects.
        """
        return FileResponse(
            GOOGLE_VERIFICATION_FILE,
            media_type="text/html",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/robots.txt", include_in_schema=False)
    def robots(request: Request) -> PlainTextResponse:
        """Crawl policy: the Control Tower landing page is public."""
        return PlainTextResponse(
            ROBOTS_TXT.format(base=public_base_url(request)),
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/sitemap.xml", include_in_schema=False)
    def sitemap(request: Request) -> Response:
        """Single canonical page: the Control Tower UI at ``/``."""
        return Response(
            SITEMAP_XML.format(base=html_escape(public_base_url(request))),
            media_type="application/xml",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    return app


app = create_app()
