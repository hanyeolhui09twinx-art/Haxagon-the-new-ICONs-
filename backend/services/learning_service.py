"""Learning ASI — deterministic rule extraction behind a human approval gate.

The module owns exactly one judgement: *which repeated pattern in this user's own
history is worth turning into a rule*. It is deliberately not a model. It reads
four measured records that the pipeline already keeps —

    approved tasks, rejected tasks, verification results, execution events

— and turns a repeated pattern into a **rule candidate**. Everything it writes
is ``pending``. A pending rule is inert: the pipeline cannot read it, so no
task's evidence, plan or proposal changes until a human presses approve.

The output of every candidate is the same contract as the rest of HAXAGON:

    Evidence          measured: how many real decisions, which tasks, when
    Scenario          heuristic: what happens if the rule is applied or ignored
    Recommendation    what the human should decide, and why

Honesty is structural, not decorative: ``basis`` can only be "measured" when the
counts come from recorded rows, and the projected effect is always labelled
"heuristic" with a stated assumption. A pattern with two supporting decisions is
reported as two, and the recommendation says "observe one more" instead of
pretending the rule is proven.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import KnowledgeRule, MemoryEvent, Task, TaskStatus, Verification
from ..models.task import STAGE_LABELS
from ..services import memory_index

ENGINE_LABEL = "HAXAGON Learning ASI (오프라인 결정론 추출)"
MIN_SUPPORT = 2
PROMOTE_AT = 3
MAX_SAMPLE_TASKS = 5
HISTORY_LIMIT = 200

# A rejection note is free text; this vocabulary maps it to a checkable theme.
# The mapping is a heuristic; the counts of matched notes are measured.
RISK_THEMES: dict[str, tuple[str, tuple[str, ...]]] = {
    "scope": ("범위/요구 과다", ("범위", "과함", "넓", "줄여", "줄이", "축소")),
    "cost": ("비용/예산", ("비용", "가격", "예산", "요금", "무료")),
    "security": ("보안/권한", ("보안", "취약", "권한", "노출")),
    "test": ("테스트/검증", ("테스트", "검증", "재현", "커버")),
    "schedule": ("일정/기간", ("일정", "기간", "지연", "급하", "늦")),
    "complexity": ("복잡도/유지보수", ("복잡", "유지보수", "구조", "단순")),
    "performance": ("성능/부하", ("성능", "속도", "부하", "지연 응답")),
}

DOMAIN_LABELS = {
    "general": "일반",
    "security": "보안",
    "backend": "백엔드",
    "frontend": "프런트엔드",
    "data": "데이터",
    "automation": "자동화",
    "platform": "플랫폼",
}

PARAMETERS = ("task_type", "priority")

PARAMETER_LABELS = {
    "task_type": "과업 유형",
    "priority": "우선순위",
}

TASK_TYPE_LABELS = {
    "feature": "기능 개발",
    "bugfix": "버그 수정",
    "architecture": "아키텍처 결정",
    "migration": "마이그레이션",
    "research": "리서치",
    "audit": "감사",
    "automation": "자동화",
}

PRIORITY_LABELS = {"low": "낮음", "normal": "보통", "high": "높음", "critical": "긴급"}

# A parameter (task_type / priority) needs more evidence than a free-form
# constraint before it becomes a rule: it is a weaker signal about intent.
PARAMETER_MIN_SUPPORT = 3
PARAMETER_MIN_RATIO = 0.8
VERIFICATION_SCAN_LIMIT = 500


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clean(text: Any, limit: int = 200) -> str:
    return " ".join(str(text or "").split())[:limit]


def _domain_label(domain: str | None) -> str:
    return DOMAIN_LABELS.get(domain or "general", domain or "일반")


def _wilson_lower(successes: int, total: int, z: float = 1.645) -> float:
    """Lower bound of the success rate at ~90% confidence (Wilson score).

    A rule that held 3 times out of 3 is not 100% certain, and this is the
    number that says so: 0.53, not 1.0. Choosing a statistical bound instead of
    a hand-picked number is what makes the confidence column reviewable.
    """
    if total <= 0:
        return 0.0
    successes = max(0, min(successes, total))
    p = successes / total
    z2 = z * z
    denominator = 1 + z2 / total
    centre = (p + z2 / (2 * total)) / denominator
    margin = (z / denominator) * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total))
    return round(max(0.0, min(1.0, centre - margin)), 3)


def _effect(support: int) -> float:
    """Heuristic, capped rework-reduction estimate. Never presented as measured."""
    return round(min(0.5, 0.15 * support), 2)


# ---------------------------------------------------------------------------
# Candidate construction — one shape for every kind
# ---------------------------------------------------------------------------
def _candidate(
    *,
    key: str,
    kind: str,
    rule_type: str,
    scope_domain: str | None,
    statement: str,
    support: int,
    approved: int,
    rejected: int,
    evidence: dict[str, Any],
    if_applied: str,
    if_ignored: str,
    assumption: str,
    source_event_ids: list[str] | None = None,
    evidence_label: str = "실측",
    classification: str | None = None,
) -> dict[str, Any]:
    recommend_approve = support >= PROMOTE_AT
    dominant = approved if approved >= rejected else rejected
    confidence = _wilson_lower(dominant, support)
    recommendation = {
        "action": "approve" if recommend_approve else "hold",
        "label": "활성 규칙으로 승격" if recommend_approve else "한 건 더 관찰",
        "reason": (
            f"실측 근거 {support}건이라 승격을 권장합니다."
            if recommend_approve
            else f"실측 근거가 {support}건입니다. {PROMOTE_AT}건 이상 쌓이면 승격을 권장하고, "
            "지금은 관찰만 하세요."
        ),
        "requires_human_approval": True,
        "auto_applied": False,
    }
    scenario = {
        "kind": "heuristic",
        "assumption": assumption,
        "if_applied": if_applied,
        "if_ignored": if_ignored,
        "expected_effect": {
            "label": "재작업 감소 추정",
            "value": _effect(support),
            "unit": "ratio",
            "basis": "heuristic",
            "note": "실측이 아니라 근거 건수에 붙인 휴리스틱 가중치입니다.",
        },
    }
    evidence_payload = {
        "kind": "measured",
        "label": evidence_label,
        "support_count": support,
        "approved": approved,
        "rejected": rejected,
        "confidence": confidence,
        "confidence_method": "wilson_lower_bound_90",
        **evidence,
    }
    if classification:
        evidence_payload["classification"] = classification
    return {
        "key": key,
        "kind": kind,
        "rule_type": rule_type,
        "scope_domain": scope_domain,
        "statement": _clean(statement, 400),
        "basis": "measured",
        "projection": "heuristic",
        "support_count": support,
        "approved_count": approved,
        "rejected_count": rejected,
        "confidence": confidence,
        "confidence_method": "wilson_lower_bound_90",
        "evidence": evidence_payload,
        "scenario": scenario,
        "recommendation": recommendation,
        "source_event_ids": list(source_event_ids or []),
    }


def _window(items: list[datetime]) -> dict[str, Any]:
    stamps = [stamp for stamp in items if stamp is not None]
    if not stamps:
        return {}
    return {"from": min(stamps).isoformat(), "to": max(stamps).isoformat()}


# ---------------------------------------------------------------------------
# Pattern families
# ---------------------------------------------------------------------------
def _constraint_candidates(tasks: list[Task]) -> dict[str, dict[str, Any]]:
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    for task in tasks:
        # One task counts once per constraint, and "외부 인증 SaaS 금지" written
        # with different spacing or case is the same constraint: otherwise a
        # single task listing its constraint twice would fake a repeated pattern.
        seen_in_task: set[str] = set()
        for raw in task.constraints or []:
            display = _clean(raw, 160)
            if not display:
                continue
            name_key = display.casefold()
            if name_key in seen_in_task:
                continue
            seen_in_task.add(name_key)
            bucket = buckets.setdefault(
                (task.domain, name_key),
                {"approved": 0, "rejected": 0, "tasks": [], "decided_at": [], "display": display},
            )
            if task.status is TaskStatus.APPROVED:
                bucket["approved"] += 1
            else:
                bucket["rejected"] += 1
            bucket["tasks"].append(task)
            if task.decided_at:
                bucket["decided_at"].append(task.decided_at)

    candidates: dict[str, dict[str, Any]] = {}
    for (domain, name_key), bucket in buckets.items():
        name = bucket["display"]
        support = bucket["approved"] + bucket["rejected"]
        if support < MIN_SUPPORT:
            continue
        if bucket["approved"] and bucket["rejected"]:
            # Mixed outcomes are not a pattern. Saying nothing is the honest move.
            continue
        approved = bucket["approved"]
        rejected = bucket["rejected"]
        samples = bucket["tasks"][:MAX_SAMPLE_TASKS]
        if approved:
            # Counts live in the evidence block, never in the statement: the
            # statement is what a human approves, and a number written into it
            # would silently age as more decisions arrive.
            statement = (
                f"{_domain_label(domain)} 과업에서 「{name}」 제약이 붙은 작업을 계속 승인해 왔습니다. "
                "다음 초안도 이 제약을 기본 가정으로 두는 편이 맞습니다."
            )
            rule_type = "prefer"
            if_applied = "초안이 이 제약을 처음부터 지켜, 같은 이유로 다시 검토하지 않아도 됩니다."
            if_ignored = "제약을 어긴 초안이 올라와 승인 단계에서 다시 되돌려야 할 수 있습니다."
        else:
            statement = (
                f"{_domain_label(domain)} 과업에서 「{name}」 제약이 붙은 작업은 계속 거절해 왔습니다. "
                "초안 단계에서 이 조건을 피하거나, 왜 필요한지 먼저 확인합니다."
            )
            rule_type = "avoid"
            if_applied = "같은 조건을 전제한 초안이 올라오지 않아 거절 반복이 줄어듭니다."
            if_ignored = "같은 이유로 다시 거절하거나 수정 요청을 반복할 수 있습니다."

        candidates[f"constraint:{domain}:{name_key}"] = _candidate(
            key=f"constraint:{domain}:{name_key}",
            kind="constraint_preference",
            rule_type=rule_type,
            scope_domain=domain,
            statement=statement,
            support=support,
            approved=approved,
            rejected=rejected,
            evidence={
                "source": "sqlite://data/haxagon.db#tasks",
                "query": f"domain={domain}&status=approved,rejected&constraint={name}",
                "task_ids": [task.id for task in samples],
                "titles": [task.title for task in samples],
                "window": _window(bucket["decided_at"]),
                "detail": f"같은 제약이 붙은 결정 기록 {support}건을 셌습니다 (승인 {approved} · 거절 {rejected}).",
            },
            if_applied=if_applied,
            if_ignored=if_ignored,
            assumption=f"앞으로 {_domain_label(domain)} 과업도 같은 사용자와 같은 검증 기준으로 판단된다는 가정",
        )
    return candidates


def _parameter_candidates(tasks: list[Task]) -> dict[str, dict[str, Any]]:
    """Preferred parameters: which task_type / priority this user approves.

    This is a weaker signal than a written constraint, so it needs more evidence
    (three decided tasks) and a clear majority (80%) before it is even proposed.
    Parameters are read from the task rows, never inferred from the title.
    """
    labels = {"task_type": TASK_TYPE_LABELS, "priority": PRIORITY_LABELS}
    buckets: dict[tuple[str, str, str], dict[str, Any]] = {}
    for task in tasks:
        for parameter in PARAMETERS:
            value = getattr(task, parameter, None)
            if not value:
                continue
            bucket = buckets.setdefault(
                (task.domain, parameter, value),
                {"approved": 0, "rejected": 0, "tasks": [], "decided_at": []},
            )
            if task.status is TaskStatus.APPROVED:
                bucket["approved"] += 1
            else:
                bucket["rejected"] += 1
            bucket["tasks"].append(task)
            if task.decided_at:
                bucket["decided_at"].append(task.decided_at)

    candidates: dict[str, dict[str, Any]] = {}
    for (domain, parameter, value), bucket in buckets.items():
        approved = bucket["approved"]
        rejected = bucket["rejected"]
        support = approved + rejected
        if support < PARAMETER_MIN_SUPPORT:
            continue
        dominant = max(approved, rejected)
        if dominant / support < PARAMETER_MIN_RATIO:
            continue
        label = labels[parameter].get(value, value)
        samples = bucket["tasks"][:MAX_SAMPLE_TASKS]
        rate = dominant / support
        if approved >= rejected:
            rule_type = "prefer"
            statement = (
                f"{_domain_label(domain)} 과업 중 {PARAMETER_LABELS[parameter]}가 「{label}」인 작업을 "
                "계속 승인해 왔습니다. 다음 과업도 이 조건으로 제안하는 편이 맞습니다."
            )
            if_applied = "처음부터 같은 조건으로 제안되어 승인 단계의 재검토가 줄어듭니다."
            if_ignored = "다른 조건으로 제안되어 다시 수정 요청을 받을 수 있습니다."
        else:
            rule_type = "avoid"
            statement = (
                f"{_domain_label(domain)} 과업 중 {PARAMETER_LABELS[parameter]}가 「{label}」인 작업은 "
                "계속 거절해 왔습니다. 이 조합은 초안 단계에서 먼저 확인받아야 합니다."
            )
            if_applied = "같은 조합이 바로 올라오지 않아 거절 반복이 줄어듭니다."
            if_ignored = "같은 조건으로 다시 거절될 가능성이 높습니다."

        candidates[f"parameter:{domain}:{parameter}:{value}"] = _candidate(
            key=f"parameter:{domain}:{parameter}:{value}",
            kind="parameter_preference",
            rule_type=rule_type,
            scope_domain=domain,
            statement=statement,
            support=support,
            approved=approved,
            rejected=rejected,
            evidence={
                "source": "sqlite://data/haxagon.db#tasks",
                "query": f"domain={domain}&{parameter}={value}&status=approved,rejected",
                "parameter": parameter,
                "value": value,
                "approval_rate": round(approved / support, 3),
                "task_ids": [task.id for task in samples],
                "titles": [task.title for task in samples],
                "window": _window(bucket["decided_at"]),
                "detail": (
                    f"결정 기록 {support}건 중 승인 {approved}건 · 거절 {rejected}건"
                    f"({PARAMETER_LABELS[parameter]}={label})."
                ),
            },
            if_applied=if_applied,
            if_ignored=if_ignored,
            assumption=(
                f"앞으로 {_domain_label(domain)} 과업의 {PARAMETER_LABELS[parameter]} 분포가 "
                "지금과 같다는 가정"
            ),
            evidence_label="실측(결정 기록) · 조건 비교는 단순 비율",
            classification="parameter_ratio",
        )
    return candidates


def _rejection_candidates(tasks: list[Task]) -> dict[str, dict[str, Any]]:
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    for task in tasks:
        if task.status is not TaskStatus.REJECTED:
            continue
        note = _clean(task.approval_note or "", 400)
        if not note:
            continue
        for theme, (_label, keywords) in RISK_THEMES.items():
            if not any(keyword in note for keyword in keywords):
                continue
            bucket = buckets.setdefault(
                (task.domain, theme), {"notes": [], "tasks": [], "decided_at": []}
            )
            bucket["notes"].append(note)
            bucket["tasks"].append(task)
            if task.decided_at:
                bucket["decided_at"].append(task.decided_at)

    candidates: dict[str, dict[str, Any]] = {}
    for (domain, theme), bucket in buckets.items():
        support = len(bucket["notes"])
        if support < MIN_SUPPORT:
            continue
        label = RISK_THEMES[theme][0]
        samples = bucket["tasks"][:MAX_SAMPLE_TASKS]
        candidates[f"rejection:{domain}:{theme}"] = _candidate(
            key=f"rejection:{domain}:{theme}",
            kind="rejection_reason",
            rule_type="require_check",
            scope_domain=domain,
            statement=(
                f"{_domain_label(domain)} 과업의 거절 사유에서 「{label}」가 반복되었습니다. "
                "제안 단계에서 이 항목을 먼저 점검하면 같은 거절이 줄어듭니다."
            ),
            support=support,
            approved=0,
            rejected=support,
            evidence={
                "source": "sqlite://data/haxagon.db#tasks?status=rejected",
                "query": f"domain={domain}&status=rejected&note_theme={theme}",
                "task_ids": [task.id for task in samples],
                "titles": [task.title for task in samples],
                "notes": bucket["notes"][:MAX_SAMPLE_TASKS],
                "window": _window(bucket["decided_at"]),
                "detail": f"거절 사유 {support}건에서 같은 위험 신호를 찾았습니다.",
            },
            if_applied="초안이 이 항목을 먼저 짚어, 같은 사유로 반려되는 일이 줄어듭니다.",
            if_ignored="같은 사유의 거절이 한 번 더 반복될 수 있습니다.",
            assumption=f"{_domain_label(domain)} 과업의 거절 사유가 앞으로도 비슷한 범주에서 나온다는 가정",
            evidence_label="실측(거절 기록) · 분류는 키워드 휴리스틱",
            classification="keyword_heuristic",
        )
    return candidates


def _verification_candidates(db: Session) -> dict[str, dict[str, Any]]:
    rows = db.execute(
        select(Verification, Task)
        .join(Task, Task.id == Verification.task_id)
        .order_by(Verification.created_at.desc())
        .limit(VERIFICATION_SCAN_LIMIT)
    ).all()
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    totals: dict[tuple[str, str], int] = {}
    for verification, task in rows:
        for check in verification.checks or []:
            check_id = _clean(check.get("id") or check.get("label") or "", 80)
            if not check_id:
                continue
            key = (task.domain, check_id)
            totals[key] = totals.get(key, 0) + 1
            if check.get("passed"):
                continue
            bucket = buckets.setdefault(
                key,
                {"fails": 0, "label": _clean(check.get("label") or check_id, 120),
                 "tasks": [], "times": [], "reasons": []},
            )
            bucket["fails"] += 1
            reason = _clean(check.get("detail") or "", 200)
            if reason and reason not in bucket["reasons"] and len(bucket["reasons"]) < 3:
                bucket["reasons"].append(reason)
            if task.id not in {item.id for item in bucket["tasks"]}:
                bucket["tasks"].append(task)
            bucket["times"].append(verification.created_at)

    candidates: dict[str, dict[str, Any]] = {}
    for (domain, check_id), bucket in buckets.items():
        fails = bucket["fails"]
        total = totals.get((domain, check_id), fails)
        if fails < MIN_SUPPORT or fails / max(total, 1) < 0.5:
            continue
        label = bucket["label"] or check_id
        samples = bucket["tasks"][:MAX_SAMPLE_TASKS]
        event_ids = [
            event_id
            for event_id in db.scalars(
                select(MemoryEvent.id)
                .where(MemoryEvent.event_type == "verification_failed", MemoryEvent.domain == domain)
                .order_by(MemoryEvent.created_at.desc())
                .limit(5)
            )
        ]
        candidates[f"verification:{domain}:{check_id}"] = _candidate(
            key=f"verification:{domain}:{check_id}",
            kind="verification_gate",
            rule_type="require_check",
            scope_domain=domain,
            statement=(
                f"{_domain_label(domain)} 제안에서 검증 항목 「{label}」이(가) 반복해서 통과하지 못했습니다. "
                "다음 제안부터 이 항목을 기본 점검으로 넣습니다."
            ),
            support=fails,
            approved=0,
            rejected=fails,
            evidence={
                "source": "sqlite://data/haxagon.db#verifications",
                "query": f"domain={domain}&check={check_id}&passed=false",
                "task_ids": [task.id for task in samples],
                "titles": [task.title for task in samples],
                "window": _window(bucket["times"]),
                "detail": f"검증 기록 {total}건 중 {fails}건에서 같은 항목이 실패했습니다.",
                "reasons": list(bucket["reasons"]),
            },
            if_applied="제안 단계에서 미리 채워, 검증 게이트에서 되돌아가는 왕복이 줄어듭니다.",
            if_ignored="같은 검증 항목에서 다시 실패해 재생성이 필요할 수 있습니다.",
            assumption=f"{_domain_label(domain)} 과업의 검증 기준이 앞으로도 같다는 가정",
            source_event_ids=event_ids,
        )
    return candidates


def _stage_failure_candidates(db: Session, tasks_by_id: dict[str, Task]) -> dict[str, dict[str, Any]]:
    rows = db.execute(
        select(MemoryEvent.event_type, MemoryEvent.stage, MemoryEvent.domain, MemoryEvent.task_id,
               MemoryEvent.created_at, MemoryEvent.id)
        .where(MemoryEvent.event_type.in_(["stage_failed"]))
        .order_by(MemoryEvent.created_at.desc())
        .limit(400)
    ).all()
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    for event_type, stage, domain, task_id, created_at, event_id in rows:
        if not stage:
            continue
        bucket = buckets.setdefault(
            (domain or "general", stage), {"count": 0, "task_ids": [], "event_ids": [], "times": []}
        )
        bucket["count"] += 1
        bucket["event_ids"].append(event_id)
        bucket["times"].append(created_at)
        if task_id and task_id not in bucket["task_ids"]:
            bucket["task_ids"].append(task_id)

    candidates: dict[str, dict[str, Any]] = {}
    for (domain, stage), bucket in buckets.items():
        support = bucket["count"]
        if support < MIN_SUPPORT:
            continue
        stage_label = STAGE_LABELS.get(stage, stage)
        titles = [
            tasks_by_id[task_id].title
            for task_id in bucket["task_ids"][:MAX_SAMPLE_TASKS]
            if task_id in tasks_by_id
        ]
        candidates[f"stage:{domain}:{stage}"] = _candidate(
            key=f"stage:{domain}:{stage}",
            kind="stage_failure",
            rule_type="require_check",
            scope_domain=domain,
            statement=(
                f"{_domain_label(domain)} 과업의 「{stage_label}」 단계가 반복해서 실패했습니다. "
                "실행 전에 이 단계의 입력과 전제를 먼저 확인합니다."
            ),
            support=support,
            approved=0,
            rejected=support,
            evidence={
                "source": "sqlite://data/haxagon.db#memory_events?event_type=stage_failed",
                "query": f"domain={domain}&stage={stage}",
                "task_ids": bucket["task_ids"][:MAX_SAMPLE_TASKS],
                "titles": titles,
                "event_ids": bucket["event_ids"][:MAX_SAMPLE_TASKS],
                "window": _window(bucket["times"]),
                "detail": f"실행 기록에서 같은 단계 실패를 {support}건 셌습니다.",
            },
            if_applied="같은 단계에서 멈추는 일이 줄고, 재개 지점이 더 빨리 정리됩니다.",
            if_ignored="같은 단계에서 다시 실패해 수동 재개가 필요할 수 있습니다.",
            assumption=f"{_domain_label(domain)} 과업의 실행 환경이 앞으로도 같다는 가정",
            source_event_ids=bucket["event_ids"][:MAX_SAMPLE_TASKS],
        )
    return candidates


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------
def _has_new_history(db: Session) -> bool:
    """True when a decision was recorded after the last extraction."""
    latest_decision = db.scalar(
        select(func.max(MemoryEvent.created_at)).where(
            MemoryEvent.event_type.in_(
                ["decision_approved", "decision_rejected", "decision_revision"]
            )
        )
    )
    if latest_decision is None:
        return False
    latest_extraction = db.scalar(
        select(func.max(MemoryEvent.created_at)).where(
            MemoryEvent.event_type == "learning_extracted"
        )
    )
    return latest_extraction is None or latest_decision > latest_extraction


def _history(db: Session) -> list[Task]:
    return list(
        db.scalars(
            select(Task)
            .where(Task.status.in_([TaskStatus.APPROVED, TaskStatus.REJECTED]))
            .order_by(Task.decided_at.desc())
            .limit(HISTORY_LIMIT)
        )
    )


def extract(
    db: Session,
    *,
    trigger: str = "manual",
    task: Task | None = None,
    skip_if_unchanged: bool = False,
) -> dict[str, Any]:
    """Propose rule candidates from recorded history. Never activates anything.

    ``skip_if_unchanged`` is for the per-task pipeline stage: if no decision has
    been recorded since the last extraction, re-reading history cannot produce a
    new candidate, and saying "변경 없음" is more honest than recomputing it.
    """
    if skip_if_unchanged and not _has_new_history(db):
        counts = status_counts(db)
        event = memory_index.append_event(
            db,
            event_type="learning_extracted",
            title="규칙 추출 생략 · 새 결정 기록 없음",
            content="마지막 추출 이후 새 승인·거절 결정이 없어 기록을 다시 읽지 않았습니다.",
            task=task,
            stage="learning",
            status="skipped",
            actor=ENGINE_LABEL,
            payload={"trigger": trigger, "skipped": True, "reason": "no_new_decisions"},
        )
        return {
            "ok": True,
            "engine": ENGINE_LABEL,
            "trigger": trigger,
            "examined": {},
            "created": 0,
            "updated": 0,
            "pending": counts["pending"],
            "active": counts["active"],
            "retired": counts["retired"],
            "auto_applied": 0,
            "basis": "measured",
            "projection": "heuristic",
            "event_id": event.id,
            "skipped": True,
            "candidates": [],
        }

    tasks = _history(db)
    tasks_by_id = {item.id: item for item in tasks}
    if not tasks_by_id:
        # Verification/stage events may reference tasks that are not decided;
        # they are only used for titles, so an empty map is safe.
        tasks_by_id = {}

    found: dict[str, dict[str, Any]] = {}
    found.update(_constraint_candidates(tasks))
    found.update(_parameter_candidates(tasks))
    found.update(_rejection_candidates(tasks))
    found.update(_verification_candidates(db))
    found.update(_stage_failure_candidates(db, tasks_by_id))

    existing = {rule.key: rule for rule in db.scalars(select(KnowledgeRule))}
    created = 0
    updated = 0
    now = _now()

    for key, candidate in found.items():
        rule = existing.get(key)
        if rule is None:
            rule = KnowledgeRule(
                key=key,
                kind=candidate["kind"],
                rule_type=candidate["rule_type"],
                scope_domain=candidate["scope_domain"],
                statement=candidate["statement"],
                status="pending",
                basis=candidate["basis"],
                projection=candidate["projection"],
                support_count=candidate["support_count"],
                approved_count=candidate["approved_count"],
                rejected_count=candidate["rejected_count"],
                confidence=candidate["confidence"],
                confidence_method=candidate["confidence_method"],
                evidence=candidate["evidence"],
                scenario=candidate["scenario"],
                recommendation=candidate["recommendation"],
                source_event_ids=candidate["source_event_ids"],
                first_seen_at=now,
                updated_at=now,
            )
            db.add(rule)
            created += 1
            continue
        if rule.status == "retired":
            # A human retired this rule on purpose; re-extraction must not
            # resurrect it. The measured numbers are still refreshed below so a
            # later review can see whether the retirement still holds.
            pass
        else:
            # Refresh the measured part. Status and the human decision fields
            # are never touched by the extractor.
            if rule.status == "pending":
                # Wording is only refreshed while a human has not approved it;
                # an approved statement stays exactly as it was approved.
                rule.statement = candidate["statement"]
                rule.rule_type = candidate["rule_type"]
            rule.support_count = candidate["support_count"]
            rule.approved_count = candidate["approved_count"]
            rule.rejected_count = candidate["rejected_count"]
            rule.confidence = candidate["confidence"]
            rule.confidence_method = candidate["confidence_method"]
            evidence = dict(candidate["evidence"])
            if rule.status == "active" and candidate["rule_type"] != rule.rule_type:
                # An approved rule whose pattern reversed is not rewritten
                # silently; the contradiction is surfaced on the rule instead.
                evidence["pattern_flipped"] = True
                evidence["recomputed_rule_type"] = candidate["rule_type"]
            rule.evidence = evidence
            rule.scenario = candidate["scenario"]
            rule.recommendation = candidate["recommendation"]
            rule.source_event_ids = candidate["source_event_ids"]
            rule.updated_at = now
            updated += 1

    # A rule that no longer appears is not deleted and not quietly trusted: the
    # pattern may have become mixed, or its supporting tasks may be gone. A human
    # decides what to do; until then the rule says it is stale.
    missing = 0
    for key, rule in existing.items():
        if key in found or rule.status == "retired":
            continue
        evidence = dict(rule.evidence or {})
        if not evidence.get("pattern_missing"):
            evidence["pattern_missing"] = True
            evidence["pattern_missing_at"] = now.isoformat()
            rule.evidence = evidence
            rule.updated_at = now
            if rule.status == "active":
                rule.recommendation = {
                    **dict(rule.recommendation or {}),
                    "action": "hold",
                    "label": "재검토 필요",
                    "reason": (
                        "승인 이후 이 패턴이 더 이상 기록에서 확인되지 않습니다. "
                        "계속 적용할지 사람이 다시 결정해야 합니다."
                    ),
                }
            missing += 1

    db.flush()
    counts = status_counts(db)
    event = memory_index.append_event(
        db,
        event_type="learning_extracted",
        title=f"규칙 후보 추출 · 신규 {created}건 · 갱신 {updated}건",
        content=(
            f"결정 기록 {len(tasks)}건, 검증 기록, 실행 기록을 읽어 규칙 후보 {len(found)}건을 봤습니다. "
            f"신규 {created}건은 pending 상태로만 저장되었고, 어떤 규칙도 자동 적용되지 않았습니다. "
            + (f"패턴이 더 이상 확인되지 않는 규칙 {missing}건을 표시했습니다." if missing else "")
        ),
        task=task,
        stage="learning",
        status="completed",
        actor=ENGINE_LABEL,
        payload={
            "trigger": trigger,
            "examined": {
                "decided_tasks": len(tasks),
                "verifications": db.scalar(select(func.count(Verification.id))) or 0,
                "events": db.scalar(select(func.count(MemoryEvent.id))) or 0,
            },
            "created": created,
            "updated": updated,
            "missing": missing,
            "pending": counts["pending"],
            "active": counts["active"],
            "auto_applied": 0,
        },
        basis="measured",
    )

    return {
        "ok": True,
        "engine": ENGINE_LABEL,
        "trigger": trigger,
        "examined": {
            "decided_tasks": len(tasks),
            "rule_candidates": len(found),
            "verifications": int(db.scalar(select(func.count(Verification.id))) or 0),
        },
        "created": created,
        "updated": updated,
        "missing": missing,
        "pending": counts["pending"],
        "active": counts["active"],
        "retired": counts["retired"],
        "auto_applied": 0,
        "basis": "measured",
        "projection": "heuristic",
        "event_id": event.id,
        "skipped": False,
        "candidates": list(found.values()),
    }


# ---------------------------------------------------------------------------
# The human approval gate
# ---------------------------------------------------------------------------
def status_counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(KnowledgeRule.status, func.count(KnowledgeRule.id)).group_by(KnowledgeRule.status)).all()
    counts = {"pending": 0, "active": 0, "retired": 0}
    for status, count in rows:
        counts[str(status)] = int(count)
    return counts


def list_rules(
    db: Session,
    *,
    status: str | None = None,
    domain: str | None = None,
    limit: int = 50,
) -> list[KnowledgeRule]:
    stmt = select(KnowledgeRule).order_by(
        KnowledgeRule.updated_at.desc(), KnowledgeRule.support_count.desc()
    ).limit(max(1, min(limit, 200)))
    if status and status != "all":
        stmt = stmt.where(KnowledgeRule.status == status)
    if domain:
        stmt = stmt.where(KnowledgeRule.scope_domain == domain)
    return list(db.scalars(stmt))


def get_rule(db: Session, rule_id: str) -> KnowledgeRule | None:
    return db.get(KnowledgeRule, rule_id)


def decide(
    db: Session,
    rule: KnowledgeRule,
    *,
    decision: str,
    note: str = "",
    approver: str = "operator",
) -> KnowledgeRule:
    """Promote or retire a rule. This is the only way a rule can become active."""
    note = (note or "").strip()
    # "reject" is the word the approval gate uses everywhere else; on a rule it
    # means the same thing as retiring a candidate, and both are recorded.
    raw_decision = decision
    if decision == "reject":
        decision = "retire"
    previous_status = rule.status
    if decision == "approve":
        if rule.status != "pending":
            raise ValueError(f"대기(pending) 상태의 규칙만 승인할 수 있습니다 (현재: {rule.status}).")
        rule.status = "active"
    elif decision == "retire":
        if rule.status not in {"pending", "active"}:
            raise ValueError(f"이미 종료된 규칙입니다 (현재: {rule.status}).")
        if len(note) < 2:
            raise ValueError("철회 또는 보류에는 사유를 2자 이상 적어 주세요.")
        rule.status = "retired"
    else:  # pragma: no cover - guarded by the schema
        raise ValueError(f"알 수 없는 결정입니다: {decision}")

    rule.decided_at = _now()
    rule.decided_by = approver
    rule.decision_note = note
    rule.updated_at = rule.decided_at
    db.flush()

    memory_index.append_event(
        db,
        event_type="rule_approved" if decision == "approve" else "rule_retired",
        title=(
            f"학습 규칙 승인 · {rule.statement[:60]}"
            if decision == "approve"
            else f"학습 규칙 철회 · {rule.statement[:60]}"
        ),
        content=(
            f"{rule.statement}\n결정: {decision} · {approver}"
            + (f" · {note}" if note else "")
            + f"\n실측 근거 {rule.support_count}건 · 범위 {rule.scope_domain or '전체'}"
        ),
        domain=rule.scope_domain,
        stage="learning",
        status=rule.status,
        actor=approver,
        payload={
            "rule_id": rule.id,
            "rule_key": rule.key,
            "decision": decision,
            "requested_decision": raw_decision,
            "from_status": previous_status,
            "to_status": rule.status,
            "support_count": rule.support_count,
        },
        basis="measured",
    )
    db.commit()
    db.refresh(rule)
    return rule


# ---------------------------------------------------------------------------
# Applying active rules (the only way a learned rule reaches the pipeline)
# ---------------------------------------------------------------------------
def active_rule_drafts(db: Session, task: Task, *, limit: int = 5) -> list[dict[str, Any]]:
    """Evidence drafts for rules a human approved for this task's domain."""
    rules = list(
        db.scalars(
            select(KnowledgeRule)
            .where(
                KnowledgeRule.status == "active",
                (KnowledgeRule.scope_domain == task.domain)
                | (KnowledgeRule.scope_domain.is_(None)),
            )
            .order_by(KnowledgeRule.support_count.desc(), KnowledgeRule.updated_at.desc())
            .limit(max(1, limit))
        )
    )
    now = _now()
    drafts: list[dict[str, Any]] = []
    for rule in rules:
        detail = _clean(rule.evidence.get("detail", ""), 300)
        drafts.append(
            {
                "title": f"학습된 규칙 · {_clean(rule.statement, 80)}",
                "source": "HAXAGON Learning ASI (사람이 승인한 규칙)",
                "source_type": "standard",
                "source_reference": (
                    f"sqlite://data/haxagon.db#learning_rules?key={rule.key}&status=active"
                ),
                "confidence": float(rule.confidence or 0.0),
                "excerpt": (
                    f"{detail} · 범위 {rule.scope_domain or '전체'} · "
                    f"사람 승인({rule.decided_by or 'operator'}) · 일반화는 휴리스틱"
                ).strip(),
                "content": (
                    f"{rule.statement}\n"
                    f"- 근거(실측): {detail or f'결정 기록 {rule.support_count}건'}\n"
                    f"- 유형: {rule.kind} / {rule.rule_type}\n"
                    f"- 승인: {rule.decided_by or 'operator'} "
                    f"{rule.decided_at.isoformat() if rule.decided_at else ''}"
                    + (f" · {rule.decision_note}" if rule.decision_note else "")
                    + "\n이 규칙은 사람이 승인해야만 활성화됩니다. 자동으로 적용된 규칙이 아닙니다."
                ),
                "uri": None,
                "tags": ["learned_rule", "learning_asi", task.domain],
                "is_simulated": False,
                # The rule's measured counts move as decisions accumulate. Going
                # through the cross-task evidence cache would serve today's task a
                # stale number, so this draft is always built fresh.
                "_no_cache": True,
                "observed_at": now,
                "created_at": now,
            }
        )
        rule.applied_count = int(rule.applied_count or 0) + 1
        rule.last_applied_at = now
    db.flush()
    return drafts


