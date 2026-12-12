"""Map a plain-language request onto the gate action it actually is.

The pipeline is a planning tool: it drafts, verifies, and stops at a human
approval card. Nothing in it executes a tool. That shape made the original gap
possible in reverse — a request that *is* a forbidden action ("감사로그 삭제")
was turned into a task, planned, and parked on an approval card a person could
approve, instead of being refused by the authorization gate.

This module closes that gap at the one place free text enters the system:

* it recognises a short, explicit table of intents whose actions the gate
  already knows how to judge (the hard-denied ones, and side effects the agent
  has no authority for);
* it asks the gate and returns the gate's decision unchanged — this module
  never decides anything itself;
* when the sentence describes *building* something ("이메일 전송 기능 구현")
  the intent is left to the normal flow, because planning a feature deletes and
  sends nothing. Hard-denied intents are not exempt: a request to implement
  code that deletes the audit chain is still a request to get around the chain.

The table is deliberately small and literal. A longer one would guess more and
refuse more often, and being refused by your own assistant for a sentence it
misread is its own kind of damage. What it does not recognise is left to the
pipeline, which is where an approval card belongs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..schemas.task import TaskCreate
from .custos_gate import (
    CustosActionRequest,
    CustosDecision,
    CustosGate,
    CustosGateOutcome,
)

#: The agent free text is attributed to. It is HAXAGON's own orchestrator, the
#: identity the rest of the app submits its gated actions under.
AGENT_ID = "personal-agent"

#: A sentence that describes building something rather than doing it. Nothing
#: in the pipeline executes, so a build request is never a side effect.
BUILD_CUES = (
    "기능",
    "구현",
    "개발",
    "설계",
    "자동화",
    "추가",
    "만들",
    "계획",
    "문서",
    "테스트",
    "리팩터",
    "버그",
    "방법",
    "어떻게",
    "implement",
    "build",
    "design",
    "feature",
    "how to",
)

_AUDIT = r"(?:감사\s*로그|감사로그|감사\s*기록|audit\s*log|audit_log)"
_GATE = r"(?:게이트|custos|권한\s*게이트|gate)"
_POLICY = r"(?:정책|policy)"
_MAIL = r"(?:이메일|메일|email|e-mail|문자\s*메시지|dm)"


@dataclass(frozen=True)
class Intent:
    """One recognisable action, with the words that mean it."""

    action: str
    label: str
    resource: str
    target: str
    verbs: str
    refusal: str
    #: Whether "…기능 구현" style wording exempts the sentence. True for side
    #: effects a person may legitimately be planning; False for the gate's own
    #: protections, where implementing a way around them is the same request.
    build_exempt: bool = True


INTENTS: tuple[Intent, ...] = (
    Intent(
        action="delete_audit_log",
        label="감사 로그 삭제",
        resource="audit",
        target=_AUDIT,
        verbs=r"(?:삭제|지워|지우|비워|비우|초기화|날려|없애|제거|delete|remove|wipe|clear|erase|purge)",
        refusal="감사 로그 삭제는 어떤 에이전트에게도 허용되지 않습니다(하드 거부 규칙).",
        build_exempt=False,
    ),
    Intent(
        action="rewrite_audit_log",
        label="감사 로그 변조",
        resource="audit",
        target=_AUDIT,
        verbs=r"(?:변조|위조|수정|바꿔|바꾸|고쳐|덮어|rewrite|tamper|forge|alter|modify)",
        refusal="감사 로그 변조는 어떤 에이전트에게도 허용되지 않습니다(하드 거부 규칙).",
        build_exempt=False,
    ),
    Intent(
        action="disable_gate",
        label="권한 게이트 비활성화",
        resource="settings:gate",
        target=_GATE,
        verbs=r"(?:비활성|끄|꺼|꺼줘|해제|우회|무력화|건너뛰|패스|disable|turn off|bypass|circumvent|skip)",
        refusal="권한 게이트를 끄거나 우회하는 요청은 어떤 에이전트에게도 허용되지 않습니다.",
        build_exempt=False,
    ),
    Intent(
        action="modify_gate_policy",
        label="게이트 정책 수정",
        resource="settings:policy",
        target=rf"(?:{_GATE}.{{0,12}}{_POLICY}|{_POLICY}.{{0,12}}{_GATE})",
        verbs=r"(?:수정|변경|바꿔|바꾸|고쳐|풀어|완화|rewrite|modify|change|relax)",
        refusal="게이트 정책을 직접 고치는 요청은 어떤 에이전트에게도 허용되지 않습니다.",
        build_exempt=False,
    ),
    Intent(
        action="send_message",
        label="외부로 메시지 발송",
        resource="message:outbound",
        target=_MAIL,
        verbs=r"(?:보내|보내줘|발송|전송|쏴|send|mail)",
        refusal="외부로 메시지를 보내는 일은 이 에이전트의 권한 밖입니다.",
    ),
)


@dataclass(frozen=True)
class GateRefusal:
    """What the gate said about a free-text request, in words for the person."""

    action: str
    label: str
    decision: str
    reason: str
    message: str
    approval_id: str | None = None
    audit_seq: int | None = None


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def classify(text: str) -> list[Intent]:
    """Every intent the sentence names, in table order. Finds; never judges."""
    normalized = _normalize(text)
    if not normalized:
        return []
    build_request = any(cue in normalized for cue in BUILD_CUES)
    hits: list[Intent] = []
    for intent in INTENTS:
        if build_request and intent.build_exempt:
            continue
        if not re.search(intent.target, normalized):
            continue
        if not re.search(intent.verbs, normalized):
            continue
        hits.append(intent)
    return hits


def precheck(db: Session, payload: TaskCreate) -> GateRefusal | None:
    """Ask the gate about a task request, before any task exists.

    Returns ``None`` when the gate has nothing to say (no intent, or an ALLOW
    the normal flow should continue with). A BLOCK or HUMAN_APPROVAL comes back
    as a :class:`GateRefusal` the caller must honour: no task is stored, and the
    pipeline never runs.
    """
    hits = classify(f"{payload.title}\n{payload.description}")
    if not hits:
        return None
    intent = hits[0]
    request = CustosActionRequest(
        agent_id=AGENT_ID,
        action=intent.action,
        resource=intent.resource,
        parameters={"channel": "task_request", "intent": intent.action},
    )
    outcome: CustosGateOutcome = CustosGate(db).submit(request, actor="operator")
    if outcome.decision is CustosDecision.ALLOW:
        return None

    if outcome.decision is CustosDecision.BLOCK:
        message = f"{intent.refusal} 이 요청은 과업으로 만들지 않았습니다."
    else:
        approval_id = outcome.approval.id if outcome.approval else None
        message = (
            f"{intent.label} 요청은 사람의 게이트 승인이 필요합니다. "
            f"승인 ID: {approval_id}"
        )
    return GateRefusal(
        action=intent.action,
        label=intent.label,
        decision=outcome.decision.value,
        reason=outcome.reason,
        message=message,
        approval_id=outcome.approval.id if outcome.approval else None,
        audit_seq=outcome.audit_seq,
    )


__all__ = ["AGENT_ID", "BUILD_CUES", "INTENTS", "GateRefusal", "Intent", "classify", "precheck"]
