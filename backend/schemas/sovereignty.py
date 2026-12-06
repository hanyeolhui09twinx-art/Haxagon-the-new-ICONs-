"""Sovereignty & autonomy schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ContributionSettings(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    enabled: bool = False
    anonymous: bool = True
    scope: list[str] = Field(default_factory=lambda: ["verification_traces"])
    transport: str = "none"


class AutonomySettings(BaseModel):
    """How much the agent decides alone.

    ``ask_when_needed``  — run the pipeline, stop at the approval gate.
    ``always_confirm``   — ask before the pipeline starts at all.
    The approval gate itself never disappears.
    """

    model_config = ConfigDict(from_attributes=True)

    approval_policy: Literal["ask_when_needed", "always_confirm"] = "ask_when_needed"


class SovereigntyState(BaseModel):
    local_first: bool = True
    owned_by: str = "user"
    paywall: bool = False
    data_contribution: ContributionSettings = Field(default_factory=ContributionSettings)
    autonomy: AutonomySettings = Field(default_factory=AutonomySettings)
    notes: list[str] = Field(default_factory=list)


class SovereigntyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contribution_enabled: bool | None = None
    anonymous: bool | None = None
    approval_policy: Literal["ask_when_needed", "always_confirm"] | None = None
