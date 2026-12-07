"""Learning ASI: rule candidates, and the human gate that promotes them.

What these tests protect — the parts that would be dangerous if they silently
broke:
* extraction never activates anything (``auto_applied == 0``, no active rules);
* a pending candidate is inert: a new task's evidence is identical to before;
* only an explicit, attributed human decision makes a rule ``active``, and then
  every later task in scope carries it as measured evidence;
* retiring is recorded and not undone by the next extraction;
* every candidate ships the full Evidence → Scenario → Recommendation contract
  with measured/heuristic labelled separately.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from backend.models import KnowledgeRule, Task, TaskStatus, Verification
from backend.services import learning_service, memory_index

CONSTRAINT = "외부 인증 SaaS 사용 금지"
# Keys are case-folded so the same constraint written differently is one rule.
CONSTRAINT_KEY = f"constraint:backend:{CONSTRAINT.casefold()}"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _seed(
    db,
    *,
    title: str,
    approved: bool = True,
    domain: str = "backend",
    constraints: list[str] | None = None,
    note: str = "",
    minutes_ago: int = 0,
) -> Task:
    """Put one decided task in the history without running the pipeline.

    Extraction reads recorded decisions, so the tests seed exactly that record.
    """
    task = Task(
        title=title,
        description="FastAPI 서비스에 로그인과 JWT 발급을 추가한다.",
        domain=domain,
        task_type="feature",
        constraints=list(constraints if constraints is not None else [CONSTRAINT]),
        success_criteria=["잘못된 비밀번호는 401"],
        status=TaskStatus.APPROVED if approved else TaskStatus.REJECTED,
        current_stage="done",
        completed_stages=[],
        stage_log=[],
        approval_note=note or ("확인했습니다" if approved else "범위가 너무 넓습니다"),
        approved_by="한열희",
        decided_at=_now() - timedelta(minutes=minutes_ago),
    )
    db.add(task)
    db.commit()
    return task


def _create(
    client,
    *,
    title: str,
    domain: str = "backend",
    constraints: list[str] | None = None,
    description: str = "FastAPI 서비스에 로그인과 JWT 발급을 추가한다.",
) -> dict:
    response = client.post(
        "/api/tasks",
        json={
            "title": title,
            "description": description,
            "domain": domain,
            "task_type": "feature",
            "constraints": constraints if constraints is not None else [CONSTRAINT],
            "success_criteria": ["잘못된 비밀번호는 401"],
            "auto_run": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["task"]


def _decide(client, task_id: str, decision: str, note: str = "확인했습니다") -> dict:
    response = client.post(
        f"/api/tasks/{task_id}/decision",
        json={"decision": decision, "note": note, "approver": "한열희"},
    )
    assert response.status_code == 200, response.text
    return response.json()["task"]


def _approved(client, title: str, domain: str = "backend", constraints=None) -> dict:
    task = _create(client, title=title, domain=domain, constraints=constraints)
    _decide(client, task["id"], "approve")
    return task


def _rejected(client, title: str, note: str, domain: str = "backend", constraints=None) -> dict:
    task = _create(client, title=title, domain=domain, constraints=constraints)
    _decide(client, task["id"], "reject", note)
    return task


def _extract(client) -> dict:
    response = client.post("/api/learning/extract")
    assert response.status_code == 200, response.text
    return response.json()


def _rules(client, status: str = "all") -> list[dict]:
    return client.get("/api/learning/rules", params={"status": status}).json()["rules"]


def _by_key(client, key: str) -> dict:
    rules = {rule["key"]: rule for rule in _rules(client)}
    assert key in rules, sorted(rules)
    return rules[key]


def _learned_evidence(task: dict) -> list[dict]:
    return [item for item in task["evidence"] if item["title"].startswith("학습된 규칙")]


# ---------------------------------------------------------------------------
# Registration and honesty
# ---------------------------------------------------------------------------
def test_learning_stage_is_owned_by_the_learning_asi(client):
    task = _create(client, title="JWT 로그인 기능 추가")
    learning_entries = [entry for entry in task["stage_log"] if entry["stage"] == "learning"]
    assert learning_entries, "the pipeline must run the learning stage"
    assert learning_entries[-1]["asi_id"] == "learning"
    assert learning_entries[-1]["status"] == "completed"
    assert "learning" in {item["asi_id"] for item in task["asi_trace"]}
    # And it runs before the human gate, not after.
    stages = [entry["stage"] for entry in task["stage_log"]]
    assert stages.index("learning") < stages.index("approval")


def test_learning_review_page_is_served(client):
    response = client.get("/learning")
    assert response.status_code == 200
    assert "학습 ASI" in response.text
    assert "/api/learning/rules" in response.text


def test_extraction_without_history_invents_nothing(client):
    body = _extract(client)
    assert body["created"] == 0
    assert body["candidates"] == []
    assert body["auto_applied"] == 0
    assert _rules(client) == []
    assert body["basis"] == "measured"
    assert body["projection"] == "heuristic"


# ---------------------------------------------------------------------------
# Extraction produces a pending candidate, with the full contract
# ---------------------------------------------------------------------------
def test_repeated_approval_becomes_a_pending_candidate(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)

    body = _extract(client)
    assert body["created"] >= 1
    assert body["auto_applied"] == 0

    rule = _by_key(client, CONSTRAINT_KEY)
    assert rule["status"] == "pending"
    assert rule["kind"] == "constraint_preference"
    assert rule["rule_type"] == "prefer"
    assert rule["scope_domain"] == "backend"

    # Measured part.
    assert rule["basis"] == "measured"
    assert rule["evidence"]["kind"] == "measured"
    assert rule["evidence"]["support_count"] == 3
    assert rule["evidence"]["approved"] == 3
    assert rule["evidence"]["rejected"] == 0
    assert len(rule["evidence"]["task_ids"]) == 3
    assert rule["evidence"]["source"].startswith("sqlite://")

    # Heuristic part.
    assert rule["projection"] == "heuristic"
    assert rule["scenario"]["kind"] == "heuristic"
    assert rule["scenario"]["assumption"]
    assert rule["scenario"]["if_applied"]
    assert rule["scenario"]["expected_effect"]["basis"] == "heuristic"

    # Recommendation, which a human must still act on.
    assert rule["recommendation"]["action"] == "approve"
    assert rule["recommendation"]["requires_human_approval"] is True
    assert rule["recommendation"]["auto_applied"] is False
    assert rule["decided_at"] is None


def test_two_supporting_decisions_recommend_observation_instead_of_promotion(client, db):
    _seed(db, title="JWT 로그인 기능 추가 A", minutes_ago=1)
    _seed(db, title="JWT 로그인 기능 추가 B")
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)
    assert rule["support_count"] == 2
    assert rule["recommendation"]["action"] == "hold"
    assert "관찰" in rule["recommendation"]["label"]


def test_extraction_is_idempotent(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    first = _extract(client)
    second = _extract(client)

    assert first["created"] >= 1
    assert second["created"] == 0
    assert second["updated"] >= 1
    keys = [rule["key"] for rule in _rules(client)]
    assert keys.count(CONSTRAINT_KEY) == 1


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------
def test_pending_candidates_do_not_touch_new_tasks(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)

    assert not _rules(client, "active"), "extraction must never activate a rule"
    fresh = _create(client, title="OAuth 소셜 로그인 추가")
    assert _learned_evidence(fresh) == [], "a pending rule must be inert"


def test_approval_activates_the_rule_and_later_tasks_cite_it(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)

    response = client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "note": "이 제약은 계속 지킨다", "approver": "한열희"},
    )
    assert response.status_code == 200, response.text
    activated = response.json()["rule"]
    assert activated["status"] == "active"
    assert activated["decided_by"] == "한열희"
    assert activated["decision_note"] == "이 제약은 계속 지킨다"
    assert activated["decided_at"]

    fresh = _create(client, title="OAuth 소셜 로그인 추가")
    learned = _learned_evidence(fresh)
    assert len(learned) == 1
    evidence = learned[0]
    assert evidence["is_simulated"] is False
    assert evidence["source_reference"].startswith("sqlite://")
    assert CONSTRAINT in evidence["content"]
    assert "사람이 승인" in evidence["content"]
    assert "learned_rule" in evidence["tags"]

    # Citation numbering stays contiguous after the insertion.
    indices = [item["citation_index"] for item in fresh["evidence"]]
    assert indices == list(range(1, len(fresh["evidence"]) + 1))

    after = client.get(f"/api/learning/rules/{rule['id']}").json()
    assert after["applied_count"] == 1
    assert after["last_applied_at"]


def test_active_rule_is_scoped_to_its_domain(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)
    client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "note": "backend 한정", "approver": "operator"},
    )

    frontend = _create(client, title="랜딩 페이지 히어로 카피", domain="frontend", constraints=[CONSTRAINT])
    assert _learned_evidence(frontend) == []


def test_retiring_a_rule_removes_it_and_survives_re_extraction(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)
    client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "note": "승격", "approver": "operator"},
    )
    retired = client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "retire", "note": "이번 분기는 예외", "approver": "한열희"},
    )
    assert retired.status_code == 200
    assert retired.json()["rule"]["status"] == "retired"

    fresh = _create(client, title="세션 로그인 유지")
    assert _learned_evidence(fresh) == []

    _extract(client)
    still = client.get(f"/api/learning/rules/{rule['id']}").json()
    assert still["status"] == "retired", "extraction must not resurrect a retired rule"


def test_gate_rejects_wrong_state_and_missing_reason(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)

    # A pending rule needs a reason to be retired, and cannot be approved twice.
    no_reason = client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "retire", "note": "", "approver": "operator"},
    )
    assert no_reason.status_code == 422

    client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "approver": "operator"},
    )
    again = client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "approver": "operator"},
    )
    assert again.status_code == 409
    assert "pending" in again.json()["detail"]


def test_retire_requires_a_known_rule(client):
    response = client.post(
        "/api/learning/rules/rul_missing/decision",
        json={"decision": "approve", "approver": "operator"},
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# The other measured sources: rejections, verification failures, executions
# ---------------------------------------------------------------------------
def test_repeated_rejection_reasons_become_a_check_rule(client):
    _rejected(client, "관리자 대시보드 전체 개편", "범위가 너무 넓어서 이번 분기엔 어렵습니다")
    _rejected(client, "권한 관리 화면 재작성", "범위를 줄여야 합니다. 화면 전체는 무리입니다")
    _extract(client)

    rule = _by_key(client, "rejection:backend:scope")
    assert rule["kind"] == "rejection_reason"
    assert rule["rule_type"] == "require_check"
    assert rule["evidence"]["support_count"] == 2
    assert rule["evidence"]["classification"] == "keyword_heuristic"
    assert "실측" in rule["evidence"]["label"]


def test_verification_failures_become_a_precheck_rule(client, db):
    task = _create(client, title="JWT 로그인 기능 추가")
    for _ in range(2):
        db.add(
            Verification(
                task_id=task["id"],
                stage="proposal",
                verdict="warn",
                score=0.4,
                checks=[
                    {
                        "id": "tests_present",
                        "label": "테스트 근거",
                        "passed": False,
                        "weight": 1.0,
                        "detail": "테스트 코드가 없습니다",
                    }
                ],
                notes="테스트 근거 부족",
            )
        )
    db.commit()

    _extract(client)
    rule = _by_key(client, "verification:backend:tests_present")
    assert rule["kind"] == "verification_gate"
    assert rule["rule_type"] == "require_check"
    assert rule["support_count"] == 2
    assert rule["evidence"]["window"]
    assert rule["evidence"]["reasons"], "the failing check's own words are kept"
    assert "테스트 코드가 없습니다" in rule["evidence"]["reasons"]


def test_stage_failures_from_the_event_log_become_a_rule(client, db):
    for index in range(2):
        memory_index.append_event(
            db,
            event_type="stage_failed",
            title=f"생성 단계 실패 {index}",
            content="RuntimeError: 생성 실패",
            domain="automation",
            stage="proposal",
            status="failed",
        )
    db.commit()

    _extract(client)
    rule = _by_key(client, "stage:automation:proposal")
    assert rule["kind"] == "stage_failure"
    assert rule["support_count"] == 2
    assert rule["source_event_ids"]


# ---------------------------------------------------------------------------
# Summary and honesty surface
# ---------------------------------------------------------------------------
def test_summary_reports_the_gate_and_the_last_extraction(client, db):
    _seed(db, title="JWT 로그인 기능 추가", minutes_ago=1)
    _seed(db, title="세션 로그인 유지")
    _extract(client)
    body = client.get("/api/learning/summary").json()

    assert body["gate"]["auto_apply"] is False
    assert body["gate"]["promote_at"] == learning_service.PROMOTE_AT
    assert body["counts"]["pending"] >= 1
    assert body["last_extraction_at"]
    assert body["honesty"]["projection"] == "heuristic"


def test_rule_list_declares_measured_and_heuristic(client, db):
    _seed(db, title="JWT 로그인 기능 추가", minutes_ago=1)
    _seed(db, title="세션 로그인 유지")
    _extract(client)
    body = client.get("/api/learning/rules", params={"status": "all"}).json()
    assert body["honesty"]["basis"] == "measured"
    assert body["honesty"]["projection"] == "heuristic"
    for rule in body["rules"]:
        assert rule["basis"] == "measured"
        assert rule["projection"] == "heuristic"
        for key in ("evidence", "scenario", "recommendation"):
            assert rule[key], key


def test_mixed_outcomes_produce_no_rule(client, db):
    """One approval and one rejection of the same constraint is not a pattern."""
    _seed(db, title="JWT 로그인 기능 추가", minutes_ago=1)
    _seed(db, title="OAuth 소셜 로그인 추가", approved=False)
    _extract(client)
    keys = {rule["key"] for rule in _rules(client)}
    assert CONSTRAINT_KEY not in keys


def test_rule_rows_are_stored_with_the_full_contract(db, client):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    learning_service.extract(db, trigger="test")
    db.commit()

    rule = db.scalars(
        select(KnowledgeRule).where(KnowledgeRule.key == CONSTRAINT_KEY)
    ).first()
    assert rule is not None
    assert rule.status == "pending"
    assert rule.evidence["support_count"] == 3
    assert rule.scenario["kind"] == "heuristic"
    assert rule.recommendation["requires_human_approval"] is True
    assert db.scalar(select(Task).where(Task.status == "approved")) is not None


# ---------------------------------------------------------------------------
# Statistical honesty and extraction edge cases
# ---------------------------------------------------------------------------
def test_confidence_is_a_statistical_bound_not_a_guess(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)

    # 3 of 3 is not 100% certain: the reported bound is the Wilson lower bound.
    assert rule["confidence_method"] == "wilson_lower_bound_90"
    assert 0.5 < rule["confidence"] < 0.6
    assert rule["evidence"]["confidence"] == rule["confidence"]
    assert rule["evidence"]["confidence_method"] == rule["confidence_method"]


def test_parameter_preference_requires_three_decisions(client, db):
    for index in range(2):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    assert "parameter:backend:task_type:feature" not in {rule["key"] for rule in _rules(client)}

    _seed(db, title="세션 만료 처리")
    _extract(client)
    rule = _by_key(client, "parameter:backend:task_type:feature")
    assert rule["kind"] == "parameter_preference"
    assert rule["support_count"] == 3
    assert rule["evidence"]["approval_rate"] == 1.0
    assert "기능 개발" in rule["statement"]


def test_one_task_cannot_supply_two_supporting_decisions(client, db):
    _seed(db, title="JWT 로그인 기능 추가", constraints=[CONSTRAINT, CONSTRAINT.upper()])
    _extract(client)
    assert CONSTRAINT_KEY not in {rule["key"] for rule in _rules(client)}


def test_constraint_written_differently_is_one_pattern(client, db):
    _seed(db, title="JWT 로그인 기능 추가 A", constraints=["외부 인증 SaaS 사용 금지"], minutes_ago=1)
    _seed(db, title="JWT 로그인 기능 추가 B", constraints=["외부  인증 saas  사용 금지"])
    _extract(client)

    rule = _by_key(client, CONSTRAINT_KEY)
    assert rule["support_count"] == 2
    assert len([item for item in _rules(client) if item["key"] == CONSTRAINT_KEY]) == 1


def test_reject_decision_retires_a_candidate(client, db):
    _seed(db, title="JWT 로그인 기능 추가", minutes_ago=1)
    _seed(db, title="세션 로그인 유지")
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)

    response = client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "reject", "note": "이번엔 근거가 부족", "approver": "한열희"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["rule"]["status"] == "retired"


def test_undecided_tasks_are_not_history(client, db):
    task = Task(
        title="아직 결정하지 않은 과업",
        description="결정 전",
        domain="backend",
        constraints=[CONSTRAINT],
        status=TaskStatus.PENDING,
    )
    db.add(task)
    db.commit()
    _extract(client)
    assert _rules(client) == []


def test_active_rule_reaches_the_proposal_and_the_scenario_chain(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)
    client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "note": "승격", "approver": "한열희"},
    )

    task = _create(client, title="OAuth 소셜 로그인 추가")
    learned = _learned_evidence(task)
    assert len(learned) == 1
    learned_id = learned[0]["id"]
    learned_index = learned[0]["citation_index"]

    # 1) the Coding ASI cites it
    assert learned_id in task["proposals"][0]["evidence_ids"]

    # 2) the scenario analysis carries it as a source...
    analysis = task["scenario_analysis"]
    assert any(source["evidence_id"] == learned_id for source in analysis["sources"])

    # 3) ...and at least one recommendation is built on it.
    cited_by_recommendation = [
        rec for rec in analysis["recommendations"] if learned_index in rec["citation_indices"]
    ]
    assert cited_by_recommendation, "the approved rule must influence a recommendation"

    # 4) the long-term impact cites it too.
    assert any(
        learned_index in scenario["citation_indices"] for scenario in analysis["scenarios"]
    )


# ---------------------------------------------------------------------------
# The pipeline stage knows when there is nothing new to learn
# ---------------------------------------------------------------------------
def _learning_events(client, task_id: str) -> list[dict]:
    events = client.get(f"/api/memory/events?task_id={task_id}&limit=200").json()
    return [event for event in events if event["event_type"] == "learning_extracted"]


def test_pipeline_skips_extraction_without_new_decisions(client):
    task = _create(client, title="JWT 로그인 기능 추가")
    events = _learning_events(client, task["id"])
    assert events, "the learning stage must leave a record either way"
    assert events[-1]["status"] == "skipped"
    assert events[-1]["payload"]["reason"] == "no_new_decisions"


def test_pipeline_extracts_after_a_new_decision(client):
    first = _create(client, title="JWT 로그인 기능 추가")
    _decide(client, first["id"], "approve")
    second = _create(client, title="세션 로그인 유지")

    events = _learning_events(client, second["id"])
    assert events
    assert events[-1]["status"] != "skipped"
    assert "examined" in events[-1]["payload"]


def test_active_rule_evidence_is_rebuilt_with_current_counts(client, db):
    """A task must cite the rule as it is now, not a cached earlier copy."""
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)
    client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "note": "승격", "approver": "한열희"},
    )

    first_task = _create(client, title="OAuth 소셜 로그인 추가 A")
    first_evidence = _learned_evidence(first_task)[0]
    assert "3건" in first_evidence["excerpt"]

    _seed(db, title="OAuth 소셜 로그인 추가 B")
    _extract(client)  # measured counts move to 4

    second_task = _create(client, title="OAuth 소셜 로그인 추가 C")
    second_evidence = _learned_evidence(second_task)[0]
    assert "4건" in second_evidence["excerpt"]
    assert second_evidence["from_cache"] is False


def test_a_rule_whose_pattern_disappears_is_flagged_not_silently_kept(client, db):
    for index in range(3):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)
    client.post(
        f"/api/learning/rules/{rule['id']}/decision",
        json={"decision": "approve", "note": "승격", "approver": "한열희"},
    )

    # The same constraint now also appears on rejected tasks: outcomes are
    # mixed, so the extractor stops proposing it. The approved rule must not
    # keep looking healthy.
    for index in range(3):
        _seed(db, title=f"관리자 전체 개편 {index}", approved=False, minutes_ago=0)
    body = _extract(client)
    assert body["missing"] >= 1

    refreshed = client.get(f"/api/learning/rules/{rule['id']}").json()
    assert refreshed["status"] == "active"
    assert refreshed["evidence"]["pattern_missing"] is True
    assert refreshed["evidence"]["pattern_missing_at"]
    assert refreshed["recommendation"]["action"] == "hold"
    assert "재검토" in refreshed["recommendation"]["label"]

    summary = client.get("/api/learning/summary").json()
    assert summary["counts"]["stale"] >= 1


def test_a_returning_pattern_clears_the_stale_flag(client, db):
    for index in range(2):
        _seed(db, title=f"JWT 로그인 기능 추가 {index}", minutes_ago=index)
    _extract(client)
    rule = _by_key(client, CONSTRAINT_KEY)
    assert not rule["evidence"].get("pattern_missing")

    # Remove the evidence: the pattern can no longer be confirmed.
    for task in db.scalars(select(Task)):
        task.status = TaskStatus.PENDING
    db.commit()
    _extract(client)
    stale = client.get(f"/api/learning/rules/{rule['id']}").json()
    assert stale["evidence"]["pattern_missing"] is True

    for task in db.scalars(select(Task)):
        task.status = TaskStatus.APPROVED
    db.commit()
    _extract(client)
    fresh = client.get(f"/api/learning/rules/{rule['id']}").json()
    assert not fresh["evidence"].get("pattern_missing")
