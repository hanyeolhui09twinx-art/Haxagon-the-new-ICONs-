"""Specialized ASI registry — the composition that makes the agent.

Thesis implemented here: a personal AI agent is not one monolithic model.
It is an orchestrator that routes each stage of a task to a *specialized ASI*
whose only job is that stage, and it refuses to let one stage's output skip
another stage's check.

    Personal AI Agent (orchestrator)
      ├── Coding ASI                  proposal / code generation
      ├── Verification ASI            evidence-first correctness checks
      ├── Learning ASI                rule candidates from recorded history
      ├── Industry Intelligence ASI   industry & economic change analysis
      ├── Future Impact ASI           long-term scenario & risk analysis
      └── Governance ASI              human-in-the-loop approval gate

Composition, not replacement: the Verification ASI is what allows the Coding
ASI to be autonomous, and the Governance ASI is what allows either to touch
something real. The Learning ASI proposes; only the Governance ASI (a human)
can promote what it learned.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models.task import StageName


@dataclass(frozen=True)
class ASIModule:
    id: str
    name: str
    english_name: str
    role: str
    description: str
    stages: tuple[str, ...]
    glyph: str = "hex"
    accent: str = "#7c9cff"
    capabilities: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "english_name": self.english_name,
            "role": self.role,
            "description": self.description,
            "stages": list(self.stages),
            "glyph": self.glyph,
            "accent": self.accent,
            "capabilities": list(self.capabilities),
        }


ASI_MODULES: tuple[ASIModule, ...] = (
    ASIModule(
        id="coding",
        name="코딩 ASI",
        english_name="Coding ASI",
        role="생성",
        description="근거와 계획을 받아 실행 가능한 코드·설계 산출물을 만듭니다.",
        stages=(StageName.PLAN.value, StageName.PROPOSAL.value),
        glyph="code",
        accent="#6ea8fe",
        capabilities=("계획 분해", "코드 생성", "설계 대안"),
    ),
    ASIModule(
        id="verification",
        name="검증 ASI",
        english_name="Verification ASI",
        role="검증",
        description="생성물이 근거·제약·성공 기준을 실제로 만족하는지 검사하고 통과 전 실행을 막습니다.",
        stages=(StageName.EVIDENCE.value, StageName.VERIFICATION.value, StageName.FINAL_VERIFICATION.value),
        glyph="shield",
        accent="#5fd3a6",
        capabilities=("근거 대조", "계약 검사", "회귀 위험"),
    ),
    ASIModule(
        id="industry",
        name="산업 인텔리전스 ASI",
        english_name="Industry & Market Intelligence ASI",
        role="산업·경제 분석",
        description="과업이 산업 구조와 경제적 조건을 어떻게 바꾸는지 시나리오로 분석합니다.",
        stages=(StageName.SCENARIO_ANALYSIS.value,),
        glyph="globe",
        accent="#f0b86e",
        capabilities=("산업 변화", "시나리오", "경제 영향"),
    ),
    ASIModule(
        id="future",
        name="미래 영향 ASI",
        english_name="Future Impact ASI",
        role="장기 영향",
        description="1년·3년·5년 지평에서 경제·기술·사회·규제 영향을 점수화하고 리스크를 드러냅니다.",
        stages=(StageName.FUTURE_IMPACT.value,),
        glyph="horizon",
        accent="#c79bff",
        capabilities=("장기 지평", "리스크", "지표 설계"),
    ),
    ASIModule(
        id="learning",
        name="학습 ASI",
        english_name="Learning ASI",
        role="학습",
        description=(
            "승인·거절·검증 실패·실행 기록에서 반복 패턴을 규칙 후보로 추출하고, "
            "사람이 승인한 규칙만 활성 지식팩에 반영합니다. 후보는 스스로를 승격하지 못합니다."
        ),
        stages=(StageName.LEARNING.value,),
        glyph="book",
        accent="#8fd3ff",
        capabilities=("패턴 추출", "규칙 후보", "승인 게이트"),
    ),
    ASIModule(
        id="governance",
        name="거버넌스 ASI",
        english_name="Approval & Governance ASI",
        role="승인",
        description="사람의 결정을 최종 게이트로 두고, 승인·거절·수정 요청과 그 사유를 기록합니다.",
        stages=(StageName.APPROVAL.value,),
        glyph="gavel",
        accent="#ff8f8f",
        capabilities=("승인 게이트", "감사 기록", "수정 요청"),
    ),
)

ASI_BY_ID: dict[str, ASIModule] = {module.id: module for module in ASI_MODULES}

STAGE_MODULE: dict[str, ASIModule] = {}
for _module in ASI_MODULES:
    for _stage in _module.stages:
        STAGE_MODULE[_stage] = _module

# Intake is orchestration itself, not a specialized module.
ORCHESTRATOR = {
    "id": "personal-agent-orchestrator",
    "name": "퍼스널 AI 에이전트",
    "english_name": "Personal AI Agent Orchestrator",
    "description": (
        "사용자의 과업을 받아 근거·계획·생성·검증·산업 분석·장기 영향·승인으로 라우팅합니다. "
        "특화 ASI의 결합이 전체 지능이 되며, 어떤 단계도 다른 단계의 검증을 건너뛸 수 없습니다."
    ),
}


def module_for_stage(stage: str) -> ASIModule:
    """Intake and any unknown stage belong to the orchestrator itself."""
    return STAGE_MODULE.get(stage, ASI_BY_ID["coding"])


def stage_owner(stage: str) -> dict:
    if stage in {StageName.INTAKE.value, StageName.DONE.value}:
        return {
            "asi_id": ORCHESTRATOR["id"],
            "asi_name": ORCHESTRATOR["name"],
        }
    module = module_for_stage(stage)
    return {"asi_id": module.id, "asi_name": module.name}


def registry() -> list[dict]:
    return [module.as_dict() for module in ASI_MODULES]
