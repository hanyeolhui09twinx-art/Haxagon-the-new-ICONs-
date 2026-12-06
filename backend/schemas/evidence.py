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
    confidence: float
    excerpt: str = ""
    content: str = ""
    uri: str | None = None
    tags: list[str] = Field(default_factory=list)
    is_simulated: bool = True
    created_at: datetime
