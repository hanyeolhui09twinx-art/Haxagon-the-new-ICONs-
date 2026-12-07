"""The Personal AI Agent orchestrator.

A task enters here and is routed through specialized ASI modules:

    evidence/verification  -> Verification ASI
    plan/proposal          -> Coding ASI
    scenario_analysis      -> Industry Intelligence ASI
    future_impact          -> Future Impact ASI
    approval               -> Governance ASI

The orchestrator owns persistence and ordering. Each module owns exactly one
kind of judgement. A module cannot mark its own work as verified, and no stage
may be skipped because a later stage looks convincing.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Evidence,
    FutureImpact,
    PlanStep,
    Proposal,
    ScenarioAnalysis,
    StageName,
    Task,
    TaskStatus,
    Verification,
)
from ..schemas.scenario_analysis import ScenarioAnalysisRequest
from ..services import future_impact_service as engine
from ..services import learning_service, memory_index
from ..services.analysis_service import store_analysis
from ..services.asi_registry import module_for_stage, stage_owner
from ..services import evidence_cache_service
from ..services.llm_provider import llm_provider
from ..services.memory_service import memory_evidence_draft
from ..services.task_service import record_stage, set_stage

WORK_STAGES: tuple[str, ...] = (
    StageName.EVIDENCE.value,
    StageName.PLAN.value,
    StageName.PROPOSAL.value,
    StageName.VERIFICATION.value,
    StageName.SCENARIO_ANALYSIS.value,
    StageName.FUTURE_IMPACT.value,
    StageName.FINAL_VERIFICATION.value,
    StageName.LEARNING.value,
)


class GateBlocked(RuntimeError):
    """A verification gate stopped the pipeline before approval."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class PersonalAgentOrchestrator:
    def __init__(self, db: Session, task: Task) -> None:
        self.db = db
        self.task = task

    # ------------------------------------------------------------------
    # Lookups (fresh from DB, never stale relationship caches)
    # ------------------------------------------------------------------
    def _evidence(self) -> list[Evidence]:
        return list(
            self.db.scalars(
                select(Evidence).where(Evidence.task_id == self.task.id).order_by(Evidence.created_at)
            )
        )

    def _latest_proposal(self) -> Proposal | None:
        return self.db.scalars(
            select(Proposal)
            .where(Proposal.task_id == self.task.id)
            .order_by(Proposal.created_at.desc(), Proposal.version.desc())
            .limit(1)
        ).first()

    def _latest_analysis(self) -> ScenarioAnalysis | None:
        return self.db.scalars(
            select(ScenarioAnalysis)
            .where(ScenarioAnalysis.task_id == self.task.id)
            .order_by(ScenarioAnalysis.created_at.desc())
            .limit(1)
        ).first()

    def _latest_impact(self) -> FutureImpact | None:
        return self.db.scalars(
            select(FutureImpact)
            .where(FutureImpact.task_id == self.task.id)
            .order_by(FutureImpact.created_at.desc())
            .limit(1)
        ).first()

    def _verification_for(self, stage: str, proposal_id: str | None = None) -> Verification | None:
        stmt = select(Verification).where(
            Verification.task_id == self.task.id, Verification.stage == stage
        )
        if proposal_id:
            stmt = stmt.where(Verification.proposal_id == proposal_id)
        return self.db.scalars(stmt.order_by(Verification.created_at.desc()).limit(1)).first()

    # ------------------------------------------------------------------
    # Satisfaction checks (what makes resume idempotent)
    # ------------------------------------------------------------------
    def _satisfied(self, stage: str) -> bool:
        if stage == StageName.EVIDENCE.value:
            return len(self._evidence()) >= 2
        if stage == StageName.PLAN.value:
            count = self.db.scalar(
                select(PlanStep.id).where(PlanStep.task_id == self.task.id).limit(1)
            )
            return count is not None
        if stage == StageName.PROPOSAL.value:
            proposal = self._latest_proposal()
            return proposal is not None and not self.task.needs_proposal
        if stage == StageName.VERIFICATION.value:
            proposal = self._latest_proposal()
            if not proposal:
                return False
            record = self._verification_for("proposal", proposal.id)
            return record is not None and record.verdict != "fail"
        if stage == StageName.SCENARIO_ANALYSIS.value:
            analysis = self._latest_analysis()
            proposal = self._latest_proposal()
            if not analysis:
                return False
            return proposal is None or analysis.created_at >= proposal.created_at
        if stage == StageName.FUTURE_IMPACT.value:
            impact = self._latest_impact()
            analysis = self._latest_analysis()
            if not impact:
                return False
            return analysis is None or impact.created_at >= analysis.created_at
        if stage == StageName.FINAL_VERIFICATION.value:
            analysis = self._latest_analysis()
            if not analysis:
                return False
            record = self._verification_for("final")
            return record is not None and record.created_at >= analysis.created_at and record.verdict != "fail"
        if stage == StageName.LEARNING.value:
            # Extraction is deterministic and cheap, but re-reading the same
            # history on every resume would only duplicate work: one completed
            # pass per task is enough.
            return any(
                entry.get("stage") == StageName.LEARNING.value
                and entry.get("status") == "completed"
                for entry in (self.task.stage_log or [])
            )
        return False

    # ------------------------------------------------------------------
    # Stage execution
    # ------------------------------------------------------------------
    def _stage_evidence(self) -> str:
        drafts = engine.collect_evidence(self.task)
        memory = memory_evidence_draft(self.db, self.task)
        if memory is not None:
            drafts.insert(1, memory)
        # Only rules a human approved reach this point. Pending candidates are
        # inert on purpose, so a new rule can never change today's task silently.
        learned = learning_service.active_rule_drafts(self.db, self.task)
        if learned:
            drafts[1:1] = learned
        now = _now()
        # One timestamp for the whole set: evidence rows are read back ordered by
        # ``created_at``, so mixing per-draft timestamps would reorder the list
        # and break the citation numbering the UI shows.
        for draft in drafts:
            draft["created_at"] = now
        hits = 0
        for index, draft in enumerate(drafts, start=1):
            if draft.pop("_no_cache", False):
                payload, hit = dict(draft), False
            else:
                payload, hit = evidence_cache_service.get_or_store(self.db, draft)
            payload.pop("created_at", None)
            hits += int(hit)
            payload["citation_index"] = index
            payload.setdefault("observed_at", draft.get("observed_at", now))
            self.db.add(
                Evidence(
                    task_id=self.task.id,
                    created_at=now,
                    from_cache=hit,
                    **payload,
                )
            )
        self.db.commit()
        real = sum(1 for item in drafts if not item.get("is_simulated"))
        memory_note = " · 과업 메모리 재사용" if memory is not None else ""
        learned_note = f" · 학습 규칙 {len(learned)}건 적용" if learned else ""
        memory_index.append_event(
            self.db,
            event_type="evidence_collected",
            title=f"근거 {len(drafts)}건 수집 (실측 {real} · 휴리스틱 {len(drafts) - real})",
            content="\n".join(
                f"[{index}] {draft['title']} — {draft.get('excerpt', '')[:160]}"
                for index, draft in enumerate(drafts, start=1)
            ),
            task=self.task,
            stage=StageName.EVIDENCE.value,
            status="completed",
            payload={
                "titles": [draft["title"] for draft in drafts],
                "measured": real,
                "heuristic": len(drafts) - real,
                "cache_hits": hits,
                "task_memory": memory is not None,
                "learned_rules": len(learned),
            },
        )
        self.db.commit()
        return (
            f"{len(drafts)}건 수집 · 실측 {real}건 / 내장 휴리스틱 {len(drafts) - real}건"
            f" · 캐시 재사용 {hits}건{memory_note}{learned_note}"
        )

    def _stage_plan(self) -> str:
        steps = engine.build_plan(self.task, self._evidence())
        for step in steps:
            self.db.add(PlanStep(task_id=self.task.id, **step))
        self.db.commit()
        return f"{len(steps)}단계 계획을 저장했습니다."

    def _stage_proposal(self) -> str:
        evidence = self._evidence()
        plan = [
            {"title": step.title, "detail": step.detail}
            for step in self.db.scalars(
                select(PlanStep).where(PlanStep.task_id == self.task.id).order_by(PlanStep.order_index)
            )
        ]
        payload = engine.generate_proposal(self.task, plan, evidence)
        version = (self._latest_proposal().version if self._latest_proposal() else 0) + 1

        if llm_provider.enabled:
            enriched = llm_provider.enrich_summary(
                "proposal",
                f"Task: {self.task.title}\nDescription: {self.task.description}\n"
                f"Plan: {plan}\nEvidence: {[e.title for e in evidence]}",
            )
            if enriched:
                payload["summary"] = f"{payload['summary']}\n\n{enriched}"
                payload["engine"] = "hybrid"
                payload["model"] = llm_provider.model
                self.task.engine = "hybrid"

        proposal = Proposal(
            task_id=self.task.id,
            version=version,
            created_at=_now(),
            **payload,
        )
        self.db.add(proposal)
        self.task.needs_proposal = False
        memory_index.append_event(
            self.db,
            event_type="proposal_generated",
            title=f"제안 v{version} · {proposal.title}",
            content="\n".join(
                [
                    f"요약: {proposal.summary}",
                    f"접근: {proposal.approach}",
                    "산출물: " + ", ".join(str(item.get("path", "")) for item in payload["artifacts"]),
                    "위험: " + (" / ".join(str(item) for item in payload["risks"]) or "없음"),
                ]
            ),
            task=self.task,
            stage=StageName.PROPOSAL.value,
            status="completed",
            payload={"proposal_id": proposal.id, "version": version, "engine": proposal.engine},
        )
        self.db.commit()
        return (
            f"{version}번째 제안 생성 · 산출물 {len(payload['artifacts'])}개 · "
            f"근거 {len(payload['evidence_ids'])}건 인용"
        )

    def _stage_verification(self) -> str:
        proposal = self._latest_proposal()
        if proposal is None:
            raise RuntimeError("검증할 제안이 없습니다.")
        evidence = self._evidence()
        plan = [{"title": step.title} for step in self.task.plan_steps]
        payload = {
            "title": proposal.title,
            "summary": proposal.summary,
            "approach": proposal.approach,
            "artifacts": proposal.artifacts,
            "risks": proposal.risks,
            "evidence_ids": proposal.evidence_ids,
        }
        result = engine.verify_proposal(self.task, payload, plan, evidence)
        record = Verification(
            task_id=self.task.id,
            proposal_id=proposal.id,
            stage="proposal",
            verdict=result["verdict"],
            score=result["score"],
            checks=result["checks"],
            notes=result["notes"],
            created_at=_now(),
        )
        self.db.add(record)
        self._log_verification(record, result)
        self.db.commit()
        if result["verdict"] == "fail":
            self.task.status = TaskStatus.FAILED
            self.task.error = f"생성 검증 실패: {result['notes']}"
            self.db.commit()
            raise GateBlocked(self.task.error)
        return f"검증 {result['verdict']} · 점수 {result['score']:.2f} · {result['notes']}"

    def _stage_scenario_analysis(self) -> str:
        evidence = self._evidence()
        proposal = self._latest_proposal()
        payload = engine.build_analysis_request(
            self.task,
            evidence,
            {
                "title": proposal.title if proposal else self.task.title,
                "summary": proposal.summary if proposal else "",
            },
        )

        # Strict contract — this line is the gate between generation and analysis.
        validated = ScenarioAnalysisRequest(**payload)

        summary_text = validated.analysis_summary or ""
        engine_label = "local"
        if llm_provider.enabled:
            enriched = llm_provider.enrich_summary("scenario_analysis", summary_text)
            if enriched:
                summary_text = f"{summary_text}\n\n{enriched}"
                engine_label = "hybrid"

        analysis = store_analysis(
            self.db,
            self.task,
            validated,
            evidence,
            engine_label=engine_label,
            summary_text=summary_text,
        )
        return (
            f"시나리오 {len(validated.scenarios)}개 · 추천 {len(validated.recommendations)}개 · "
            f"확신도 {analysis.confidence:.2f} (근거→시나리오→추천 사슬 검증 통과)"
        )

    def _stage_future_impact(self) -> str:
        evidence = self._evidence()
        analysis = self._latest_analysis()
        if analysis is None:
            raise RuntimeError("장기 영향 분석에 필요한 시나리오 분석이 없습니다.")
        payload = {
            "scenarios": [
                {
                    "scenario_id": scenario.id,
                    "probability": scenario.probability,
                    "impact_type": scenario.impact_type,
                }
                for scenario in analysis.scenarios
            ]
        }
        impact = engine.build_future_impact(self.task, evidence, payload)
        self.db.add(
            FutureImpact(
                task_id=self.task.id,
                analysis_id=analysis.id,
                created_at=_now(),
                **impact,
            )
        )
        self.db.commit()
        return (
            f"종합 영향 {impact['overall_score']}/100 ({impact['impact_type']}) · "
            "1·3·5년 지평 산정"
        )

    def _log_verification(self, record: Verification, result: dict) -> None:
        """Keep the verification detail in the append-only log, not just the row."""
        verdict = result["verdict"]
        failed = [
            f"{check.get('label') or check.get('id')}: {check.get('detail', '')}"
            for check in result.get("checks", [])
            if not check.get("passed")
        ]
        memory_index.append_event(
            self.db,
            event_type=f"verification_{verdict}",
            title=f"검증 {verdict} · {record.stage} · 점수 {record.score:.2f}",
            content="\n".join(
                [f"검증 노트: {record.notes}"]
                + (["통과하지 못한 항목:", *failed] if failed else ["통과하지 못한 항목: 없음"])
            ),
            task=self.task,
            stage=StageName.FINAL_VERIFICATION.value if record.stage == "final" else StageName.VERIFICATION.value,
            status=verdict,
            payload={
                "verification_id": record.id,
                "stage": record.stage,
                "score": record.score,
                "verdict": verdict,
                "failed_checks": [check.get("id") for check in result.get("checks", []) if not check.get("passed")],
            },
        )

    def _stage_final_verification(self) -> str:
        analysis = self._latest_analysis()
        impact = self._latest_impact()
        evidence = self._evidence()
        result = engine.verify_final(self.task, analysis, impact, evidence)
        record = Verification(
            task_id=self.task.id,
            proposal_id=None,
            stage="final",
            verdict=result["verdict"],
            score=result["score"],
            checks=result["checks"],
            notes=result["notes"],
            created_at=_now(),
        )
        self.db.add(record)
        self._log_verification(record, result)
        self.db.commit()
        if result["verdict"] == "fail":
            self.task.status = TaskStatus.FAILED
            self.task.error = f"최종 검증 실패: {result['notes']}"
            self.db.commit()
            raise GateBlocked(self.task.error)
        return f"최종 검증 {result['verdict']} · 점수 {result['score']:.2f}"

    def _stage_learning(self) -> str:
        """Learning ASI: propose rule candidates. Never activate them."""
        result = learning_service.extract(
            self.db, trigger="pipeline", task=self.task, skip_if_unchanged=True
        )
        self.db.commit()
        if result.get("skipped"):
            return (
                f"새 결정 기록이 없어 추출을 생략했습니다 · 대기 {result['pending']}건 · "
                f"활성 {result['active']}건(자동 적용 없음)"
            )
        return (
            f"규칙 후보 {result['created']}건 신규 · {result['updated']}건 갱신 · "
            f"대기 {result['pending']}건 · 활성 {result['active']}건 "
            "(사람이 승인하기 전에는 어떤 규칙도 적용되지 않습니다)"
        )

    # ------------------------------------------------------------------
    # Run loop
    # ------------------------------------------------------------------
    HANDLERS = {
        StageName.EVIDENCE.value: _stage_evidence,
        StageName.PLAN.value: _stage_plan,
        StageName.PROPOSAL.value: _stage_proposal,
        StageName.VERIFICATION.value: _stage_verification,
        StageName.SCENARIO_ANALYSIS.value: _stage_scenario_analysis,
        StageName.FUTURE_IMPACT.value: _stage_future_impact,
        StageName.FINAL_VERIFICATION.value: _stage_final_verification,
        StageName.LEARNING.value: _stage_learning,
    }

    def _mark_skipped(self, stage: str) -> None:
        log = list(self.task.stage_log or [])
        last = log[-1] if log else None
        if last and last.get("stage") == stage and str(last.get("detail", "")).startswith("이미 저장된"):
            return
        record_stage(
            self.db,
            self.task,
            stage,
            detail="이미 저장된 결과를 재사용했습니다 (재개).",
            duration_ms=0,
        )
        self.db.commit()

    def _execute(self, stage: str) -> None:
        module = module_for_stage(stage)
        self._active_stage = stage
        set_stage(self.db, self.task, stage)
        self.db.commit()
        started = time.perf_counter()
        detail = self.HANDLERS[stage](self)
        elapsed = int((time.perf_counter() - started) * 1000)
        record_stage(self.db, self.task, stage, detail=detail, duration_ms=elapsed)
        self.db.commit()
        self.task.updated_at = _now()
        self.db.commit()
        _ = module  # ownership is recorded inside record_stage

    def _await_approval(self) -> None:
        self.task.status = TaskStatus.AWAITING_APPROVAL
        self.task.current_stage = StageName.APPROVAL.value
        proposal = self._latest_proposal()
        proposal_verification = (
            self._verification_for("proposal", proposal.id) if proposal else None
        )
        final_verification = self._verification_for("final")
        self.task.confidence = engine.overall_confidence(
            self._evidence(),
            {"score": proposal_verification.score if proposal_verification else 0.0},
            {"score": final_verification.score if final_verification else 0.0},
        )
        record_stage(
            self.db,
            self.task,
            StageName.APPROVAL.value,
            status="awaiting",
            detail="모든 특화 ASI의 결과가 준비되었습니다. 사람의 승인을 기다립니다.",
            duration_ms=0,
        )
        self.db.commit()

    def run(self) -> Task:
        if self.task.status in {TaskStatus.APPROVED, TaskStatus.REJECTED}:
            return self.task
        if self.task.status == TaskStatus.AWAITING_APPROVAL:
            return self.task

        self.task.status = TaskStatus.RUNNING
        self.task.error = None
        self.task.run_count = int(self.task.run_count or 0) + 1
        self.db.commit()

        try:
            for stage in WORK_STAGES:
                if self.task.status == TaskStatus.FAILED:
                    break
                if self._satisfied(stage):
                    self._mark_skipped(stage)
                    continue
                self._execute(stage)
            if self.task.status == TaskStatus.RUNNING:
                self._await_approval()
        except GateBlocked:
            # Verification ASI refused to let the pipeline reach the human gate.
            self.db.rollback()
            self.task.status = TaskStatus.FAILED
            if not self.task.error:
                self.task.error = "검증 게이트에서 중단되었습니다."
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 - persisted for the operator
            self.db.rollback()
            failed_stage = getattr(self, "_active_stage", self.task.current_stage)
            from ..services.task_service import record_failure

            self.task.current_stage = failed_stage
            record_failure(self.db, self.task, failed_stage, exc)

        self.db.refresh(self.task)
        return self.task


