"""Outbound redaction of secrets and personal data (T-002, Part 2).

The contract: 14 pattern families, labelled placeholders, no value prefixes,
no false positive on ordinary Korean task text — and a hard guarantee that an
outbound LLM prompt never carries a raw secret.
"""

from __future__ import annotations

import io
import logging

import pytest

from backend.config import settings
from backend.security.redaction import (
    PATTERNS,
    PATTERN_NAMES,
    RedactingFilter,
    contains_secret,
    install_log_redaction,
    redact,
    redact_value,
    redact_with_report,
    scan,
)
from backend.services import llm_provider as llm_module
from backend.services.llm_provider import LLMProvider

def _fixture(*parts: str) -> str:
    """Assemble a fake credential from parts at runtime.

    Written this way on purpose: GitHub push protection reads committed text and
    blocks any token-shaped literal, even an invented one. The value the regex
    under test sees is exactly the joined string; the repository never contains
    a literal that looks like a live credential.
    """
    return "".join(parts)


SAMPLES = {
    "PRIVATE_KEY": _fixture(
        "-----BEGIN RSA", " PRIVATE KEY-----\nMIIEowIBAAKCAQEA1234abcd\n-----END RSA", " PRIVATE KEY-----"
    ),
    "DATABASE_URL": _fixture("postgresql://admin:", "s3cr3tPassw0rd", "@db.internal:5432/app"),
    "BEARER_TOKEN": _fixture("Authorization: Bearer ", "abcdefghijklmnop1234"),
    "JWT": _fixture(
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.",
        "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ),
    "ASSIGNED_SECRET": 'password="' + "hunter2hunter2" + '"',
    "AWS_KEY": "AKIAIOSFODNN7EXAMPLE",
    "GITHUB_TOKEN": _fixture("ghp_", "1234567890abcdefghijklmnopqrstuvwxyz"),
    "GOOGLE_API_KEY": _fixture("AIza", "SyD-1234567890abcdefghijklmnopqrstu"),
    "SLACK_TOKEN": _fixture("xoxb-", "123456789012-123456789012-abcdefghijklmnopqrstuvwx"),
    "STRIPE_KEY": _fixture("sk_live_", "1234567890abcdefghijklmn"),
    "OPENAI_KEY": _fixture("sk-proj-", "abcdefghijklmnopqrstuvwxyz123456"),
    "KOREAN_RRN": "900101-1234567",
    "KOREAN_PHONE": "010-1234-5678",
    "EMAIL": "someone@example.com",
}

#: The part that must never survive. For families that keep a parameter name or
#: the word "Bearer" for context, the secret is only the value.
SECRET_PARTS = {
    "PRIVATE_KEY": "MIIEowIBAAKCAQEA1234abcd",
    "DATABASE_URL": "s3cr3tPassw0rd",
    "BEARER_TOKEN": "abcdefghijklmnop1234",
    "JWT": "dozjgNryP4J3jVmNHl0w5N",
    "ASSIGNED_SECRET": "hunter2hunter2",
}
SECRET_PARTS.update({name: raw for name, raw in SAMPLES.items() if name not in SECRET_PARTS})

LABELS = {
    "PRIVATE_KEY": "PRIVATE_KEY",
    "DATABASE_URL": "DB_URL",
    "BEARER_TOKEN": "BEARER_TOKEN",
    "JWT": "JWT",
    "ASSIGNED_SECRET": "ASSIGNED_SECRET",
    "AWS_KEY": "AWS_KEY",
    "GITHUB_TOKEN": "GITHUB_TOKEN",
    "GOOGLE_API_KEY": "GOOGLE_API_KEY",
    "SLACK_TOKEN": "SLACK_TOKEN",
    "STRIPE_KEY": "STRIPE_KEY",
    "OPENAI_KEY": "OPENAI_KEY",
    "KOREAN_RRN": "KR_RRN",
    "KOREAN_PHONE": "KR_PHONE",
    "EMAIL": "EMAIL",
}


def test_exactly_fourteen_pattern_families():
    assert len(PATTERNS) == 14
    assert len(PATTERN_NAMES) == len(set(PATTERN_NAMES)) == 14
    assert set(PATTERN_NAMES) == set(SAMPLES)


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_each_family_redacts_its_own_sample(name):
    raw = SAMPLES[name]
    cleaned = redact(raw)
    assert f"[REDACTED:{LABELS[name]}]" in cleaned, cleaned
    # No part of the secret survives, and the placeholder carries no prefix of
    # it (a prefix is a confirmation oracle for a guess).
    assert SECRET_PARTS[name] not in cleaned
    for length in (4, 6, 8):
        assert SECRET_PARTS[name][:length] not in cleaned


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_report_counts_the_family(name):
    _cleaned, counts = redact_with_report(f"x {SAMPLES[name]} y")
    assert counts.get(name, 0) >= 1


def test_ordinary_task_text_is_untouched():
    texts = [
        "JWT 로그인 기능 추가: 이메일/비밀번호 로그인과 JWT 발급을 추가한다.",
        "2026-12-08 04:47:25 Tuesday (Asia/Seoul)",
        "Use HAXAGON_AUTH_TOKEN and HAXAGON_LLM_API_KEY on the server.",
        "Bearer 인증 · hmac.compare_digest 검증",
        "모델 gpt-4o-mini, 한도 haxagon-rate-limit-per-min 120",
        "근거 → 시나리오 → 검증 → 사람의 승인",
    ]
    for text in texts:
        assert redact(text) == text, text
        assert contains_secret(text) is False


def test_scan_reports_without_changing_text():
    text = "a@b.co 010-1234-5678"
    assert scan(text) == {"KOREAN_PHONE": 1, "EMAIL": 1}
    assert text == "a@b.co 010-1234-5678"


def test_redact_value_walks_nested_structures():
    payload = {
        "title": "로그인 추가",
        "contact": {"email": "dev@example.com", "phone": "010-9876-5432"},
        "tokens": [_fixture("ghp_", "1234567890abcdefghijklmnopqrstuvwxyz"), 7, None, True],
    }
    cleaned = redact_value(payload)
    assert cleaned["title"] == "로그인 추가"
    assert cleaned["contact"]["email"] == "[REDACTED:EMAIL]"
    assert cleaned["contact"]["phone"] == "[REDACTED:KR_PHONE]"
    assert cleaned["tokens"][0] == "[REDACTED:GITHUB_TOKEN]"
    assert cleaned["tokens"][1:] == [7, None, True]


def test_assigned_secret_keeps_the_parameter_name():
    cleaned = redact('client_secret: "abcdef123456"')
    assert cleaned.startswith("client_secret")
    assert "[REDACTED:ASSIGNED_SECRET]" in cleaned


def test_multiple_secrets_in_one_string_are_all_removed():
    text = (
        "key " + _fixture("ghp_", "1234567890abcdefghijklmnopqrstuvwxyz")
        + " for dev@example.com via 010-1234-5678"
    )
    cleaned = redact(text)
    assert "ghp_" not in cleaned
    assert "dev@example.com" not in cleaned
    assert "010-1234-5678" not in cleaned


# --------------------------------------------------------------------------
# Outbound LLM prompts
# --------------------------------------------------------------------------
def test_llm_prompt_is_redacted_before_the_request(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "openai-compatible")
    monkeypatch.setattr(settings, "llm_api_key", _fixture("sk-test-", "abcdefghijklmnopqrstuvwxyz"))
    monkeypatch.setattr(settings, "llm_model", "gpt-4o-mini")

    captured: dict = {}

    def fake_post(self, payload):
        captured["payload"] = payload
        return {"choices": [{"message": {"content": "짧은 요약"}}]}

    monkeypatch.setattr(LLMProvider, "_post", fake_post)
    provider = LLMProvider()
    result = provider.complete(
        system="You help with security reviews.",
        user=(
            "고객 이메일 someone@example.com, 전화 010-1234-5678, "
            "토큰 " + _fixture("ghp_", "1234567890abcdefghijklmnopqrstuvwxyz") + ", "
            "비밀번호 password=hunter2hunter2"
        ),
    )

    assert result == "짧은 요약"
    payload = captured["payload"]
    serialized = str(payload)
    for secret in ("someone@example.com", "010-1234-5678", "ghp_1234567", "hunter2hunter2"):
        assert secret not in serialized
    assert "[REDACTED:EMAIL]" in serialized
    assert "[REDACTED:KR_PHONE]" in serialized
    assert "[REDACTED:GITHUB_TOKEN]" in serialized


def test_llm_prompt_redaction_is_logged_by_label_only(monkeypatch, caplog):
    monkeypatch.setattr(settings, "llm_provider", "openai-compatible")
    monkeypatch.setattr(settings, "llm_api_key", _fixture("sk-test-", "abcdefghijklmnopqrstuvwxyz"))
    monkeypatch.setattr(LLMProvider, "_post", lambda self, payload: None)

    provider = LLMProvider()
    with caplog.at_level(logging.INFO, logger="haxagon.llm"):
        provider.complete("system", "dev@example.com")
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "EMAIL" in messages
    assert "dev@example.com" not in messages


def test_llm_module_exposes_no_raw_secret_on_the_wire(monkeypatch):
    """The redaction step runs before ``_post`` is called, by construction."""
    monkeypatch.setattr(settings, "llm_provider", "openai-compatible")
    monkeypatch.setattr(settings, "llm_api_key", _fixture("sk-test-", "abcdefghijklmnopqrstuvwxyz"))
    calls = []
    monkeypatch.setattr(
        LLMProvider, "_post", lambda self, payload: calls.append(payload) or None
    )
    LLMProvider().complete("system", _fixture("AIza", "SyD-1234567890abcdefghijklmnopqrstu"))
    assert calls, "the provider must attempt the call"
    assert "AIzaSyD" not in str(calls[0])
    assert "[REDACTED:GOOGLE_API_KEY]" in str(calls[0])


def test_disabled_provider_never_calls_out(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "none")
    calls = []
    monkeypatch.setattr(LLMProvider, "_post", lambda self, payload: calls.append(payload))
    assert LLMProvider().complete("s", "u") is None
    assert calls == []


# --------------------------------------------------------------------------
# Logs
# --------------------------------------------------------------------------
def test_logging_filter_redacts_the_formatted_message():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logger = logging.getLogger("haxagon-test-redaction")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.addFilter(RedactingFilter())

    logger.info("call failed with key %s", _fixture("ghp_", "1234567890abcdefghijklmnopqrstuvwxyz"))
    output = stream.getvalue()
    assert "ghp_" not in output
    assert "[REDACTED:GITHUB_TOKEN]" in output


def test_install_log_redaction_is_idempotent():
    install_log_redaction("haxagon-test-install")
    install_log_redaction("haxagon-test-install")
    filters = logging.getLogger("haxagon-test-install").filters
    assert sum(isinstance(item, RedactingFilter) for item in filters) == 1


def test_app_installs_log_redaction_on_startup(client):
    client.get("/api/health")  # lifespan has run
    assert any(isinstance(item, RedactingFilter) for item in logging.getLogger("haxagon").filters)
