"""The strict Evidence -> Scenario -> Recommendation contract."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.schemas.scenario_analysis import (
    RecommendationType,
    ScenarioAnalysisRequest,
)


def make_payload() -> dict:
    return {
        "context": {
            "task_title": "JWT 로그인 기능 추가",
            "domain": "backend",
            "objective": "이메일/비밀번호 로그인",
            "constraints": ["외부 인증 SaaS 금지"],
            "timeframe_years": 5,
        },
        "evidence": [
            {
                "evidence_id": "evd_auth_1",
                "title": "JWT 폐기는 별도 설계가 필요",
                "source": "내장 지식팩",
                "source_type": "documentation",
                "confidence": 0.82,
                "excerpt": "서명 검증은 위조를 막지만 즉시 폐기는 별도 저장소가 필요하다.",
            },
            {
                "evidence_id": "evd_auth_2",
                "title": "짧은 액세스 토큰 수명",
                "source": "내장 지식팩",
                "source_type": "standard",
                "confidence": 0.9,
                "excerpt": "액세스 토큰 수명을 5~15분으로 두고 리프레시 토큰을 회전한다.",
            },
        ],
        "scenarios": [
            {
                "scenario_id": "scn_good",
                "title": "인증 표준화가 신뢰를 높인다",
                "description": "짧은 토큰 수명과 느린 해시 도입으로 계정 탈취 사고가 줄어든다.",
                "probability": 0.6,
                "impact_type": "positive",
                "horizon": "mid_term",
                "evidence_ids": ["evd_auth_1", "evd_auth_2"],
                "assumptions": ["보안 요구가 계약에 포함된다"],
                "leading_indicators": ["로그인 실패율"],
            },
            {
                "scenario_id": "scn_bad",
                "title": "키 운영 부담이 누적된다",
                "description": "시크릿 회전과 토큰 폐기를 직접 운영하면 장애 대응이 늦어진다.",
                "probability": 0.4,
                "impact_type": "negative",
                "horizon": "near_term",
                "evidence_ids": ["evd_auth_1"],
                "assumptions": ["전담 보안 인력이 없다"],
                "leading_indicators": ["만료 토큰 오류율"],
            },
        ],
        "recommendations": [
            {
                "recommendation_id": "rec_adopt",
                "title": "최소 범위로 착수한다",
                "rationale": "긍정 시나리오의 이득이 초기 비용보다 크고 근거가 명세에 연결된다.",
                "recommendation_type": "adopt",
                "confidence": 0.75,
                "scenario_ids": ["scn_good"],
                "evidence_ids": ["evd_auth_2"],
                "next_actions": ["성공 기준을 자동 검사로 고정"],
            },
            {
                "recommendation_id": "rec_consider",
                "title": "운영 가드레일을 함께 넣는다",
                "rationale": "부정 시나리오의 가능성이 낮지 않아 관측 지표와 롤백이 필요하다.",
                "recommendation_type": "consider",
                "confidence": 0.55,
                "scenario_ids": ["scn_bad"],
                "evidence_ids": ["evd_auth_1"],
                "next_actions": ["핵심 지표 2개 노출"],
            },
        ],
    }


def test_valid_chain_is_accepted():
    request = ScenarioAnalysisRequest(**make_payload())
    assert len(request.scenarios) == 2
    assert len(request.recommendations) == 2
    assert request.recommendations[0].recommendation_type is RecommendationType.ADOPT


def test_scenario_without_evidence_is_rejected():
    payload = make_payload()
    payload["scenarios"][0]["evidence_ids"] = []
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "evidence_ids" in str(exc.value)


def test_scenario_citing_unknown_evidence_is_rejected():
    payload = make_payload()
    payload["scenarios"][1]["evidence_ids"] = ["evd_ghost"]
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "존재하지 않는 근거" in str(exc.value)


def test_recommendation_citing_unknown_scenario_is_rejected():
    payload = make_payload()
    payload["recommendations"][0]["scenario_ids"] = ["scn_ghost"]
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "존재하지 않는 시나리오" in str(exc.value)


def test_recommendation_cannot_smuggle_evidence():
    """A recommendation may only use evidence its own scenarios cite."""
    payload = make_payload()
    payload["recommendations"][0]["scenario_ids"] = ["scn_good"]
    payload["recommendations"][0]["evidence_ids"] = ["evd_auth_2"]
    # Give the scenario only evd_auth_1, so evd_auth_2 is not covered by it.
    payload["scenarios"][0]["evidence_ids"] = ["evd_auth_1"]
    payload["scenarios"][1]["evidence_ids"] = ["evd_auth_1"]
    payload["recommendations"][1]["scenario_ids"] = ["scn_bad"]
    payload["recommendations"][1]["evidence_ids"] = ["evd_auth_1"]
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "포함되어 있지 않습니다" in str(exc.value)


def test_adopt_with_only_negative_scenarios_is_rejected():
    payload = make_payload()
    payload["scenarios"][0]["impact_type"] = "negative"
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "채택(adopt)" in str(exc.value)


def test_avoid_with_only_positive_scenarios_is_rejected():
    payload = make_payload()
    payload["recommendations"][0]["recommendation_type"] = "avoid"
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "회피(avoid)" in str(exc.value)


def test_probabilities_must_not_exceed_one():
    payload = make_payload()
    payload["scenarios"][0]["probability"] = 0.8
    payload["scenarios"][1]["probability"] = 0.5
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "확률의 합" in str(exc.value)


def test_orphan_scenario_is_rejected():
    payload = make_payload()
    payload["recommendations"][1]["scenario_ids"] = ["scn_good"]
    payload["recommendations"][1]["evidence_ids"] = ["evd_auth_2"]
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "연결되지 않은 시나리오" in str(exc.value)


def test_duplicate_ids_are_rejected():
    payload = make_payload()
    payload["evidence"][1]["evidence_id"] = "evd_auth_1"
    with pytest.raises(ValidationError):
        ScenarioAnalysisRequest(**payload)


def test_recommendation_confidence_cannot_outrun_scenarios():
    payload = make_payload()
    payload["recommendations"][1]["confidence"] = 0.95
    payload["recommendations"][1]["scenario_ids"] = ["scn_bad"]
    payload["recommendations"][1]["evidence_ids"] = ["evd_auth_1"]
    payload["scenarios"][1]["probability"] = 0.1
    payload["scenarios"][0]["probability"] = 0.9
    with pytest.raises(ValidationError) as exc:
        ScenarioAnalysisRequest(**payload)
    assert "확신도" in str(exc.value)


def test_extra_fields_are_forbidden():
    payload = make_payload()
    payload["scenarios"][0]["made_up_field"] = "hello"
    with pytest.raises(ValidationError):
        ScenarioAnalysisRequest(**payload)


def test_validate_endpoint_reports_errors_without_storing(client):
    payload = make_payload()
    payload["scenarios"][0]["evidence_ids"] = []
    response = client.post("/api/scenario-analysis/validate", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["errors"]
    assert body["scenario_count"] == 2


def test_validate_endpoint_accepts_valid_payload(client):
    response = client.post("/api/scenario-analysis/validate", json=make_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["evidence_count"] == 2
    assert body["scenario_count"] == 2


def test_create_endpoint_requires_task_id(client):
    response = client.post("/api/scenario-analysis", json=make_payload())
    assert response.status_code == 422
    assert "task_id" in response.json()["detail"]