# ---------------------------------------------------------------------------
# Decision gate (Governance ASI)
# ---------------------------------------------------------------------------
def decide(
    db: Session,
    task: Task,
    *,
    decision: str,
    note: str = "",
    approver: str = "operator",
) -> Task:
    if task.status != TaskStatus.AWAITING_APPROVAL:
        raise ValueError(
            f"승인 대기 상태가 아닙니다 (현재: {task.status.value}). 파이프라인을 먼저 실행하세요."
        )

    now = _now()
    if decision == "approve":
        task.status = TaskStatus.APPROVED
        task.current_stage = StageName.DONE.value
        task.approved_by = approver
        task.approval_note = note
        task.decided_at = now
        record_stage(
            db,
            task,
            StageName.APPROVAL.value,
            status="completed",
            detail=f"승인됨 · {approver}" + (f" · {note}" if note else ""),
            duration_ms=0,
        )
    elif decision == "reject":
        task.status = TaskStatus.REJECTED
        task.approved_by = approver
        task.approval_note = note
        task.decided_at = now
        record_stage(
            db,
            task,
            StageName.APPROVAL.value,
            status="rejected",
            detail=f"거절됨 · {approver} · {note}",
            duration_ms=0,
        )
    elif decision == "revision":
        task.status = TaskStatus.PENDING
        task.current_stage = StageName.PROPOSAL.value
        task.needs_proposal = True
        task.revision_count = int(task.revision_count or 0) + 1
        task.approved_by = approver
        task.approval_note = note
        task.decided_at = now
        record_stage(
            db,
            task,
            StageName.APPROVAL.value,
            status="revision_requested",
            detail=f"수정 요청 · {approver} · {note}",
            duration_ms=0,
        )
    else:  # pragma: no cover - guarded by the schema
        raise ValueError(f"알 수 없는 결정입니다: {decision}")

    # The human decision is the most important event in the log: it is what the
    # Learning ASI later learns from, and what an audit has to be able to find.
    proposal = task.latest_proposal
    memory_index.append_event(
        db,
        event_type={
            "approve": "decision_approved",
            "reject": "decision_rejected",
            "revision": "decision_revision",
        }[decision],
        title=f"{dict(approve='승인', reject='거절', revision='수정 요청')[decision]} · {task.title}",
        content="\n".join(
            [
                f"과업: {task.title} (도메인 {task.domain}, 유형 {task.task_type})",
                f"설명: {task.description}",
                f"결정: {decision} · {approver}" + (f" · 사유: {note}" if note else ""),
                "제약: " + (" / ".join(task.constraints) if task.constraints else "없음"),
                f"검증 점수(종합 확신도): {task.confidence:.2f} · 수정 {task.revision_count}회",
                f"제안: {proposal.title if proposal else '없음'}",
            ]
        ),
        task=task,
        stage=StageName.APPROVAL.value,
        status=task.status.value,
        actor=approver,
        payload={
            "decision": decision,
            "note": note,
            "proposal_id": proposal.id if proposal else None,
            "confidence": task.confidence,
            "constraints": list(task.constraints or []),
        },
    )

    db.commit()
    db.refresh(task)
    return task
