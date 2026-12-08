"""Contracts for the authorization gate and the audit log."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AgentActionRequest(BaseModel):
    """An agent asking the gate for permission to act."""

    agent_id: str = Field(min_length=1, max_length=64, examples=["personal-agent"])
    action: str = Field(min_length=1, max_length=64, examples=["delete_task"])
    resource: str = Field(min_length=1, max_length=200, examples=["task:abc123"])
    parameters: dict[str, Any] = Field(default_factory=dict)
    request_id: str = Field(default="", max_length=64)
    actor: str = Field(default="agent", max_length=80)


class AuditRef(BaseModel):
    seq: int | None = None
    hash: str = ""


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str
    action: str
    resource: str
    status: str
    reason: str
    parameters_preview: str
    created_at: datetime
    expires_at: datetime
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    note: str = ""


class ExecutionOut(BaseModel):
    """What happened after the decision.

    HAXAGON's gate authorizes and records; it does not hold tool credentials, so
    an ALLOW is reported as simulated rather than pretending something ran.
    """

    status: str
    detail: str


class AgentActionResponse(BaseModel):
    ok: bool
    decision: str
    reason: str
    request_id: str
    request_digest: str
    audit: AuditRef
    approval: ApprovalOut | None = None
    execution: ExecutionOut


class ApprovalReviewRequest(BaseModel):
    reviewer: str = Field(default="operator", max_length=80)
    approve: bool
    note: str = Field(default="", max_length=2000)


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    id: str
    at: datetime
    actor: str
    agent_id: str | None = None
    action: str
    resource: str
    decision: str
    reason: str
    request_digest: str
    parameters_preview: str
    prev_hash: str
    entry_hash: str


class ChainOut(BaseModel):
    ok: bool
    entries: int
    detail: str
    head_hash: str


class AuditLogResponse(BaseModel):
    ok: bool
    total: int
    chain: ChainOut
    events: list[AuditEventOut]


class ApprovalListResponse(BaseModel):
    ok: bool
    pending: list[ApprovalOut]


class GrantOut(BaseModel):
    """One execution grant, as a reviewer sees it.

    No token and no excerpt: the grant's authority is the row, and the excerpt
    stays out of every response and every log. What is shown is the binding —
    the action, the target, the digests and the state — so "was this spent, and
    for what" is answerable.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    expires_at: datetime
    action: str
    resource: str
    status: str
    request_digest: str
    evidence_digest: str
    audit_seq: int | None = None
    consumed_at: datetime | None = None
    consumer: str | None = None


class GrantListResponse(BaseModel):
    ok: bool = True
    grants: list[GrantOut]
