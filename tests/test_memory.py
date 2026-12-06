"""Task Memory / Evidence Cache: the compounding layer."""

from __future__ import annotations


def _create(client, title: str, domain: str = "backend") -> dict:
    response = client.post(
        "/api/tasks",
        json={
            "title": title,
            "description": "FastAPI 서비스에 인증 기능을 추가한다.",
            "domain": domain,
            "task_type": "feature",
            "constraints": ["외부 인증 SaaS 금지"],
            "success_criteria": ["잘못된 비밀번호는 401"],
            "auto_run": True,
        },
    )
    assert response.status_code == 201
    return response.json()["task"]


def test_first_task_has_no_invented_memory(client):
    task = _create(client, "JWT 로그인 기능 추가")
    assert not any("과업 메모리" in item["title"] for item in task["evidence"])


def test_later_task_receives_task_memory_evidence(client):
    first = _create(client, "JWT 로그인 기능 추가")
    client.post(
        f"/api/tasks/{first['id']}/decision",
        json={"decision": "approve", "note": "좋음"},
    )

    second = _create(client, "OAuth 소셜 로그인 추가")
    memory_rows = [item for item in second["evidence"] if "과업 메모리" in item["title"]]
    assert len(memory_rows) == 1
    memory = memory_rows[0]
    assert memory["is_simulated"] is False
    assert "backend" in memory["title"]
    assert "승인 1" in memory["excerpt"]


def test_rejected_decisions_are_remembered(client):
    first = _create(client, "JWT 로그인 기능 추가")
    client.post(
        f"/api/tasks/{first['id']}/decision",
        json={"decision": "reject", "note": "범위 초과"},
    )
    second = _create(client, "세션 로그인으로 교체")
    memory = next(item for item in second["evidence"] if "과업 메모리" in item["title"])
    assert "거절 1" in memory["excerpt"]


def test_memory_is_scoped_to_domain(client):
    first = _create(client, "JWT 로그인 기능 추가", domain="backend")
    client.post(
        f"/api/tasks/{first['id']}/decision",
        json={"decision": "approve", "note": "ok"},
    )
    other = _create(client, "랜딩 페이지 디자인 개선", domain="frontend")
    assert not any("과업 메모리" in item["title"] for item in other["evidence"])


def test_dashboard_reports_compounding_metrics(client):
    first = _create(client, "JWT 로그인 기능 추가")
    client.post(
        f"/api/tasks/{first['id']}/decision",
        json={"decision": "approve", "note": "ok"},
    )
    _create(client, "OAuth 소셜 로그인 추가")

    stats = client.get("/api/stats").json()
    assert stats["decided_tasks"] == 1
    assert stats["reused_evidence_count"] >= 1
    assert stats["total_tasks"] == 2
