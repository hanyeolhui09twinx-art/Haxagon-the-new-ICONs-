"""In-memory per-client rate limiting.

A single process can serve the Control Tower on a laptop or a small VM, so a
plain sliding window in memory is enough — and it adds no dependency, no Redis,
and no schema. Each client gets a deque of request timestamps inside the last
window; the window slides on every request.

``HAXAGON_RATE_LIMIT_PER_MIN`` sets the budget (default 120 requests/minute per
client; ``0`` or a negative value disables limiting). The budget is read on
every request, so a test or an operator can change it without restarting.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

WINDOW_SECONDS = 60.0
MAX_TRACKED_CLIENTS = 4096


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of one rate-limit check."""

    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    reset_after: int


class SlidingWindowLimiter:
    """Thread-safe sliding-window limiter keyed by client identity."""

    def __init__(
        self,
        window_seconds: float = WINDOW_SECONDS,
        max_clients: int = MAX_TRACKED_CLIENTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window_seconds = float(window_seconds)
        self.max_clients = int(max_clients)
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    # -- public -------------------------------------------------------
    def check(self, key: str, limit: int) -> RateLimitResult:
        """Record a request and report whether it is within the budget."""
        if limit <= 0:
            return RateLimitResult(True, 0, 0, 0, 0)

        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                hits = deque()
                self._hits[key] = hits
            while hits and hits[0] <= cutoff:
                hits.popleft()

            if len(hits) >= limit:
                retry_after = max(1, math.ceil(self.window_seconds - (now - hits[0])))
                return RateLimitResult(False, limit, 0, retry_after, retry_after)

            hits.append(now)
            remaining = max(0, limit - len(hits))
            reset_after = max(1, math.ceil(self.window_seconds - (now - hits[0])))
            self._prune_if_needed(cutoff)
            return RateLimitResult(True, limit, remaining, reset_after, reset_after)

    def reset(self) -> None:
        """Forget every client (used by tests and by the settings screen)."""
        with self._lock:
            self._hits.clear()

    def tracked_clients(self) -> int:
        with self._lock:
            return len(self._hits)

    # -- internals ----------------------------------------------------
    def _prune_if_needed(self, cutoff: float) -> None:
        """Drop empty/idle buckets so a long-running server cannot grow forever."""
        if len(self._hits) <= self.max_clients:
            return
        for key in [name for name, hits in self._hits.items() if not hits or hits[-1] <= cutoff]:
            self._hits.pop(key, None)
        while len(self._hits) > self.max_clients:
            oldest = min(self._hits, key=lambda name: self._hits[name][-1])
            self._hits.pop(oldest, None)


#: Process-wide limiter used by the security middleware.
rate_limiter = SlidingWindowLimiter()


def reset_rate_limits() -> None:
    rate_limiter.reset()


def client_key(host: str | None) -> str:
    """Bucket key for a client address.

    ``request.client.host`` is the peer address uvicorn sees; with
    ``--proxy-headers`` (the Dockerfile command) it is the real client behind a
    reverse proxy. An unknown peer shares one ``unknown`` bucket rather than
    being exempt.
    """
    return (host or "unknown").strip() or "unknown"
