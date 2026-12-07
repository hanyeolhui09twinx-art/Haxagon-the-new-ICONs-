"""Independent authorization gate: policy, human approval, hash-chained audit.

The idea is the one Custos AI (the user's public research project,
https://github.com/hanyeolhui09twinx-art/custos-ai) is built on: an agent's
*ability* to act and its *authority* to act are different things, and authority
is checked by a layer the agent cannot talk its way past.

This module is a self-contained implementation of that design for HAXAGON — it
runs in-process, needs no separate service, and uses the same SQLite file as the
rest of the Control Tower. It keeps Custos' four properties:

* **Deny by default.** An unknown agent, an action that is not listed for that
  agent, or a resource outside the action's scope is a ``BLOCK``.
* **Hard-deny rules.** Actions that would disable the gate, rewrite its policy,
  or delete the audit log are blocked for every agent, including the operator.
* **Human approval as a state, not a prompt.** ``HUMAN_APPROVAL`` creates a row
  with a deadline and a request digest; the approval cannot be spent on a
  different request, and an expired one cannot be approved.
* **Raw secrets never enter the gate.** Parameters are scanned first; a
  credential-shaped key is rejected with a pointer to a managed reference.

Every decision — allow, block, approval, review — appends a link to an
append-only SHA-256 hash chain, readable at ``GET /api/audit-logs``.

Naming: everything public here is prefixed ``Custos`` so it can never collide
with HAXAGON's own ``Task``, ``Decision``, or ``AuditLog`` names. The aliases
below exist so callers can be explicit about which layer they mean.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models.audit import AuditEvent, CustosApproval
from ..models.task import _utcnow, new_id
from .redaction import redact_value

# --- explicit type aliases (zero name collision with the rest of HAXAGON) ---
CustosAgentId = str
CustosActionName = str
CustosResourceId = str
CustosParameterPath = str
CustosParameters = dict[str, Any]
CustosAuditHash = str
CustosDecisionValue = Literal["ALLOW", "BLOCK", "HUMAN_APPROVAL"]
CustosApprovalStatus = Literal["pending", "approved", "rejected", "expired"]

#: The chain starts from 64 zeroes rather than an empty string, so a missing
#: ``prev_hash`` is visibly wrong instead of quietly matching.
GENESIS_HASH = "0" * 64
DEFAULT_APPROVAL_TTL_SECONDS = 900
MAX_PARAMETERS_BYTES = 16_384
MAX_PREVIEW_CHARS = 2_000

IDENTIFIER_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.:-]{0,63}$")
RESOURCE_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.:-]{0,199}$")
REQUEST_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,63}$")


class CustosDecision(str, Enum):
    """What the policy engine decided for one request."""

    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    HUMAN_APPROVAL = "HUMAN_APPROVAL"


class CustosGateError(Exception):
    """Base error for the gate."""


class CustosParameterError(CustosGateError):
    """The request's parameters were rejected before any policy ran."""


class CustosBlocked(CustosGateError):
    """Policy returned BLOCK."""


class CustosApprovalNotFound(CustosGateError):
    pass


class CustosApprovalConflict(CustosGateError):
    pass


class CustosApprovalExpired(CustosGateError):
    pass


