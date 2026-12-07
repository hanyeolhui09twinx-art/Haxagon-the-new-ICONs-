"""Optional LLM hook — GitHub Models, OpenAI-compatible endpoints, or nothing.

The offline engine is complete on its own. When an operator points HAXAGON at a
chat-completions endpoint, this provider is allowed to *enrich* narrative text
(a proposal summary, an analysis summary). It never invents evidence ids and
never bypasses the Evidence → Scenario → Recommendation validator: its output is
plain text attached to already-validated records.

Three rules hold on every call:

1. **Redaction first.** The system and user text pass through
   :mod:`backend.security.redaction` before a payload exists, so a credential in
   a task description cannot be serialised into a request body.
2. **Scheme allowlist.** Only ``http``/``https`` with a host is ever called; the
   base URL is re-validated here even though the settings layer already does.
3. **Deterministic fallback.** No provider, no token, a timeout, an HTTP error,
   a non-JSON body, or a missing ``choices`` key all return ``None`` and the
   deterministic local text stays. Nothing in the pipeline depends on this
   module succeeding.

GitHub Models: ``HAXAGON_LLM_PROVIDER=github_models`` with a token in
``GITHUB_MODELS_TOKEN`` (or ``GITHUB_TOKEN``). Requests go to
``https://models.github.ai/inference/chat/completions``.
"""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

import httpx

from ..config import settings
from ..security.redaction import redact_with_report

logger = logging.getLogger("haxagon.llm")

#: Headers every request carries. GitHub Models serves JSON to this Accept.
BASE_HEADERS = {"Accept": "application/json", "Content-Type": "application/json"}


def post_json(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    """POST JSON and return the decoded body.

    Kept as a module function so a test (or a future transport swap) can capture
    exactly what would go on the wire without patching httpx internals.
    Redirects are not followed: a 3xx from an inference endpoint is a
    configuration error, not something to chase.
    """
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        body = response.json()
    if not isinstance(body, dict):
        raise ValueError("LLM endpoint returned a non-object JSON body.")
    return body


class LLMProvider:
    """Chat-completions client with a hard fallback to the local engine."""

    @property
    def enabled(self) -> bool:
        return settings.llm_enabled

    @property
    def model(self) -> str:
        return settings.llm_model

    @property
    def endpoint(self) -> str:
        return f"{settings.llm_base_url}/chat/completions"

    def _headers(self) -> dict:
        headers = dict(BASE_HEADERS)
        if settings.llm_api_key:
            headers["Authorization"] = f"Bearer {settings.llm_api_key}"
        return headers

    @staticmethod
    def _base_url_allowed(url: str) -> bool:
        try:
            parsed = urlsplit(url)
        except ValueError:
            return False
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    def _post(self, payload: dict) -> dict | None:
        if not self._base_url_allowed(settings.llm_base_url):
            logger.warning(
                "LLM base URL rejected (scheme must be http or https): %s", settings.llm_base_url
            )
            return None
        try:
            return post_json(
                self.endpoint, payload, self._headers(), timeout=settings.llm_timeout
            )
        except (httpx.HTTPError, TimeoutError, ValueError, OSError) as exc:
            logger.warning("LLM call failed, falling back to the local engine: %s", exc)
            return None

    def complete(self, system: str, user: str) -> str | None:
        if not self.enabled:
            return None

        # Outbound redaction runs before the payload exists, so no secret can be
        # serialised into a request body even if a caller forgets to clean its
        # own input. Only labels and counts are logged, never values.
        safe_system, system_hits = redact_with_report(system)
        safe_user, user_hits = redact_with_report(user)
        hits = dict(system_hits)
        for label, count in user_hits.items():
            hits[label] = hits.get(label, 0) + count
        if hits:
            logger.info("Redacted outbound LLM prompt: %s", ", ".join(sorted(hits)))

        payload = {
            "model": self.model,
            "temperature": 0.2,
            "max_tokens": settings.llm_max_tokens,
            "messages": [
                {"role": "system", "content": safe_system},
                {"role": "user", "content": safe_user},
            ],
        }
        data = self._post(payload)
        if not data:
            return None
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            logger.warning("LLM response had no usable choices/message/content.")
            return None
        if not isinstance(content, str):
            return None
        text = content.strip()
        return text or None

    def enrich_summary(self, kind: str, context: str) -> str | None:
        system = (
            "You write short decision-support notes for an engineering control tower. "
            "Be concrete, avoid marketing language, never invent statistics or citations."
        )
        user = f"Kind: {kind}\n\nContext:\n{context}\n\nWrite 2-3 sentences in Korean."
        return self.complete(system, user)


llm_provider = LLMProvider()
