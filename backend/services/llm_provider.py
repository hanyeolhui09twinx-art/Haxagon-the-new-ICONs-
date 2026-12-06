"""Optional LLM hook.

The offline engine is complete on its own. When an operator explicitly points
HAXAGON at an OpenAI-compatible endpoint, this provider is allowed to *enrich*
narrative text (a proposal summary, an analysis summary). It never invents
evidence ids and never bypasses the Evidence -> Scenario -> Recommendation
validator: its output is plain text that is attached to already-validated
records.

Any failure (no network, timeout, bad JSON, HTTP error) returns ``None`` and the
deterministic text stays. Nothing in the pipeline depends on it.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from ..config import settings

logger = logging.getLogger("haxagon.llm")


class LLMProvider:
    def __init__(self) -> None:
        self.enabled = settings.llm_enabled
        self.model = settings.llm_model

    def _post(self, payload: dict) -> dict | None:
        url = f"{settings.llm_base_url}/chat/completions"
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {settings.llm_api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=settings.llm_timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            logger.warning("LLM call failed, falling back to local engine: %s", exc)
            return None

    def complete(self, system: str, user: str) -> str | None:
        if not self.enabled:
            return None
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        data = self._post(payload)
        if not data:
            return None
        try:
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError):
            return None

    def enrich_summary(self, kind: str, context: str) -> str | None:
        system = (
            "You write short decision-support notes for an engineering control tower. "
            "Be concrete, avoid marketing language, never invent statistics or citations."
        )
        user = f"Kind: {kind}\n\nContext:\n{context}\n\nWrite 2-3 sentences in Korean."
        return self.complete(system, user)


llm_provider = LLMProvider()