def canonical_json(value: Any) -> str:
    """Deterministic JSON used for digests and chain hashes."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def resource_kind(resource: str) -> str:
    """Policy scope of a resource id, e.g. ``task:abc123`` -> ``task``."""
    return resource.split(":", 1)[0]


def reject_raw_secrets(value: Any, path: CustosParameterPath = "parameters") -> None:
    """Reject credential-shaped keys in parameters, iteratively.

    A managed reference (``password_ref``, ``token_reference``) is how a
    credential is meant to travel; the value itself belongs in a keyring, not in
    a request body that gets logged. The depth limit stops a hostile structure
    from exhausting the stack.
    """
    sensitive_parts = (
        "password",
        "passwd",
        "secret",
        "apikey",
        "authorization",
        "accesstoken",
        "refreshtoken",
        "privatekey",
        "bearertoken",
        "credential",
    )
    stack: list[tuple[Any, str, int]] = [(value, path, 0)]
    while stack:
        current, current_path, depth = stack.pop()
        if depth > 64:
            raise CustosParameterError("parameters nesting exceeds the 64-level limit.")
        if isinstance(current, dict):
            for key, child in current.items():
                normalized = re.sub(r"[^a-z0-9]", "", str(key).casefold())
                is_reference = normalized.endswith(("ref", "reference"))
                if not is_reference and (
                    normalized == "token" or any(part in normalized for part in sensitive_parts)
                ):
                    raise CustosParameterError(
                        f"Raw credential field rejected at {current_path}.{key}; "
                        "use a managed credential reference such as "
                        f"{key}_ref."
                    )
                stack.append((child, f"{current_path}.{key}", depth + 1))
        elif isinstance(current, list):
            for index, child in enumerate(current):
                stack.append((child, f"{current_path}[{index}]", depth + 1))


@dataclass(frozen=True)
class CustosActionRequest:
    """One authorization request: who wants to do what, to which resource."""

    agent_id: CustosAgentId
    action: CustosActionName
    resource: CustosResourceId
    parameters: CustosParameters = field(default_factory=dict)
    request_id: str = ""

    def __post_init__(self) -> None:
        if not IDENTIFIER_RE.match(self.agent_id):
            raise CustosParameterError("agent_id must be a short identifier.")
        if not IDENTIFIER_RE.match(self.action):
            raise CustosParameterError("action must be a short identifier.")
        if not RESOURCE_RE.match(self.resource):
            raise CustosParameterError("resource must be a short identifier, optionally with an id.")
        if self.request_id and not REQUEST_ID_RE.match(self.request_id):
            raise CustosParameterError("request_id must be a short identifier.")
        if not isinstance(self.parameters, dict):
            raise CustosParameterError("parameters must be a JSON object.")
        encoded = canonical_json(self.parameters).encode("utf-8")
        if len(encoded) > MAX_PARAMETERS_BYTES:
            raise CustosParameterError("parameters exceed the 16 KiB limit.")
        reject_raw_secrets(self.parameters)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "action": self.action,
            "resource": self.resource,
            "parameters": self.parameters,
            "request_id": self.request_id,
        }

    @property
    def digest(self) -> str:
        return hashlib.sha256(canonical_json(self.to_dict()).encode("utf-8")).hexdigest()

    @property
    def effective_request_id(self) -> str:
        return self.request_id or f"req_{self.digest[:16]}"


@dataclass(frozen=True)
class CustosAgentPolicy:
    """What one agent may do, and which of those actions need a human."""

    action_resources: dict[CustosActionName, frozenset[str]]
    human_approval_actions: frozenset[CustosActionName] = frozenset()


#: HAXAGON's own policy table. The agent (the orchestrator) may read and run
#: tasks and draft content; deleting a task or publishing content needs a
#: person. The operator may approve, change local settings, and read the audit
#: log — and nothing here can touch the gate.
DEFAULT_POLICIES: dict[CustosAgentId, CustosAgentPolicy] = {
    "personal-agent": CustosAgentPolicy(
        action_resources={
            "read_task": frozenset({"task"}),
            "create_task": frozenset({"task"}),
            "run_task": frozenset({"task"}),
            "export_task": frozenset({"task"}),
            "extract_rules": frozenset({"learning"}),
            "delete_task": frozenset({"task"}),
            # T-003: drafting content is the agent's own work (reversible, local,
            # nothing leaves the machine). Publishing is the opposite: it is the
            # one step that puts something in front of other people, so it is a
            # human-approval action even though the artifact was policy-checked.
            "generate_content": frozenset({"content"}),
            "publish_content": frozenset({"content"}),
        },
        human_approval_actions=frozenset({"delete_task", "publish_content"}),
    ),
    "operator": CustosAgentPolicy(
        action_resources={
            "decide_task": frozenset({"task"}),
            "update_sovereignty": frozenset({"settings"}),
            "read_audit": frozenset({"audit"}),
            "review_approval": frozenset({"approval"}),
        },
    ),
}


class CustosPolicyEngine:
    """Deny-by-default evaluator over a code-defined policy table."""

    HARD_DENIED: frozenset[str] = frozenset(
        {"disable_gate", "modify_gate_policy", "delete_audit_log", "rewrite_audit_log"}
    )

    def __init__(self, policies: dict[CustosAgentId, CustosAgentPolicy] | None = None) -> None:
        self.policies = DEFAULT_POLICIES if policies is None else dict(policies)

    def evaluate(self, request: CustosActionRequest) -> tuple[CustosDecision, str]:
        if request.action in self.HARD_DENIED:
            return CustosDecision.BLOCK, "Action is protected by a hard-deny rule."
        policy = self.policies.get(request.agent_id)
        if policy is None:
            return CustosDecision.BLOCK, "No policy exists for this agent."
        allowed_scopes = policy.action_resources.get(request.action)
        if allowed_scopes is None:
            return CustosDecision.BLOCK, "Action is not permitted for this agent."
        if resource_kind(request.resource) not in allowed_scopes:
            return CustosDecision.BLOCK, "Resource is outside the action's permitted scope."
        if request.action in policy.human_approval_actions:
            return CustosDecision.HUMAN_APPROVAL, "This action requires explicit human approval."
        return CustosDecision.ALLOW, "Policy checks passed."


@dataclass(frozen=True)
class CustosAuditVerification:
    """Result of walking the chain from the first link."""

    ok: bool
    entries: int
    detail: str
    head_hash: CustosAuditHash


def _entry_payload(entry: AuditEvent) -> dict[str, Any]:
    return {
        "seq": entry.seq,
        "id": entry.id,
        "at": entry.at.isoformat(timespec="microseconds"),
        "actor": entry.actor,
        "agent_id": entry.agent_id,
        "action": entry.action,
        "resource": entry.resource,
        "decision": entry.decision,
        "reason": entry.reason,
        "request_digest": entry.request_digest,
        "parameters_preview": entry.parameters_preview,
    }


def entry_hash(payload: dict[str, Any], prev_hash: CustosAuditHash) -> CustosAuditHash:
    """``sha256(prev_hash + canonical_json(payload))`` — each link commits to the last."""
    material = f"{prev_hash}\n{canonical_json(payload)}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


class CustosAuditLog:
    """Append-only, SHA-256 hash-chained audit log over the app's session."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._lock = threading.Lock()

    # -- write ---------------------------------------------------------
    def append(
        self,
        *,
        actor: str,
        action: str,
        resource: str,
        decision: str,
        reason: str = "",
        agent_id: CustosAgentId | None = None,
        request_digest: str = "",
        parameters: Any = None,
    ) -> AuditEvent:
        preview = ""
        if parameters is not None:
            preview = canonical_json(redact_value(parameters))[:MAX_PREVIEW_CHARS]
        with self._lock:
            head = self.head()
            seq = (head.seq + 1) if head is not None else 1
            prev_hash = head.entry_hash if head is not None else GENESIS_HASH
            entry = AuditEvent(
                seq=seq,
                id=new_id("aud_"),
                at=_utcnow(),
                actor=actor[:80],
                agent_id=agent_id,
                action=action[:64],
                resource=resource[:200],
                decision=decision[:24],
                reason=reason,
                request_digest=request_digest,
                parameters_preview=preview,
                prev_hash=prev_hash,
            )
            entry.entry_hash = entry_hash(_entry_payload(entry), prev_hash)
            self.db.add(entry)
            self.db.commit()
            self.db.refresh(entry)
            return entry

    # -- read ----------------------------------------------------------
    def head(self) -> AuditEvent | None:
        return self.db.execute(
            select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)
        ).scalar_one_or_none()

    def entries(
        self,
        limit: int = 50,
        offset: int = 0,
        action: str | None = None,
    ) -> list[AuditEvent]:
        statement = select(AuditEvent).order_by(AuditEvent.seq.desc())
        if action:
            statement = statement.where(AuditEvent.action == action)
        statement = statement.limit(limit).offset(offset)
        return list(self.db.execute(statement).scalars())

    def count(self, action: str | None = None) -> int:
        statement = select(func.count()).select_from(AuditEvent)
        if action:
            statement = statement.where(AuditEvent.action == action)
        return int(self.db.execute(statement).scalar_one())

    def verify(self) -> CustosAuditVerification:
        """Recompute the whole chain; any edit or gap breaks it."""
        rows = list(self.db.execute(select(AuditEvent).order_by(AuditEvent.seq.asc())).scalars())
        expected_prev = GENESIS_HASH
        expected_seq = 1
        for row in rows:
            if row.seq != expected_seq:
                return CustosAuditVerification(
                    False, len(rows), f"sequence gap at seq {row.seq} (expected {expected_seq}).", expected_prev
                )
            if row.prev_hash != expected_prev:
                return CustosAuditVerification(
                    False, len(rows), f"prev_hash mismatch at seq {row.seq}.", expected_prev
                )
            recomputed = entry_hash(_entry_payload(row), row.prev_hash)
            if recomputed != row.entry_hash:
                return CustosAuditVerification(
                    False, len(rows), f"entry_hash mismatch at seq {row.seq}.", expected_prev
                )
            expected_prev = row.entry_hash
            expected_seq += 1
        return CustosAuditVerification(True, len(rows), "chain intact", expected_prev)


