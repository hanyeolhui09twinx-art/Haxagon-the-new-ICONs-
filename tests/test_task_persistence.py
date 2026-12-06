"""Task state survives interruption and resumes at the last completed stage."""

from __future__ import annotations

from sqlalchemy import func, select

from backend.models import Evidence, Proposal, ScenarioAnalysis, StageName, Task, TaskStatus
from backend.schemas.task import TaskCreate
from backend.services import task_service
from backend.services.orchestrator import PersonalAgentOrchestrator


def _create(db, title="JWT 로그인 기능 추가") -> Task:
    return task_service.create_task(
        db,
        TaskCreate(
            title=title,
            description="FastAPI 서비스에 로그인과 JWT 발급을 추가한다.",
            domain="backend",
            task_type="feature",
            constraints=["외부 인증 SaaS 금지"],
            success_criteria=["잘못된 비밀번호는 401"],
            auto_run=False,
        ),
    )


def test_pipeline_stops_on_failure_without_losing_completed_stages(db, monkeypatch):
    task = _create(db)
    original = PersonalAgentOrchestrator.HANDLERS[StageName.SCENARIO_ANALYSIS.value]

    def boom(_self):
        raise RuntimeError("simulated crash before industry analysis")

    monkeypatch.setitem(PersonalAgentOrchestrator.HANDLERS, StageName.SCENARIO_ANALYSIS.value, boom)
    result = PersonalAgentOrchestrator(db, task).run()

    assert result.status is TaskStatus.FAILED
    assert result.current_stage == "scenario_analysis"
    assert "simulated crash" in (result.error or "")
    assert StageName.EVIDENCE.value in result.completed_stages
    assert StageName.PROPOSAL.value in result.completed_stages

    evidence_count = db.scalar(
        select(func.count(Evidence.id)).where(Evidence.task_id == task.id)
    )
    assert evidence_count >= 5

    monkeypatch.setitem(PersonalAgentOrchestrator.HANDLERS, StageName.SCENARIO_ANALYSIS.value, original)


def test_resume_from_a_new_session_reuses_persisted_work(db, monkeypatch):
    task = _create(db)
    original = PersonalAgentOrchestrator.HANDLERS[StageName.SCENARIO_ANALYSIS.value]
    monkeypatch.setitem(
        PersonalAgentOrchestrator.HANDLERS,
        StageName.SCENARIO_ANALYSIS.value,
        lambda _self: (_ for _ in ()).throw(RuntimeError("interrupted")),
    )
    failed = PersonalAgentOrchestrator(db, task).run()
    assert failed.status is TaskStatus.FAILED
    evidence_before = db.scalar(select(func.count(Evidence.id)).where(Evidence.task_id == task.id))
    proposals_before = db.scalar(select(func.count(Proposal.id)).where(Proposal.task_id == task.id))
    db.close()

    # Simulate a fresh process: new session, task loaded from SQLite only.
    from backend.database import SessionLocal

    fresh = SessionLocal()
    try:
        reloaded = fresh.get(Task, task.id)
        assert reloaded is not None
        assert reloaded.status is TaskStatus.FAILED

        monkeypatch.setitem(
            PersonalAgentOrchestrator.HANDLERS, StageName.SCENARIO_ANALYSIS.value, original
        )
        resumed = PersonalAgentOrchestrator(fresh, reloaded).run()

        assert resumed.status is TaskStatus.AWAITING_APPROVAL
        assert StageName.SCENARIO_ANALYSIS.value in resumed.completed_stages
        assert StageName.FINAL_VERIFICATION.value in resumed.completed_stages

        evidence_after = fresh.scalar(
            select(func.count(Evidence.id)).where(Evidence.task_id == task.id)
        )
        proposals_after = fresh.scalar(
            select(func.count(Proposal.id)).where(Proposal.task_id == task.id)
        )
        analysis_after = fresh.scalar(
            select(func.count(ScenarioAnalysis.id)).where(ScenarioAnalysis.task_id == task.id)
        )
        assert evidence_after == evidence_before, "resume must not re-collect evidence"
        assert proposals_after == proposals_before, "resume must not duplicate the proposal"
        assert analysis_after == 1
        assert resumed.run_count == 2
    finally:
        fresh.close()


def test_satisfied_stages_are_marked_in_the_log_as_resumed(db, monkeypatch):
    task = _create(db)
    original = PersonalAgentOrchestrator.HANDLERS[StageName.FUTURE_IMPACT.value]
    monkeypatch.setitem(
        PersonalAgentOrchestrator.HANDLERS,
        StageName.FUTURE_IMPACT.value,
        lambda _self: (_ for _ in ()).throw(RuntimeError("stop at impact")),
    )
    PersonalAgentOrchestrator(db, task).run()
    monkeypatch.setitem(PersonalAgentOrchestrator.HANDLERS, StageName.FUTURE_IMPACT.value, original)

    resumed = PersonalAgentOrchestrator(db, task).run()
    details = [entry.get("detail", "") for entry in resumed.stage_log]
    assert any("재사용" in detail for detail in details)


def test_revision_keeps_evidence_and_adds_a_new_proposal_version(db):
    task = _create(db)
    PersonalAgentOrchestrator(db, task).run()
    evidence_count = len(task.evidence)

    from backend.services.orchestrator import decide

    decide(db, task, decision="revision", note="대안 비교 추가", approver="operator")
    assert task.status is TaskStatus.PENDING
    assert task.needs_proposal is True
    assert task.current_stage == StageName.PROPOSAL.value

    PersonalAgentOrchestrator(db, task).run()
    assert len(task.evidence) == evidence_count
    assert len(task.proposals) == 2
    assert task.revision_count == 1
    assert task.status is TaskStatus.AWAITING_APPROVAL


def test_stats_reflect_persisted_state(client, sample_task_payload):
    before = client.get("/api/stats").json()
    assert before["total_tasks"] == 0

    client.post("/api/tasks", json=sample_task_payload)
    stats = client.get("/api/stats").json()
    assert stats["total_tasks"] == 1
    assert stats["pending_approvals"] == 1
    assert stats["generated_proposals"] == 1
    assert stats["evidence_count"] >= 5
    assert stats["analysis_count"] == 1
    assert 0 < stats["average_verification_score"] <= 1
    assert 0 <= stats["reliability_score"] <= 100
