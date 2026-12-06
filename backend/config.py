"""Runtime configuration for HAXAGON.

Every value has a safe default so the Control Tower starts with nothing
configured at all (offline mode). Environment variables are the only inputs;
no cloud service is contacted unless an LLM endpoint is explicitly enabled.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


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
        # "none" keeps the deterministic local engine. Any other value is
        # treated as an OpenAI-compatible chat-completions endpoint.
        self.llm_provider: str = os.getenv("HAXAGON_LLM_PROVIDER", "none").strip().lower()
        self.llm_base_url: str = os.getenv(
            "HAXAGON_LLM_BASE_URL", "https://api.openai.com/v1"
        ).rstrip("/")
        self.llm_api_key: str = os.getenv("HAXAGON_LLM_API_KEY", "").strip()
        self.llm_model: str = os.getenv("HAXAGON_LLM_MODEL", "gpt-4o-mini").strip()
        self.llm_timeout: float = float(os.getenv("HAXAGON_LLM_TIMEOUT", "40"))

        # --- behaviour ----------------------------------------------------
        # When false, the request only creates the task and the operator
        # presses "run" in the Control Tower.
        self.auto_run: bool = _env_bool("HAXAGON_AUTO_RUN", True)
        # Number of scenarios the local engine always produces (>= 2 by policy).
        self.min_scenarios: int = 2
        self.max_scenarios: int = 4

        # --- public URL (SEO: robots.txt / sitemap.xml) -------------------
        # Explicit PUBLIC_BASE_URL wins. On Render the platform injects
        # RENDER_EXTERNAL_URL, so a blueprint deploy needs no extra input.
        self.public_base_url: str = (
            os.getenv("PUBLIC_BASE_URL", "").strip()
            or os.getenv("RENDER_EXTERNAL_URL", "").strip()
        ).rstrip("/")

        # --- misc ---------------------------------------------------------
        self.cors_origins: list[str] = [
            origin.strip()
            for origin in os.getenv("HAXAGON_CORS_ORIGINS", "").split(",")
            if origin.strip()
        ]
        self.testing: bool = _env_bool("HAXAGON_TESTING", False)

    # ------------------------------------------------------------------
    @property
    def offline(self) -> bool:
        """True when the app runs entirely from local resources."""
        return not self.llm_enabled

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider not in {"", "none", "off", "disabled"}

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.db_path}"


settings = Settings()
