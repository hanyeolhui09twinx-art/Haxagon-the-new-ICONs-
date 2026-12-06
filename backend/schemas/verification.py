"""Verification API schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CheckOut(BaseModel):
    id: str
    label: str
    passed: bool
    weight: float = 1.0
    detail: str = ""


class VerificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    proposal_id: str | None = None
    stage: str
    verdict: str
    score: float
    checks: list[dict] = Field(default_factory=list)
    notes: str = ""
    created_at: datetime
