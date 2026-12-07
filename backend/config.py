"""Runtime configuration for HAXAGON.

Every value has a safe default so the Control Tower starts with nothing
configured at all (offline mode). Environment variables are the only inputs;
no cloud service is contacted unless an LLM endpoint is explicitly enabled.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: Named chat-completions presets. Anything the operator types that is not
#: ``none`` and not a preset is treated as an OpenAI-compatible endpoint, which
#: is how local models (Ollama, LM Studio, vLLM) have always been wired.
LLM_PRESETS: dict[str, dict[str, object]] = {
    "github_models": {
        "base_url": "https://models.github.ai/inference",
        "model": "openai/gpt-4o-mini",
        "api_key_envs": ("HAXAGON_LLM_API_KEY", "GITHUB_MODELS_TOKEN", "GITHUB_TOKEN"),
        "requires_key": True,
    },
    "openai_compatible": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "api_key_envs": ("HAXAGON_LLM_API_KEY", "OPENAI_API_KEY"),
        "requires_key": False,
    },
}

#: Provider aliases accepted in HAXAGON_LLM_PROVIDER.
PROVIDER_ALIASES = {"github": "github_models", "github-models": "github_models", "github_models": "github_models"}


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


class Settings:
    """Settings read once at import time from the environment."""

    def __init__(self) -> None:
        self.app_name: str = "HAXAGON Control Tower"
        self.version: str = "1.0.0"

        # --- storage -----------------------------------------------------
        self.db_path: Path = Path(
            os.getenv("HAXAGON_DB_PATH", str(PROJECT_ROOT / "data" / "haxagon.db"))
        )
        self.database_url: str = os.getenv("HAXAGON_DATABASE_URL", "").strip()

        # --- optional LLM hook -------------------------------------------
        # "none" keeps the deterministic local engine. "github_models" selects
        # the GitHub Models preset; any other value is an OpenAI-compatible
        # chat-completions endpoint. A preset never overrides an explicit
        # HAXAGON_LLM_BASE_URL / _MODEL: the operator's value wins.
        raw_provider = os.getenv("HAXAGON_LLM_PROVIDER", "none").strip().lower()
        self.llm_provider: str = raw_provider.replace(" ", "_")
        if self.llm_provider in PROVIDER_ALIASES:
            self.llm_provider = PROVIDER_ALIASES[self.llm_provider]
        self.llm_preset: str = (
            "github_models" if self.llm_provider == "github_models" else "openai_compatible"
        )
        preset = LLM_PRESETS[self.llm_preset]
        self.llm_base_url: str = (
            os.getenv("HAXAGON_LLM_BASE_URL", "").strip() or str(preset["base_url"])
        ).rstrip("/")
        self.llm_api_key: str = next(
            (
                os.getenv(name, "").strip()
                for name in preset["api_key_envs"]  # type: ignore[union-attr]
                if os.getenv(name, "").strip()
            ),
            "",
        )
        self.llm_model: str = os.getenv("HAXAGON_LLM_MODEL", "").strip() or str(preset["model"])
        self.llm_max_tokens: int = max(1, _env_int("HAXAGON_LLM_MAX_TOKENS", 512))
        self.llm_timeout: float = float(os.getenv("HAXAGON_LLM_TIMEOUT", "40"))

        # --- behaviour ----------------------------------------------------
        # When false, the request only creates the task and the operator
        # presses "run" in the Control Tower.
        self.auto_run: bool = _env_bool("HAXAGON_AUTO_RUN", True)
        # Number of scenarios the local engine always produces (>= 2 by policy).
        self.min_scenarios: int = 2
        self.max_scenarios: int = 4

        # --- commerce -----------------------------------------------------
        # The paid template the content funnel points at. Configuration only:
        # HAXAGON displays the label and counts clicks; it never charges. The
        # label is derived from the price unless the operator overrides it, so
        # a price change cannot leave an old price in published copy.
        self.template_name: str = (
            os.getenv("HAXAGON_TEMPLATE_NAME", "").strip() or "HAXAGON 콘텐츠 템플릿"
        )
        self.template_price_krw: int = max(0, _env_int("HAXAGON_TEMPLATE_PRICE_KRW", 19000))
        self.template_price_label: str = (
            os.getenv("HAXAGON_TEMPLATE_PRICE_LABEL", "").strip()
            or f"{self.template_price_krw:,}원(VAT 포함)"
        )
        self.template_currency: str = os.getenv("HAXAGON_TEMPLATE_CURRENCY", "KRW").strip() or "KRW"
        # Empty until a sales page exists. An empty value keeps the CTA visible
        # as copy but without a link, rather than pointing at a dead URL.
        self.template_cta_url: str = os.getenv("HAXAGON_TEMPLATE_CTA_URL", "").strip()

        # --- public URL (SEO: robots.txt / sitemap.xml) -------------------
        # Explicit PUBLIC_BASE_URL wins. On Render the platform injects
        # RENDER_EXTERNAL_URL, so a blueprint deploy needs no extra input.
        self.public_base_url: str = (
            os.getenv("PUBLIC_BASE_URL", "").strip()
            or os.getenv("RENDER_EXTERNAL_URL", "").strip()
        ).rstrip("/")

        # --- security -----------------------------------------------------
        # A bearer token is optional: with none set and no requirement, the app
        # is the zero-config local Control Tower it has always been. Setting
        # either variable protects every /api route except /api/health.
        self.auth_token: str = (
            os.getenv("HAXAGON_AUTH_TOKEN", "").strip()
            or os.getenv("HAXAGON_API_TOKEN", "").strip()
        )
        self.environment: str = os.getenv("HAXAGON_ENV", "local").strip().lower()
        self.require_auth: bool = _env_bool(
            "HAXAGON_REQUIRE_AUTH", self.environment in {"production", "prod"}
        )
        # Requests per minute per client; 0 disables the limiter.
        self.rate_limit_per_min: int = _env_int("HAXAGON_RATE_LIMIT_PER_MIN", 120)

        # --- misc ---------------------------------------------------------
        self.cors_origins: list[str] = [
            origin.strip()
            for origin in os.getenv("HAXAGON_CORS_ORIGINS", "").split(",")
            if origin.strip()
        ]
        self.testing: bool = _env_bool("HAXAGON_TESTING", False)

    # ------------------------------------------------------------------
    @property
    def auth_required(self) -> bool:
        """True when protected routes demand a bearer token."""
        return bool(self.auth_token) or self.require_auth

    @property
    def offline(self) -> bool:
        """True when the app runs entirely from local resources."""
        return not self.llm_enabled

    @property
    def llm_configured(self) -> bool:
        """A provider was named, whether or not it is usable yet."""
        return self.llm_provider not in {"", "none", "off", "disabled"}

    @property
    def llm_base_url_valid(self) -> bool:
        """Only http(s) with a host — the one scheme allowlist that matters."""
        try:
            parsed = urlsplit(self.llm_base_url)
        except ValueError:
            return False
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    @property
    def llm_ready_reason(self) -> str:
        """Why the provider is (not) usable, in one phrase, for /api/meta."""
        if not self.llm_configured:
            return "provider is none"
        if not self.llm_base_url_valid:
            return "base URL must be http(s) with a host"
        if LLM_PRESETS[self.llm_preset]["requires_key"] and not self.llm_api_key:
            return "missing API token (set GITHUB_MODELS_TOKEN or HAXAGON_LLM_API_KEY)"
        return "ready"

    @property
    def llm_enabled(self) -> bool:
        """True only when a call could actually succeed.

        A configured provider with an invalid base URL or a missing token is
        reported as offline: the deterministic local engine runs, and no
        request is attempted that is known to fail.
        """
        return self.llm_ready_reason == "ready"

    @property
    def is_github_models(self) -> bool:
        return self.llm_configured and self.llm_preset == "github_models"

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.db_path}"


settings = Settings()
