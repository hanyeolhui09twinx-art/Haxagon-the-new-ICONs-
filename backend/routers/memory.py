"""Task memory endpoints: search the raw log, read it, aggregate it.

The point of these routes is that the summary is not the record. A user can ask
"where did we already hit this and why did it fail" and get the original event
text, not a one-line stage detail. Search reports which backend answered, so a
Korean partial-word hit never pretends to be something it is not.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas.memory import (
    MemoryAggregateResponse,
    MemoryAggregateRow,
    MemoryEventOut,
    MemorySearchResponse,
    MemoryStatsResponse,
)
from ..security.auth import require_api_auth
from ..services import memory_index

router = APIRouter(prefix="/api/memory", tags=["memory"])

GROUP_BY = (*sorted(memory_index.GROUPABLE), "day")


def _since(days: int | None) -> datetime | None:
    if days is None:
        return None
    return datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)


@router.get("/search", response_model=MemorySearchResponse)
def search(
    q: str = Query(min_length=1, max_length=200),
    domain: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=3650),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> MemorySearchResponse:
    try:
        results, backend, total = memory_index.search(
            db,
            q,
            domain=domain,
            event_type=event_type,
            task_id=task_id,
            since=_since(days),
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return MemorySearchResponse(
        query=q,
        backend=backend,
        fts_enabled=memory_index.fts_enabled(),
        count=len(results),
        total=total,
        results=results,
    )


@router.get(
    "/events",
    response_model=list[MemoryEventOut],
    dependencies=[Depends(require_api_auth)],
)
def events(
    task_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[MemoryEventOut]:
    return [MemoryEventOut(**row) for row in memory_index.recent_events(db, task_id=task_id, limit=limit)]


@router.get("/aggregate", response_model=MemoryAggregateResponse)
def aggregate(
    group_by: str = Query(default="event_type"),
    domain: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=3650),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> MemoryAggregateResponse:
    if group_by not in GROUP_BY:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"group_by는 {', '.join(GROUP_BY)} 중 하나여야 합니다.",
        )
    rows = memory_index.aggregate(
        db, group_by=group_by, since=_since(days), domain=domain, limit=limit
    )
    return MemoryAggregateResponse(
        group_by=group_by, rows=[MemoryAggregateRow(**row) for row in rows]
    )


@router.get("/stats", response_model=MemoryStatsResponse)
def stats(db: Session = Depends(get_db)) -> MemoryStatsResponse:
    return MemoryStatsResponse(**memory_index.stats(db))