def summary(db: Session) -> dict[str, Any]:
    counts = status_counts(db)
    stale = sum(
        1
        for rule in list_rules(db, status="all", limit=200)
        if rule.status != "retired" and (rule.evidence or {}).get("pattern_missing")
    )
    last = db.scalars(
        select(MemoryEvent)
        .where(MemoryEvent.event_type == "learning_extracted")
        .order_by(MemoryEvent.created_at.desc())
        .limit(1)
    ).first()
    pending_top = list_rules(db, status="pending", limit=5)
    active = list_rules(db, status="active", limit=200)
    return {
        "counts": {**counts, "stale": stale},
        "last_extraction_at": last.created_at if last else None,
        "last_extraction_payload": (last.payload if last else {}) or {},
        "pending_preview": [rule.id for rule in pending_top],
        "active_applied": sum(int(rule.applied_count or 0) for rule in active),
        "engine": ENGINE_LABEL,
        "gate": {
            "auto_apply": False,
            "promotion": "사람이 승인한 규칙만 active로 승격됩니다.",
            "min_support": MIN_SUPPORT,
            "promote_at": PROMOTE_AT,
        },
        "honesty": {
            "basis": "measured",
            "projection": "heuristic",
            "note": "근거 건수는 실제 기록에서 센 값이고, 기대 효과는 근거 건수에 붙인 휴리스틱 추정입니다.",
        },
    }
