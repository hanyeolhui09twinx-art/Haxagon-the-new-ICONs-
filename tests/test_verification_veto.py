"""One failed criterion must not be outvoted by a weighted average (P0-2).

The bug: ``verify_proposal``/``verify_final`` computed ``score = passed_weight /
total_weight`` and returned ``pass`` whenever the score crossed a threshold. A
criterion could fail outright and the artifact still passed — the failure lived
only in a note string. In the reproduction, ``human_gate`` failed (weight 0.5)
and the verdict was still ``pass`` with ``score=0.944``.

The fix gives every criterion a severity. A failed ``blocking`` criterion makes
the verdict ``fail`` regardless of the score; an ``advisory`` failure makes it
``warn`` — never ``pass``. The weighted score stays as a display number.
"""

from __future__ import annotations

from types import SimpleNamespace

from backend.models import Task
from backend.services import future_impact_service as engine


def _task(**overrides) -> Task:
    values = {
        "title": "JWT 로그인 기능 추가",
        "description": "이메일/비밀번호 로그인과 토큰 발급을 추가한다.",
        "domain": "backend",
        "task_type": "feature",
        "priority": "high",
        "constraints": [],
        "success_criteria": ["로그인 성공 시 액세스 토큰 발급"],
    }
    values.update(overrides)
    return Task(**values)


def _evidence() -> list:
    return [SimpleNamespace(id="evi_1"), SimpleNamespace(id="evi_2")]


def _proposal(**overrides) -> dict:
    values = {
        "title": "제안",
        "summary": "요약",
        "approach": "접근",
        "artifacts": [{"path": "app/auth.py", "code": "def login():\n    return 'token'\n" * 6}],
        "risks": ["토큰 저장 위치", "만료 처리"],
        "evidence_ids": ["evi_1", "evi_2"],
    }
    values.update(overrides)
    return values


def _plan() -> list[dict]:
    return [{"title": f"단계 {index}"} for index in range(1, 6)]


def _check(result: dict, check_id: str) -> dict:
    return next(item for item in result["checks"] if item["id"] == check_id)


def test_all_passing_checks_are_a_pass():
    result = engine.verify_proposal(_task(), _proposal(), _plan(), _evidence())
    assert result["verdict"] == "pass"
    assert result["score"] == 1.0


def test_an_advisory_failure_is_a_warn_even_with_a_high_score():
    proposal = _proposal(risks=[])  # risks_documented (advisory) fails
    result = engine.verify_proposal(_task(), proposal, _plan(), _evidence())

    assert result["score"] >= 0.8, "the weighted average alone would have called this a pass"
    assert result["verdict"] == "warn"
    assert _check(result, "risks_documented")["severity"] == "advisory"
    assert _check(result, "risks_documented")["passed"] is False


def test_a_blocking_failure_fails_even_with_a_high_score():
    proposal = _proposal(artifacts=[{"path": "app/auth.py", "code": ""}])  # placeholder only
    result = engine.verify_proposal(_task(), proposal, _plan(), _evidence())

    assert result["score"] >= 0.8, "the weighted average alone would have called this a pass"
    assert result["verdict"] == "fail"
    assert _check(result, "no_placeholder_only")["severity"] == "blocking"
    assert _check(result, "no_placeholder_only")["passed"] is False


def test_every_new_check_carries_a_severity():
    proposal = engine.verify_proposal(_task(), _proposal(), _plan(), _evidence())
    for check in proposal["checks"]:
        assert check["severity"] in {"blocking", "advisory"}, check

    scenarios = [SimpleNamespace(id="scn_1", evidence_ids=["evi_1"], probability=0.5)]
    recommendations = [SimpleNamespace(scenario_ids=["scn_1"], evidence_ids=["evi_1"])]
    analysis = SimpleNamespace(scenarios=scenarios, recommendations=recommendations)
    final = engine.verify_final(_task(), analysis, object(), _evidence())
    for check in final["checks"]:
        assert check["severity"] in {"blocking", "advisory"}, check


def test_final_verification_no_longer_checks_for_a_state_it_runs_before():
    """``human_gate`` was unsatisfiable: final verification runs pre-approval."""
    scenarios = [SimpleNamespace(id="scn_1", evidence_ids=["evi_1"], probability=0.5)]
    recommendations = [SimpleNamespace(scenario_ids=["scn_1"], evidence_ids=["evi_1"])]
    analysis = SimpleNamespace(scenarios=scenarios, recommendations=recommendations)

    result = engine.verify_final(_task(), analysis, object(), _evidence())

    ids = {check["id"] for check in result["checks"]}
    assert "human_gate" not in ids
    assert result["verdict"] == "pass"


def test_final_verification_vetoes_a_broken_evidence_chain():
    scenarios = [SimpleNamespace(id="scn_1", evidence_ids=["evi_missing"], probability=0.5)]
    recommendations = [SimpleNamespace(scenario_ids=["scn_1"], evidence_ids=["evi_1"])]
    analysis = SimpleNamespace(scenarios=scenarios, recommendations=recommendations)

    result = engine.verify_final(_task(), analysis, object(), _evidence())

    assert _check(result, "scenario_evidence_integrity")["passed"] is False
    assert result["verdict"] == "fail"


def test_final_verification_advisory_failure_is_a_warn():
    scenarios = [
        SimpleNamespace(id="scn_1", evidence_ids=["evi_1"], probability=0.9),
        SimpleNamespace(id="scn_2", evidence_ids=["evi_1"], probability=0.9),
    ]
    recommendations = [
        SimpleNamespace(scenario_ids=["scn_1", "scn_2"], evidence_ids=["evi_1"])
    ]
    analysis = SimpleNamespace(scenarios=scenarios, recommendations=recommendations)

    result = engine.verify_final(_task(), analysis, object(), _evidence())

    assert _check(result, "probability_bounded")["passed"] is False
    assert result["verdict"] == "warn"


def test_the_pipeline_stops_before_approval_when_a_criterion_fails(client, monkeypatch):
    """A veto has to stop the run, not decorate a note string."""

    original = engine.verify_proposal

    def veto(task, payload, plan, evidence):
        result = original(task, payload, plan, evidence)
        result["checks"].append(
            {
                "id": "must_pass",
                "label": "필수 항목",
                "passed": False,
                "weight": 0.1,
                "detail": "일부러 실패시킨 항목",
                "severity": "blocking",
            }
        )
        result["verdict"] = "fail"
        return result

    monkeypatch.setattr(engine, "verify_proposal", veto)

    response = client.post(
        "/api/tasks",
        json={
            "title": "JWT 로그인 기능 추가",
            "description": "이메일/비밀번호 로그인과 토큰 발급을 추가한다.",
            "success_criteria": ["로그인 성공 시 액세스 토큰 발급"],
            "auto_run": True,
        },
    )
    assert response.status_code == 201
    task = response.json()["task"]
    assert task["status"] == "failed"
    assert task["current_stage"] == "verification"
    assert "검증" in (task["error"] or "")
    assert task["status"] != "awaiting_approval"
