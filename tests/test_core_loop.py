"""The core loop end to end, through the public API."""

from __future__ import annotations

CORE_STAGES = [
    "evidence",
    "plan",
    "proposal",
    "verification",
    "scenario_analysis",
    "future_impact",
    "final_verification",
    "approval",
]

ASI_IDS = {"coding", "verification", "industry", "future", "governance"}


def test_full_loop_reaches_human_approval(client, sample_task_payload):
    response = client.post("/api/tasks", json=sample_task_payload)
    assert response.status_code == 201
    body = response.json()
    assert body["ok"] is True

    task = body["task"]
    assert task["status"] == "awaiting_approval"
    assert task["current_stage"] == "approval"
    assert task["confidence"] > 0.5
    assert task["run_count"] == 1

    for stage in CORE_STAGES[:-1]:
        assert stage in task["completed_stages"], stage
    assert task["stage_log"][-1]["stage"] == "approval"
    assert task["stage_log"][-1]["status"] == "awaiting"

    assert len(task["evidence"]) >= 5
    assert len(task["plan_steps"]) >= 5
    assert len(task["proposals"]) == 1
    assert len(task["verifications"]) >= 2

    proposal = task["proposals"][0]
    assert proposal["artifacts"], "Coding ASI must produce a real artifact"
    assert proposal["evidence_ids"], "a proposal must cite evidence"
    assert any(len(artifact["code"]) > 100 for artifact in proposal["artifacts"])

    # Every stage records which specialized ASI owned it.
    owners = {entry["asi_id"] for entry in task["stage_log"]}
    assert ASI_IDS <= owners
    assert ASI_IDS <= {item["asi_id"] for item in task["asi_trace"]}


def test_scenario_chain_is_stored_and_traceable(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    evidence_ids = {item["id"] for item in task["evidence"]}
    analysis = task["scenario_analysis"]

    assert analysis is not None
    assert len(analysis["scenarios"]) >= 2
    assert len(analysis["recommendations"]) >= 2
    assert sum(s["probability"] for s in analysis["scenarios"]) <= 1.0001

    scenario_ids = {scenario["id"] for scenario in analysis["scenarios"]}
    for scenario in analysis["scenarios"]:
        assert scenario["evidence_ids"]
        assert set(scenario["evidence_ids"]) <= evidence_ids

    referenced = set()
    for rec in analysis["recommendations"]:
        assert rec["scenario_ids"] and rec["evidence_ids"]
        assert set(rec["scenario_ids"]) <= scenario_ids
        assert set(rec["evidence_ids"]) <= evidence_ids
        referenced.update(rec["scenario_ids"])
    assert scenario_ids <= referenced, "every scenario must feed a recommendation"


def test_future_impact_is_scored(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    impact = task["future_impact"]
    assert impact is not None
    assert 0 <= impact["overall_score"] <= 100
    assert len(impact["horizons"]) == 3
    for horizon in impact["horizons"]:
        for key in ("economic", "technical", "social", "regulatory"):
            assert 0 <= horizon[key] <= 100
    assert impact["impact_type"] in {"positive", "neutral", "negative"}


def test_approval_records_the_human_decision(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    response = client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "approve", "note": "검증 결과 확인함", "approver": "한열희"},
    )
    assert response.status_code == 200
    approved = response.json()["task"]
    assert approved["status"] == "approved"
    assert approved["current_stage"] == "done"
    assert approved["approved_by"] == "한열희"
    assert approved["approval_note"] == "검증 결과 확인함"
    assert approved["decided_at"]

    last = approved["stage_log"][-1]
    assert last["asi_id"] == "governance"
    assert last["status"] == "completed"


def test_reject_requires_a_reason(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    response = client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "reject", "note": ""},
    )
    assert response.status_code == 422


def test_reject_keeps_the_work_but_closes_the_task(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    response = client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "reject", "note": "범위가 너무 넓음"},
    )
    assert response.status_code == 200
    rejected = response.json()["task"]
    assert rejected["status"] == "rejected"
    assert rejected["proposals"], "rejection must not delete the generated work"


def test_revision_regenerates_only_the_proposal(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    evidence_count = len(task["evidence"])

    response = client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "revision", "note": "비용 비교를 더 넣어 주세요"},
    )
    assert response.status_code == 200
    revised = response.json()["task"]

    assert revised["status"] == "awaiting_approval"
    assert revised["revision_count"] == 1
    assert len(revised["proposals"]) == 2
    assert revised["proposals"][-1]["version"] == 2
    assert len(revised["evidence"]) == evidence_count, "evidence should be reused on revision"
    assert revised["scenario_analysis"] is not None


def test_cannot_run_an_approved_task(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "approve", "note": "ok"},
    )
    response = client.post(f"/api/tasks/{task['id']}/run")
    assert response.status_code == 409


def test_decision_before_approval_gate_is_rejected(client):
    task = client.post(
        "/api/tasks",
        json={"title": "빠른 메모", "auto_run": False},
    ).json()["task"]
    response = client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "approve", "note": "ok"},
    )
    assert response.status_code == 409
    assert "승인 대기" in response.json()["detail"]


def test_different_archetypes_produce_different_artifacts(client):
    auth = client.post(
        "/api/tasks",
        json={
            "title": "JWT 로그인 기능 추가",
            "description": "FastAPI 서비스에 이메일/비밀번호 로그인과 JWT 발급을 추가한다.",
            "success_criteria": ["로그인 성공 시 액세스 토큰 발급"],
            "domain": "backend",
            "auto_run": True,
        },
    ).json()["task"]
    automation = client.post(
        "/api/tasks",
        json={
            "title": "배치 파이프라인 자동화",
            "description": "매일 새벽 배치 작업을 스케줄러로 자동 실행하고 실패를 알린다.",
            "success_criteria": ["실패 시 알림이 온다"],
            "domain": "automation",
            "auto_run": True,
        },
    ).json()["task"]

    auth_paths = {artifact["path"] for artifact in auth["proposals"][0]["artifacts"]}
    auto_paths = {artifact["path"] for artifact in automation["proposals"][0]["artifacts"]}
    assert auth_paths != auto_paths
    assert any("auth" in path for path in auth_paths)
    assert any("pipeline" in path for path in auto_paths)


def test_security_task_flags_simulation_in_evidence(client):
    task = client.post(
        "/api/tasks",
        json={
            "title": "취약점 스캔과 자동 패치 파이프라인",
            "description": "취약점을 스캔하고 패치 제안까지 만드는 파이프라인을 설계한다.",
            "success_criteria": ["패치 제안이 산출물로 나온다"],
            "domain": "security",
            "task_type": "audit",
            "auto_run": True,
        },
    ).json()["task"]
    simulated = [item for item in task["evidence"] if item["is_simulated"]]
    real = [item for item in task["evidence"] if not item["is_simulated"]]
    assert simulated, "built-in knowledge must be labelled as heuristic"
    assert real, "the task spec and runtime facts must be marked real"
