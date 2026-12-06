"""The offline engine is deterministic, honest about its sources, and complete."""

from __future__ import annotations

from backend.config import settings
from backend.schemas.scenario_analysis import ScenarioAnalysisRequest
from backend.schemas.task import TaskCreate
from backend.services import future_impact_service as engine
from backend.services import task_service
from backend.services.llm_provider import llm_provider


def _task(db, **overrides):
    payload = {
        "title": "JWT 로그인 기능 추가",
        "description": "FastAPI 서비스에 로그인과 JWT 발급을 추가한다.",
        "domain": "backend",
        "task_type": "feature",
        "constraints": ["외부 인증 SaaS 금지"],
        "success_criteria": ["잘못된 비밀번호는 401"],
        "auto_run": False,
    }
    payload.update(overrides)
    return task_service.create_task(db, TaskCreate(**payload))


def test_llm_is_disabled_by_default():
    assert settings.llm_enabled is False
    assert llm_provider.enabled is False


def test_evidence_separates_real_inputs_from_heuristics(db):
    task = _task(db)
    drafts = engine.collect_evidence(task)
    real = [item for item in drafts if not item["is_simulated"]]
    simulated = [item for item in drafts if item["is_simulated"]]
    assert real, "task spec, constraints and environment must be real"
    assert simulated, "knowledge pack must be labelled as heuristic"
    assert all(item["confidence"] <= 1.0 for item in drafts)
    assert any("오프라인" in item["content"] or "휴리스틱" in item["content"] for item in simulated)


def test_evidence_is_deterministic(db):
    task = _task(db)
    first = engine.collect_evidence(task)
    second = engine.collect_evidence(task)
    assert [item["title"] for item in first] == [item["title"] for item in second]
    assert [item["confidence"] for item in first] == [item["confidence"] for item in second]


def test_plan_cites_real_evidence_ids(db):
    task = _task(db)
    drafts = engine.collect_evidence(task)
    from backend.models import Evidence

    evidence = []
    for draft in drafts:
        row = Evidence(task_id=task.id, **{k: v for k, v in draft.items() if k != "created_at"})
        db.add(row)
        evidence.append(row)
    db.commit()

    plan = engine.build_plan(task, evidence)
    assert len(plan) >= 5
    known = {item.id for item in evidence}
    for step in plan:
        assert step["evidence_ids"]
        assert set(step["evidence_ids"]) <= known


def test_proposal_passes_its_own_verification(db, monkeypatch):
    task = _task(db)
    from backend.models import Evidence

    evidence = []
    for draft in engine.collect_evidence(task):
        row = Evidence(task_id=task.id, **{k: v for k, v in draft.items() if k != "created_at"})
        db.add(row)
        evidence.append(row)
    db.commit()

    plan = engine.build_plan(task, evidence)
    proposal = engine.generate_proposal(task, plan, evidence)
    result = engine.verify_proposal(task, proposal, plan, evidence)
    assert result["verdict"] == "pass"
    assert result["score"] >= 0.8
    assert all("weight" in check for check in result["checks"])


def test_generated_analysis_passes_the_strict_contract(db):
    task = _task(db)
    from backend.models import Evidence

    evidence = []
    for draft in engine.collect_evidence(task):
        row = Evidence(task_id=task.id, **{k: v for k, v in draft.items() if k != "created_at"})
        db.add(row)
        evidence.append(row)
    db.commit()

    payload = engine.build_analysis_request(task, evidence, {"title": task.title, "summary": ""})
    validated = ScenarioAnalysisRequest(**payload)
    assert len(validated.scenarios) >= 2
    assert sum(s.probability for s in validated.scenarios) <= 1.0001
    assert all(s.evidence_ids for s in validated.scenarios)
    assert all(r.scenario_ids for r in validated.recommendations)


def test_impact_scores_are_bounded(db):
    task = _task(db)
    payload = {
        "scenarios": [
            {"scenario_id": "a", "probability": 0.5, "impact_type": "positive"},
            {"scenario_id": "b", "probability": 0.5, "impact_type": "negative"},
        ]
    }
    from backend.models import Evidence

    evidence = [
        Evidence(
            task_id=task.id,
            title="근거",
            source="test",
            confidence=0.7,
            content="x",
            excerpt="x",
            is_simulated=False,
        )
    ]
    db.add_all(evidence)
    db.commit()

    impact = engine.build_future_impact(task, evidence, payload)
    for key in ("economic_score", "technical_score", "social_score", "regulatory_score"):
        assert 0 <= impact[key] <= 100
    assert impact["overall_score"] == round(
        impact["economic_score"] * 0.35
        + impact["technical_score"] * 0.3
        + impact["social_score"] * 0.2
        + impact["regulatory_score"] * 0.15,
        1,
    )
    assert "휴리스틱" in impact["narrative"]


def test_archetype_detection_handles_korean_and_english(db):
    korean = _task(db, title="로그인 인증 토큰 발급", description="JWT 세션")
    english = _task(db, title="Vulnerability scan and patch", description="security audit")
    assert "auth" in engine.archetypes_for(korean)
    assert "security" in engine.archetypes_for(english)
