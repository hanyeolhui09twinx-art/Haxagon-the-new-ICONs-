"""Security layer: API auth, rate limiting, outbound redaction, and the gate.

Each module is independent of the others so it can be reasoned about (and
tested) on its own:

* :mod:`backend.security.auth` — bearer-token verification for the API.
* :mod:`backend.security.rate_limit` — in-memory per-client request budget.
* :mod:`backend.security.redaction` — strip secrets and PII before anything
  leaves the process.
* :mod:`backend.security.custos_gate` — deny-by-default authorization gate
  with a human-approval path and an append-only hash-chained audit log.
* :mod:`backend.security.middleware` — applies auth, rate limiting and
  response headers to every request in one place.
"""

from __future__ import annotations

__all__ = [
    "auth",
    "custos_gate",
    "middleware",
    "rate_limit",
    "redaction",
]