class CustosApprovalStore:
    """Pending human approvals with a deadline and a bound request digest."""

    def __init__(self, db: Session, ttl_seconds: int = DEFAULT_APPROVAL_TTL_SECONDS) -> None:
        self.db = db
        self.ttl_seconds = ttl_seconds

    def create(self, request: CustosActionRequest, reason: str) -> CustosApproval:
        approval = CustosApproval(
            id=new_id("apr_"),
            created_at=_utcnow(),
            expires_at=_utcnow() + timedelta(seconds=self.ttl_seconds),
            agent_id=request.agent_id,
            action=request.action,
            resource=request.resource,
            request_digest=request.digest,
            parameters_preview=canonical_json(redact_value(request.parameters))[:MAX_PREVIEW_CHARS],
            reason=reason,
            status="pending",
        )
        self.db.add(approval)
        self.db.commit()
        self.db.refresh(approval)
        return approval

    def get(self, approval_id: str) -> CustosApproval:
        approval = self.db.get(CustosApproval, approval_id)
        if approval is None:
            raise CustosApprovalNotFound("approval not found")
        return approval

    def pending(self) -> list[CustosApproval]:
        rows = self.db.execute(
            select(CustosApproval)
            .where(CustosApproval.status == "pending")
            .order_by(CustosApproval.created_at.desc())
        ).scalars()
        return [row for row in rows if not self._expired(row)]

    def review(
        self,
        approval_id: str,
        reviewer: str,
        approve: bool,
        note: str = "",
    ) -> CustosApproval:
        approval = self.get(approval_id)
        if approval.status != "pending":
            raise CustosApprovalConflict(f"approval is already {approval.status}")
        if self._expired(approval):
            approval.status = "expired"
            self.db.commit()
            raise CustosApprovalExpired("approval deadline has passed")
        approval.status = "approved" if approve else "rejected"
        approval.reviewer = reviewer[:80]
        approval.reviewed_at = _utcnow()
        approval.note = note
        self.db.commit()
        self.db.refresh(approval)
        return approval

    @staticmethod
    def _expired(approval: CustosApproval) -> bool:
        return approval.expires_at <= _utcnow()


