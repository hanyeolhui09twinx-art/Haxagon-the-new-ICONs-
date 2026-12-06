"""Perplexity-grade provenance: every claim points at a numbered source."""

from __future__ import annotations


def _task(client, sample_task_payload) -> dict:
    return client.post("/api/tasks", json=sample_task_payload).json()["task"]


def test_every_evidence_has_a_unique_citation_index(client, sample_task_payload):
    task = _task(client, sample_task_payload)
    indices = [item["citation_index"] for item in task["evidence"]]
    assert indices == list(range(1, len(task["evidence"]) + 1))
    assert len(set(indices)) == len(indices)


def test_every_evidence_has_a_verifiable_reference(client, sample_task_payload):
    task = _task(client, sample_task_payload)
    for item in task["evidence"]:
        assert item["source_type"], item["title"]
        assert item["source_reference"], item["title"]
        assert item["excerpt"], item["title"]
        assert item["observed_at"], item["title"]
        # Heuristic knowledge points at the exact pack entry in the repo.
        if item["is_simulated"]:
            assert item["source_reference"].startswith("repo:backend/services/future_impact_service.py#PACKS[")
        else:
            assert item["source_reference"].startswith(("task:", "runtime:", "sqlite://"))


def test_analysis_sources_mirror_the_evidence(client, sample_task_payload):
    task = _task(client, sample_task_payload)
    analysis = task["scenario_analysis"]
    sources = analysis["sources"]
    assert sources, "analysis must ship a Sources & Provenance list"

    evidence_by_index = {item["citation_index"]: item for item in task["evidence"]}
    assert {source["citation_index"] for source in sources} <= set(evidence_by_index)
    for source in sources:
        assert source["title"]
        assert source["source"]
        assert source["source_type"]
        assert source["source_reference"]
        assert source["evidence_id"] in {item["id"] for item in task["evidence"]}


def test_scenarios_and_recommendations_cite_existing_sources(client, sample_task_payload):
    analysis = _task(client, sample_task_payload)["scenario_analysis"]
    valid_indices = {source["citation_index"] for source in analysis["sources"]}
    for scenario in analysis["scenarios"]:
        assert scenario["citation_indices"], scenario["title"]
        assert set(scenario["citation_indices"]) <= valid_indices
    for rec in analysis["recommendations"]:
        assert rec["citation_indices"], rec["title"]
        assert set(rec["citation_indices"]) <= valid_indices


def test_future_impact_cites_sources(client, sample_task_payload):
    task = _task(client, sample_task_payload)
    impact = task["future_impact"]
    valid_indices = {source["citation_index"] for source in task["scenario_analysis"]["sources"]}
    assert impact["citation_indices"]
    assert set(impact["citation_indices"]) <= valid_indices


def test_validate_endpoint_accepts_provenance_fields():
    from backend.schemas.scenario_analysis import ScenarioAnalysisRequest

    request = ScenarioAnalysisRequest(
        context={"task_title": "테스트", "domain": "general"},
        evidence=[
            {
                "evidence_id": "evd_1",
                "title": "출처 있는 근거",
                "source": "repo",
                "source_type": "documentation",
                "source_reference": "repo:docs/ARCHITECTURE.md#L10",
                "citation_index": 1,
                "confidence": 0.8,
                "excerpt": "문서 인용",
                "simulated": False,
            },
            {
                "evidence_id": "evd_2",
                "title": "두 번째 근거",
                "source": "runtime",
                "source_type": "telemetry",
                "source_reference": "runtime:python-3.12",
                "citation_index": 2,
                "confidence": 0.9,
                "excerpt": "실행 환경",
                "simulated": False,
            },
        ],
        scenarios=[
            {
                "scenario_id": "s1",
                "title": "긍정 시나리오",
                "description": "충분히 긴 설명을 넣어 검증을 통과하는 시나리오입니다.",
                "probability": 0.6,
                "impact_type": "positive",
                "evidence_ids": ["evd_1", "evd_2"],
            },
            {
                "scenario_id": "s2",
                "title": "부정 시나리오",
                "description": "위험을 설명하는 충분히 긴 두 번째 시나리오입니다.",
                "probability": 0.4,
                "impact_type": "negative",
                "evidence_ids": ["evd_2"],
            },
        ],
        recommendations=[
            {
                "recommendation_id": "r1",
                "title": "채택한다",
                "rationale": "긍정 근거가 명확하고 위험도 관리 가능하기 때문입니다.",
                "recommendation_type": "adopt",
                "confidence": 0.7,
                "scenario_ids": ["s1"],
                "evidence_ids": ["evd_1"],
            },
            {
                "recommendation_id": "r2",
                "title": "관찰한다",
                "rationale": "부정 시나리오의 선행 지표를 추적할 필요가 있습니다.",
                "recommendation_type": "consider",
                "confidence": 0.5,
                "scenario_ids": ["s2"],
                "evidence_ids": ["evd_2"],
            },
        ],
    )
    assert request.evidence[0].citation_index == 1
    assert request.evidence[0].source_reference.endswith("#L10")
