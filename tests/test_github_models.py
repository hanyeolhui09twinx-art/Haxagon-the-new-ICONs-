"""GitHub Models adapter and the deterministic local fallback (T-002, Part 4).

Every test here runs with no network: the module-level `post_json` seam is
patched, so what is asserted is exactly what *would* leave the process.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
import pytest

from backend.config import Settings, settings
from backend.services import llm_provider as llm_module
from backend.services.llm_provider import BASE_HEADERS, LLMProvider

ROOT = Path(__file__).resolve().parent.parent

ENV_KEYS = (
    "HAXAGON_LLM_PROVIDER",
    "HAXAGON_LLM_BASE_URL",
    "HAXAGON_LLM_API_KEY",
    "HAXAGON_LLM_MODEL",
    "HAXAGON_LLM_MAX_TOKENS",
    "HAXAGON_LLM_TIMEOUT",
    "GITHUB_MODELS_TOKEN",
    "GITHUB_TOKEN",
    "OPENAI_API_KEY",
)


@pytest.fixture
def clean_llm_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


def ready_github_settings(monkeypatch) -> None:
    """Point the live settings singleton at a usable GitHub Models setup."""
    monkeypatch.setattr(settings, "llm_provider", "github_models")
    monkeypatch.setattr(settings, "llm_preset", "github_models")
    monkeypatch.setattr(settings, "llm_base_url", "https://models.github.ai/inference")
    monkeypatch.setattr(settings, "llm_model", "openai/gpt-4o-mini")
    monkeypatch.setattr(settings, "llm_api_key", "gh-token-value")
    monkeypatch.setattr(settings, "llm_max_tokens", 256)


# --------------------------------------------------------------------------
# Configuration presets
# --------------------------------------------------------------------------
def test_github_models_preset_is_selected(clean_llm_env):
    clean_llm_env.setenv("HAXAGON_LLM_PROVIDER", "github-models")
    clean_llm_env.setenv("GITHUB_MODELS_TOKEN", "gh-token-value")
    configured = Settings()
    assert configured.llm_provider == "github_models"
    assert configured.llm_preset == "github_models"
    assert configured.llm_base_url == "https://models.github.ai/inference"
    assert configured.llm_model == "openai/gpt-4o-mini"
    assert configured.llm_max_tokens == 512
    assert configured.llm_api_key == "gh-token-value"
    assert configured.is_github_models is True
    assert configured.llm_enabled is True


def test_token_falls_back_through_the_alias_chain(clean_llm_env):
    clean_llm_env.setenv("HAXAGON_LLM_PROVIDER", "github_models")
    clean_llm_env.setenv("GITHUB_TOKEN", "from-github-token")
    assert Settings().llm_api_key == "from-github-token"

    clean_llm_env.setenv("GITHUB_MODELS_TOKEN", "from-models-token")
    assert Settings().llm_api_key == "from-models-token"

    clean_llm_env.setenv("HAXAGON_LLM_API_KEY", "from-haxagon")
    assert Settings().llm_api_key == "from-haxagon"


def test_missing_token_keeps_the_local_engine(clean_llm_env):
    clean_llm_env.setenv("HAXAGON_LLM_PROVIDER", "github_models")
    configured = Settings()
    assert configured.llm_configured is True
    assert configured.llm_enabled is False
    assert configured.offline is True
    assert "token" in configured.llm_ready_reason


def test_explicit_base_url_and_model_win_over_the_preset(clean_llm_env):
    clean_llm_env.setenv("HAXAGON_LLM_PROVIDER", "github_models")
    clean_llm_env.setenv("GITHUB_MODELS_TOKEN", "gh-token-value")
    clean_llm_env.setenv("HAXAGON_LLM_BASE_URL", "https://models.github.ai/inference/v2/")
    clean_llm_env.setenv("HAXAGON_LLM_MODEL", "openai/gpt-4.1-mini")
    configured = Settings()
    assert configured.llm_base_url == "https://models.github.ai/inference/v2"
    assert configured.llm_model == "openai/gpt-4.1-mini"


def test_invalid_base_url_scheme_disables_the_provider(clean_llm_env):
    clean_llm_env.setenv("HAXAGON_LLM_PROVIDER", "github_models")
    clean_llm_env.setenv("GITHUB_MODELS_TOKEN", "gh-token-value")
    clean_llm_env.setenv("HAXAGON_LLM_BASE_URL", "file:///etc/passwd")
    configured = Settings()
    assert configured.llm_base_url_valid is False
    assert configured.llm_enabled is False
    assert "http(s)" in configured.llm_ready_reason


def test_unknown_provider_stays_openai_compatible(clean_llm_env):
    clean_llm_env.setenv("HAXAGON_LLM_PROVIDER", "ollama")
    clean_llm_env.setenv("HAXAGON_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    configured = Settings()
    assert configured.llm_preset == "openai_compatible"
    assert configured.llm_enabled is True  # local endpoints need no key
    assert configured.llm_model == "gpt-4o-mini"


def test_max_tokens_is_configurable(clean_llm_env):
    clean_llm_env.setenv("HAXAGON_LLM_PROVIDER", "github_models")
    clean_llm_env.setenv("GITHUB_MODELS_TOKEN", "gh-token-value")
    clean_llm_env.setenv("HAXAGON_LLM_MAX_TOKENS", "1024")
    assert Settings().llm_max_tokens == 1024


# --------------------------------------------------------------------------
# Request shape
# --------------------------------------------------------------------------
def test_github_models_request_shape(monkeypatch):
    ready_github_settings(monkeypatch)
    captured: dict = {}

    def fake_post(url, payload, headers, timeout):
        captured.update(url=url, payload=payload, headers=headers, timeout=timeout)
        return {"choices": [{"message": {"content": "  요약 문장입니다.  "}}]}

    monkeypatch.setattr(llm_module, "post_json", fake_post)
    provider = LLMProvider()
    assert provider.enabled is True
    assert provider.endpoint == "https://models.github.ai/inference/chat/completions"

    result = provider.complete("시스템 지시", "사용자 내용")

    assert result == "요약 문장입니다."
    assert captured["url"] == "https://models.github.ai/inference/chat/completions"
    payload = captured["payload"]
    assert payload["model"] == "openai/gpt-4o-mini"
    assert payload["max_tokens"] == 256
    assert payload["temperature"] == 0.2
    assert payload["messages"][0] == {"role": "system", "content": "시스템 지시"}
    assert payload["messages"][1] == {"role": "user", "content": "사용자 내용"}
    assert captured["headers"]["Authorization"] == "Bearer gh-token-value"
    assert captured["headers"]["Accept"] == BASE_HEADERS["Accept"]


def test_redaction_happens_before_the_network_call(monkeypatch):
    ready_github_settings(monkeypatch)
    captured: dict = {}
    monkeypatch.setattr(
        llm_module,
        "post_json",
        lambda url, payload, headers, timeout: captured.update(payload=payload)
        or {"choices": [{"message": {"content": "ok"}}]},
    )
    fake_key = "sk-proj-" + "abcdefghijklmnopqrstuvwxyz1234"
    LLMProvider().complete("system", f"연락처 dev@example.com, 키 {fake_key}")
    sent = str(captured["payload"])
    assert "dev@example.com" not in sent
    assert "sk-proj-" not in sent
    assert "[REDACTED:EMAIL]" in sent
    assert "[REDACTED:OPENAI_KEY]" in sent


# --------------------------------------------------------------------------
# Deterministic fallback
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "failure"),
    [
        ("connect", httpx.ConnectError("no route to host")),
        ("timeout", httpx.ReadTimeout("timed out")),
        ("http-status", httpx.HTTPStatusError("401", request=httpx.Request("POST", "https://x"), response=httpx.Response(401))),
        ("bad-json", ValueError("Expecting value: line 1 column 1")),
    ],
)
def test_network_failures_fall_back_to_the_local_engine(monkeypatch, caplog, name, failure):
    ready_github_settings(monkeypatch)

    def boom(url, payload, headers, timeout):
        raise failure

    monkeypatch.setattr(llm_module, "post_json", boom)
    with caplog.at_level(logging.WARNING, logger="haxagon.llm"):
        assert LLMProvider().complete("s", "u") is None
    assert any("falling back" in record.getMessage() for record in caplog.records), name


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {"choices": [{}]},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": 42}}]},
        {"choices": [{"message": {"content": "   "}}]},
        "not-a-dict",
    ],
)
def test_unusable_responses_fall_back(monkeypatch, body):
    ready_github_settings(monkeypatch)
    monkeypatch.setattr(llm_module, "post_json", lambda url, payload, headers, timeout: body)
    assert LLMProvider().complete("s", "u") is None


def test_no_request_when_the_provider_is_off(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "none")
    calls = []
    monkeypatch.setattr(
        llm_module, "post_json", lambda *args, **kwargs: calls.append(args) or {}
    )
    provider = LLMProvider()
    assert provider.enabled is False
    assert provider.complete("s", "u") is None
    assert calls == []


def test_dangerous_base_url_is_never_called(monkeypatch):
    ready_github_settings(monkeypatch)
    monkeypatch.setattr(settings, "llm_base_url", "gopher://models.github.ai")
    calls = []
    monkeypatch.setattr(llm_module, "post_json", lambda *a, **k: calls.append(a) or {})
    assert LLMProvider()._post({"model": "x"}) is None
    assert calls == []


def test_enrich_summary_returns_none_without_a_provider(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "none")
    assert LLMProvider().enrich_summary("proposal", "context") is None


def test_enrich_summary_passes_redacted_context(monkeypatch):
    ready_github_settings(monkeypatch)
    captured: dict = {}
    monkeypatch.setattr(
        llm_module,
        "post_json",
        lambda url, payload, headers, timeout: captured.update(payload=payload)
        or {"choices": [{"message": {"content": "요약"}}]},
    )
    assert LLMProvider().enrich_summary("proposal", "담당자 메일 a@b.co") == "요약"
    user_message = captured["payload"]["messages"][1]["content"]
    assert "a@b.co" not in user_message
    assert "[REDACTED:EMAIL]" in user_message


# --------------------------------------------------------------------------
# The B310 fix stays fixed
# --------------------------------------------------------------------------
def test_llm_provider_no_longer_uses_urllib_urlopen():
    source = (ROOT / "backend" / "services" / "llm_provider.py").read_text(encoding="utf-8")
    assert "urlopen" not in source
    assert "import httpx" in source


def test_meta_reports_llm_readiness_without_the_token(client):
    body = client.get("/api/meta").json()["llm"]
    assert body["provider"] == "none"
    assert body["ready"] is False
    assert body["status"] == "provider is none"
    assert "api_key" not in str(body).lower()
    assert "authorization" not in str(body).lower()
    assert set(body) == {"provider", "preset", "model", "base_url", "ready", "status", "max_tokens"}
