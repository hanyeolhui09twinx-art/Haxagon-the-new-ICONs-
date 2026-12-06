"""Sovereignty & data-contribution schemas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ContributionSettings(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    enabled: bool = False
    anonymous: bool = True
    scope: list[str] = Field(default_factory=lambda: ["verification_traces"])
    transport: str = "none"


class SovereigntyState(BaseModel):
    local_first: bool = True
    owned_by: str = "user"
    paywall: bool = False
    data_contribution: ContributionSettings = Field(default_factory=ContributionSettings)
    notes: list[str] = Field(default_factory=list)


class SovereigntyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contribution_enabled: bool | None = None
    anonymous: bool | None = None