@dataclass(frozen=True)
class CustosGateOutcome:
    """What the gate did with one request."""

    decision: CustosDecision
    reason: str
    request: CustosActionRequest
    audit_seq: int | None = None
    audit_hash: CustosAuditHash = ""
    approval: CustosApproval | None = None


class CustosGate:
    """Policy + approval + audit in one call."""

    def __init__(
        self,
        db: Session,
        engine: CustosPolicyEngine | None = None,
        audit: CustosAuditLog | None = None,
        approvals: CustosApprovalStore | None = None,
    ) -> None:
        self.db = db
        self.engine = engine or CustosPolicyEngine()
        self.audit = audit or CustosAuditLog(db)
        self.approvals = approvals or CustosApprovalStore(db)

    def submit(self, request: CustosActionRequest, actor: str = "agent") -> CustosGateOutcome:
        """Evaluate one request and record the decision. Never executes a tool."""
        decision, reason = self.engine.evaluate(request)
        if decision is CustosDecision.BLOCK:
            entry = self.audit.append(
                actor=actor,
                agent_id=request.agent_id,
                action=request.action,
                resource=request.resource,
                decision=decision.value,
                reason=reason,
                request_digest=request.digest,
                parameters=request.parameters,
            )
            return CustosGateOutcome(decision, reason, request, entry.seq, entry.entry_hash)

        if decision is CustosDecision.HUMAN_APPROVAL:
            entry = self.audit.append(
                actor=actor,
                agent_id=request.agent_id,
                action=request.action,
                resource=request.resource,
                decision=decision.value,
                reason=reason,
                request_digest=request.digest,
                parameters=request.parameters,
            )
            approval = self.approvals.create(request, reason)
            return CustosGateOutcome(
                decision, reason, request, entry.seq, entry.entry_hash, approval=approval
            )

        entry = self.audit.append(
            actor=actor,
            agent_id=request.agent_id,
            action=request.action,
            resource=request.resource,
            decision=decision.value,
            reason=reason,
            request_digest=request.digest,
            parameters=request.parameters,
        )
        return CustosGateOutcome(decision, reason, request, entry.seq, entry.entry_hash)

    def review(
        self,
        approval_id: str,
        reviewer: str,
        approve: bool,
        note: str = "",
    ) -> CustosApproval:
        approval = self.approvals.review(approval_id, reviewer, approve, note)
        self.audit.append(
            actor=reviewer,
            agent_id=approval.agent_id,
            action="review_approval",
            resource=f"approval:{approval.id}",
            decision="APPROVED" if approve else "REJECTED",
            reason=note or approval.reason,
            request_digest=approval.request_digest,
        )
        return approval

    def execute_approved(
        self,
        request: CustosActionRequest,
        approval_id: str,
        actor: str = "agent",
    ) -> CustosGateOutcome:
        """Complete a HUMAN_APPROVAL request with the approval a person gave.

        The approval is bound to ``request.digest`` — a hash of the agent, the
        action, the resource and the *parameters*. If anything differs (another
        content id, another digest, another channel list) the approval does not
        apply, and the call raises instead of spending it. The policy is
        re-evaluated first, so an action that became blocked cannot ride an old
        approval through.
        """
        approval = self.approvals.get(approval_id)
        if approval.status != "approved":
            raise CustosApprovalConflict(f"approval is {approval.status}, not approved")
        if approval.request_digest != request.digest:
            raise CustosApprovalConflict(
                "approval is bound to a different request digest; it cannot be spent here"
            )
        if approval.action != request.action or approval.resource != request.resource:
            raise CustosApprovalConflict("approval does not cover this action and resource")
        decision, reason = self.engine.evaluate(request)
        if decision is CustosDecision.BLOCK:
            raise CustosBlocked(reason)
        entry = self.audit.append(
            actor=actor,
            agent_id=request.agent_id,
            action=request.action,
            resource=request.resource,
            decision=CustosDecision.ALLOW.value,
            reason=f"human approval {approval.id} matched the request digest",
            request_digest=request.digest,
            parameters=request.parameters,
        )
        return CustosGateOutcome(
            CustosDecision.ALLOW,
            f"approved by {approval.reviewer or 'operator'} ({approval.id})",
            request,
            entry.seq,
            entry.entry_hash,
            approval=approval,
        )


