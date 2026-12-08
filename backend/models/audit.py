"""Append-only audit records and the pending-approval queue.

Two tables, both written only through :mod:`backend.security.custos_gate`:

``audit_events``
    One row per authorization decision, linked to the previous row by its
    SHA-256 hash. There is no update and no delete path: ORM events raise on
    both, exactly like the task-memory log, so the chain cannot be rewritten
    through the application.

``custos_approvals``
    A decision that came back as ``HUMAN_APPROVAL`` becomes a row here. It has
    a deadline, exactly one reviewer decision, and the request digest it was
    raised for (so an approval cannot be spent on a different request).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, event as sa_event
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base
from .task import _utcnow, new_id

#: Approval lifecycle. ``EXPIRED`` is written lazily when a stale row is read.
APPROVAL_STATUSES = ("pending", "approved", "rejected", "expired")

#: Grant lifecycle. A grant is the only thing an execution may present, and it is
#: spent on first use: ``issued`` -> ``consumed`` happens once, atomically.
GRANT_STATUSES = ("issued", "consumed", "expired", "revoked")


class AuditEvent(Base):
    """One link of the audit chain. Append-only."""

    __tablename__ = "audit_events"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(48), unique=True, default=lambda: new_id("aud_"))
    at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False, default="system")
    agent_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    parameters_preview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


class CustosApproval(Base):
    """A human decision waiting in the queue."""

    __tablename__ = "custos_approvals"

    id: Mapped[str] = mapped_column(String(48), primary_key=True, default=lambda: new_id("apr_"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    agent_id: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    parameters_preview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    reviewer: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class CustosGrant(Base):
    """One single-use execution grant.

    The row is the authority; the token is only the handle a caller holds. Only
    a SHA-256 of the token is stored, so a leaked database does not yield a
    usable grant, and spending is an ``UPDATE … WHERE status = 'issued'`` whose
    row count decides whether this call was the one that consumed it.

    What the grant is bound to is stored on the row, not inside the token: the
    action, the resource, the argument digest, the evidence digest and an
    expiry. A MAC over the whole set is what makes a forged token fail — a
    caller cannot edit a field and re-sign it without the process key.
    """

    __tablename__ = "custos_grants"

    id: Mapped[str] = mapped_column(String(48), primary_key=True, default=lambda: new_id("grt_"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    agent_id: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_digest: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    nonce: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    audit_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chain_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="issued")
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consumer: Mapped[str | None] = mapped_column(String(80), nullable=True)


@sa_event.listens_for(AuditEvent, "before_update")
def _audit_events_are_append_only(_mapper, _connection, target: AuditEvent) -> None:
    raise ValueError("audit_events is append-only; an existing entry cannot be updated.")


@sa_event.listens_for(AuditEvent, "before_delete")
def _audit_events_cannot_be_deleted(_mapper, _connection, target: AuditEvent) -> None:
    raise ValueError("audit_events is append-only; an existing entry cannot be deleted.")
