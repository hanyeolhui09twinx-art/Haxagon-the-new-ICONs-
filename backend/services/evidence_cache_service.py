"""Get-or-store for evidence drafts.

The cache key is content-based (title + verifiable reference), so a task-spec
reference such as ``task:tsk_x#description`` never collides with another task,
while a curated knowledge item (``repo:...#PACKS[auth][0]``) is shared.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models.cache import EvidenceCache


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def cache_key(draft: dict) -> str:
    raw = f"{draft['title']}|{draft.get('source_reference') or draft.get('source', '')}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def get_or_store(db: Session, draft: dict) -> tuple[dict, bool]:
    """Return ``(payload, hit)``.

    On a hit the caller uses the cached content (cheaper, stable) and the cache
    row records the reuse. On a miss the draft is written to the cache.
    """
    key = cache_key(draft)
    row = db.get(EvidenceCache, key)
    if row is not None:
        row.hit_count = int(row.hit_count or 0) + 1
        row.last_used_at = _now()
        db.flush()
        payload = {
            "title": row.title,
            "source": row.source,
            "source_type": row.source_type,
            "source_reference": row.source_reference,
            "confidence": row.confidence,
            "excerpt": row.excerpt,
            "content": row.content,
            "uri": None,
            "tags": list(row.tags or []),
            "is_simulated": row.is_simulated,
        }
        return payload, True

    db.add(
        EvidenceCache(
            key=key,
            title=draft["title"],
            source=draft["source"],
            source_type=draft["source_type"],
            source_reference=draft.get("source_reference"),
            excerpt=draft.get("excerpt", ""),
            content=draft.get("content", ""),
            confidence=float(draft.get("confidence", 0.5)),
            tags=list(draft.get("tags", [])),
            is_simulated=bool(draft.get("is_simulated", True)),
        )
    )
    db.flush()
    return dict(draft), False


def total_hits(db: Session) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(EvidenceCache.hit_count), 0))) or 0)


def cache_size(db: Session) -> int:
    return int(db.scalar(select(func.count(EvidenceCache.key))) or 0)
