"""Task memory (append-only event log + FTS5) schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class MemoryHit(BaseModel):
    event_id: str
    task_id: str | None = None
    task_title: str = ""
    domain: str = "general"
    event_type: str
    stage: str | None = None
    status: str = "recorded"
    basis: str = "measured"
    actor: str = "orchestrator"
    title: str = ""
    snippet: str = ""
    content: str = ""
    payload: dict = Field(default_factory=dict)
    score: float = 0.0
    created_at: datetime


class MemorySearchResponse(BaseModel):
    query: str
    backend: str
    fts_enabled: bool
    count: int
    total: int = 0
    results: list[MemoryHit]


class MemoryEventOut(BaseModel):
    event_id: str
    task_id: str | None = None
    task_title: str = ""
    domain: str = "general"
    event_type: str
    stage: str | None = None
    status: str = "recorded"
    basis: str = "measured"
    actor: str = "orchestrator"
    title: str = ""
    content: str = ""
    payload: dict = Field(default_factory=dict)
    created_at: datetime


class MemoryAggregateRow(BaseModel):
    key: str
    count: int


class MemoryAggregateResponse(BaseModel):
    group_by: str
    rows: list[MemoryAggregateRow]


class MemoryStatsResponse(BaseModel):
    events: int = 0
    indexed_events: int | None = None
    backend: str
    fts_enabled: bool
    tokenizer: str | None = None
    first_event_at: datetime | None = None
    latest_event_at: datetime | None = None
    by_event_type: list[MemoryAggregateRow] = Field(default_factory=list)
    by_domain: list[MemoryAggregateRow] = Field(default_factory=list)
    append_only: bool = True