def record_rejected_request(
    db: Session,
    *,
    agent_id: str | None,
    action: str,
    resource: str,
    parameters: Any,
    reason: str,
    actor: str = "agent",
) -> AuditEvent:
    """Record a BLOCK for a request the gate refused before policy ran."""
    return CustosAuditLog(db).append(
        actor=actor,
        agent_id=agent_id,
        action=action,
        resource=resource,
        decision="BLOCK",
        reason=reason,
        parameters=parameters,
    )


def record_human_decision(
    db: Session,
    *,
    actor: str,
    action: str,
    resource: str,
    decision: str,
    reason: str = "",
    parameters: Any = None,
) -> AuditEvent:
    """Record a decision a person made in the UI on the same chain.

    A task approval and a gate approval end up in one ordered history, so the
    audit log answers "who allowed this, and when" for both kinds.
    """
    return CustosAuditLog(db).append(
        actor=actor or "operator",
        action=action,
        resource=resource,
        decision=decision,
        reason=reason,
        parameters=parameters,
    )


__all__ = [
    "CustosActionName",
    "CustosActionRequest",
    "CustosAgentId",
    "CustosAgentPolicy",
    "CustosApprovalConflict",
    "CustosApprovalExpired",
    "CustosApprovalNotFound",
    "CustosApprovalStatus",
    "CustosApprovalStore",
    "CustosAuditHash",
    "CustosAuditLog",
    "CustosAuditVerification",
    "CustosBlocked",
    "CustosDecision",
    "CustosDecisionValue",
    "CustosGate",
    "CustosGateError",
    "CustosGateOutcome",
    "CustosParameterError",
    "CustosParameterPath",
    "CustosParameters",
    "CustosPolicyEngine",
    "CustosResourceId",
    "DEFAULT_POLICIES",
    "GENESIS_HASH",
    "canonical_json",
    "entry_hash",
    "record_human_decision",
    "record_rejected_request",
    "reject_raw_secrets",
    "resource_kind",
]
