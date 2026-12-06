"""Plan and proposal API schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PlanStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_index: int
    title: str
    detail: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    estimated_effort: str = "1d"
    status: str = "planned"


class ProposalArtifact(BaseModel):
    path: str = ""
    language: str = "text"
    purpose: str = ""
    code: str = ""


class ProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    version: int = 1
    title: str
    summary: str = ""
    approach: str = ""
    artifacts: list[dict] = Field(default_factory=list)
    risks: list[dict] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    engine: str = "local"
    model: str | None = None
    created_at: datetime
