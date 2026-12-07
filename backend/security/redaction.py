"""Outbound redaction: secrets and personal data leave nothing behind.

Everything this process sends outward — an LLM prompt, a warning log line, an
exported audit preview — passes through here first. Detection is deliberately
conservative in one direction: a false positive costs a placeholder, a false
negative leaks a credential. So the patterns are specific (a real provider's
key format, a PEM block, a Korean resident number) rather than "any long
string".

Redaction is label-only: the placeholder says *what* was removed
(``[REDACTED:GITHUB_TOKEN]``) and never a prefix of the value, because a prefix
is enough to confirm a guess.

14 pattern families are covered:

1. PEM private keys          8. JWT
2. AWS keys                  9. Bearer tokens
3. GitHub tokens            10. Assigned secrets (`password=…`, `"api_key": "…"`)
4. Google API keys          11. Database URLs with credentials
5. Slack tokens             12. Korean resident registration numbers
6. Stripe keys              13. Korean phone numbers
7. `sk-` model keys         14. Email addresses
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Callable

REDACTED = "[REDACTED:{label}]"

#: MongoDB/Redis/Postgres style URLs are matched before the assigned-secret
#: pattern, because `password=` inside a URL must lose the whole credential
#: pair rather than only the value.
_SCHEME_URL = (
    r"(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|amqps|mssql|oracle)"
    r"://[^\s:@/]+:[^\s@/]+@[A-Za-z0-9._\-]+(?::\d+)?"
)


@dataclass(frozen=True)
class RedactionPattern:
    """One detection family."""

    name: str
    regex: re.Pattern[str]
    replacement: str
    description: str


def _compile(pattern: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(pattern, flags)


# Ordered: broad/structural patterns first, so a later simple pattern cannot
# eat part of a larger secret and leave the rest in place.
PATTERNS: tuple[RedactionPattern, ...] = (
    RedactionPattern(
        name="PRIVATE_KEY",
        regex=_compile(
            r"-----BEGIN(?: [A-Z0-9]+)? PRIVATE KEY-----.*?-----END(?: [A-Z0-9]+)? PRIVATE KEY-----",
            re.DOTALL,
        ),
        replacement=REDACTED.format(label="PRIVATE_KEY"),
        description="PEM-encoded private key blocks (RSA, EC, OPENSSH, PGP, PKCS8).",
    ),
    RedactionPattern(
        name="DATABASE_URL",
        regex=_compile(_SCHEME_URL, re.IGNORECASE),
        replacement=REDACTED.format(label="DB_URL"),
        description="Database URLs that embed a user name and password.",
    ),
    RedactionPattern(
        name="BEARER_TOKEN",
        regex=_compile(
            r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]{8,}={0,2}",
        ),
        replacement="Bearer " + REDACTED.format(label="BEARER_TOKEN"),
        description="Authorization: Bearer <token> header values.",
    ),
    RedactionPattern(
        name="JWT",
        regex=_compile(r"\beyJ[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\b"),
        replacement=REDACTED.format(label="JWT"),
        description="Three-part base64url JSON Web Tokens.",
    ),
    RedactionPattern(
        name="ASSIGNED_SECRET",
        regex=_compile(
            r"(?i)(?P<key>\b(?:api[_-]?key|apikey|secret[_-]?key|secret|token|password|passwd|pwd"
            r"|client[_-]?secret|access[_-]?key|private[_-]?key|auth[_-]?key)\b)"
            r"(?P<sep>[\"']?\s*[:=]\s*[\"']?)(?P<value>[^\s\"',;<>]{6,})"
        ),
        replacement=None,  # set below: keeps the key name, drops the value
        description="Assignments such as password=…, \"api_key\": \"…\", client_secret: …",
    ),
    RedactionPattern(
        name="AWS_KEY",
        regex=_compile(
            r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA|ANVA|A3T[A-Z0-9])[A-Z0-9]{16}\b"
            r"|(?i:aws_secret_access_key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+=]{40}"
        ),
        replacement=REDACTED.format(label="AWS_KEY"),
        description="AWS access key ids and secret access key assignments.",
    ),
    RedactionPattern(
        name="GITHUB_TOKEN",
        regex=_compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        replacement=REDACTED.format(label="GITHUB_TOKEN"),
        description="GitHub personal access, OAuth, app, and fine-grained tokens.",
    ),
    RedactionPattern(
        name="GOOGLE_API_KEY",
        regex=_compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
        replacement=REDACTED.format(label="GOOGLE_API_KEY"),
        description="Google API keys.",
    ),
    RedactionPattern(
        name="SLACK_TOKEN",
        regex=_compile(r"\bxox[abposre]-[A-Za-z0-9\-]{10,}\b"),
        replacement=REDACTED.format(label="SLACK_TOKEN"),
        description="Slack bot, user, app, and refresh tokens.",
    ),
    RedactionPattern(
        name="STRIPE_KEY",
        regex=_compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b|\bwhsec_[A-Za-z0-9]{16,}\b"),
        replacement=REDACTED.format(label="STRIPE_KEY"),
        description="Stripe secret, restricted, and webhook signing keys.",
    ),
    RedactionPattern(
        name="OPENAI_KEY",
        regex=_compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}\b"),
        replacement=REDACTED.format(label="OPENAI_KEY"),
        description="`sk-` model provider keys (OpenAI and compatible providers).",
    ),
    RedactionPattern(
        name="KOREAN_RRN",
        regex=_compile(
            r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])-?[1-8]\d{6}(?!\d)"
        ),
        replacement=REDACTED.format(label="KR_RRN"),
        description="Korean resident registration numbers (주민등록번호).",
    ),
    RedactionPattern(
        name="KOREAN_PHONE",
        regex=_compile(r"(?<!\d)(?:01[016789]|02|0[3-6][1-5])[-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
        replacement=REDACTED.format(label="KR_PHONE"),
        description="Korean mobile and landline numbers, with or without separators.",
    ),
    RedactionPattern(
        name="EMAIL",
        regex=_compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b"),
        replacement=REDACTED.format(label="EMAIL"),
        description="Email addresses.",
    ),
)

# The assigned-secret family keeps the parameter name (useful context) and
# replaces only the value.
_ASSIGNED_SECRET_REPLACEMENT: Callable[[re.Match[str]], str] = lambda match: (
    f"{match.group('key')}{match.group('sep')}{REDACTED.format(label='ASSIGNED_SECRET')}"
)

#: Ordered names, for tests and for the settings screen's description.
PATTERN_NAMES: tuple[str, ...] = tuple(pattern.name for pattern in PATTERNS)

_COMPILED: tuple[tuple[RedactionPattern, Callable[[re.Match[str]], str] | str], ...] = tuple(
    (
        pattern,
        _ASSIGNED_SECRET_REPLACEMENT if pattern.replacement is None else pattern.replacement,
    )
    for pattern in PATTERNS
)


def redact_with_report(text: str) -> tuple[str, dict[str, int]]:
    """Redact ``text`` and report how many hits each family had."""
    if not text:
        return text, {}
    counts: dict[str, int] = {}
    result = text
    for pattern, replacement in _COMPILED:
        result, hits = pattern.regex.subn(replacement, result)
        if hits:
            counts[pattern.name] = counts.get(pattern.name, 0) + hits
    return result, counts


def redact(text: str) -> str:
    """Return ``text`` with every recognised secret and PII value replaced."""
    return redact_with_report(text)[0]


def scan(text: str) -> dict[str, int]:
    """Count recognised secrets/PII in ``text`` without changing it."""
    if not text:
        return {}
    counts: dict[str, int] = {}
    for pattern, _replacement in _COMPILED:
        hits = len(pattern.regex.findall(text))
        if hits:
            counts[pattern.name] = hits
    return counts


def contains_secret(text: str) -> bool:
    return bool(scan(text))


def redact_value(value: Any) -> Any:
    """Redact strings inside a nested dict/list structure, preserving shape."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {redact(str(key)): redact_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


class RedactingFilter(logging.Filter):
    """A logging filter that redacts the formatted message of every record.

    Installed on the ``haxagon`` logger tree, so a warning that quotes a failing
    URL, an API response body, or an exception message cannot write a token
    into a log file that later gets attached to a bug report.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - a broken format string is not ours
            return True
        cleaned = redact(message)
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


def install_log_redaction(logger_name: str = "haxagon") -> None:
    """Attach the redacting filter once to ``logger_name``."""
    logger = logging.getLogger(logger_name)
    if not any(isinstance(item, RedactingFilter) for item in logger.filters):
        logger.addFilter(RedactingFilter())
