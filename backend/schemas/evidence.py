"""Evidence API schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    title: str
    source: str
    source_type: str
    source_reference: str | None = None
    citation_index: int = 0
    confidence: float
    excerpt: str = ""
    content: str = ""
    uri: str | None = None
    tags: list[str] = Field(default_factory=list)
    is_simulated: bool = True
    from_cache: bool = False
    observed_at: datetime | None = None
    created_at: datetime
