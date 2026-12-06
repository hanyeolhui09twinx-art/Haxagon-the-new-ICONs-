"""Evidence Cache: repeated subjects reuse computed evidence."""

from __future__ import annotations


def _create(client, title: str, domain: str = "backend") -> dict:
    response = client.post(
        "/api/tasks",
        json={
            "title": title,
            "description": "FastAPI 서비스에 인증을 추가한다.",
            "domain": domain,
            "task_type": "feature",
            "constraints": ["외부 인증 SaaS 금지"],
            "success_criteria": ["잘못된 비밀번호는 401"],
            "auto_run": True,
        },
    )
    assert response.status_code == 201
    return response.json()["task"]


def test_first_task_populates_the_cache(client):
    first = _create(client, "JWT 로그인 기능 추가")
    assert not any(item["from_cache"] for item in first["evidence"])
    assert client.get("/api/stats").json()["cache_hits"] == 0


def test_second_task_reuses_cached_knowledge(client):
    _create(client, "JWT 로그인 기능 추가")
    second = _create(client, "OAuth 소셜 로그인 추가")

    cached = [item for item in second["evidence"] if item["from_cache"]]
    assert cached, "the second task must reuse cached knowledge"
    assert any(item["source_reference"].startswith("repo:") for item in cached)
    assert all(
        item["source_reference"].startswith(("repo:", "sqlite://", "runtime:"))
        for item in cached
    )
    # Cached rows keep their provenance and citation numbers.
    for item in cached:
        assert item["citation_index"] >= 1
        assert item["source_type"]
        assert item["excerpt"]

    detail = next(
        entry["detail"] for entry in second["stage_log"] if entry["stage"] == "evidence"
    )
    assert "캐시 재사용" in detail

    stats = client.get("/api/stats").json()
    assert stats["cache_hits"] >= len(cached)


def test_cache_does_not_leak_task_specific_evidence(client):
    first = _create(client, "JWT 로그인 기능 추가")
    second = _create(client, "OAuth 소셜 로그인 추가")

    def spec(evidence):
        return next(item for item in evidence if item["title"] == "과업 명세")

    assert spec(first["evidence"])["source_reference"].endswith("#description")
    assert not spec(second["evidence"])["from_cache"]
    assert spec(first["evidence"])["id"] != spec(second["evidence"])["id"]


def test_repeated_subject_hits_more_cache_entries(client):
    _create(client, "JWT 로그인 기능 추가")
    second = _create(client, "OAuth 소셜 로그인 추가")
    third = _create(client, "세션 로그인 유지")

    second_hits = sum(1 for item in second["evidence"] if item["from_cache"])
    third_hits = sum(1 for item in third["evidence"] if item["from_cache"])
    assert third_hits >= second_hits
    assert client.get("/api/stats").json()["cache_hits"] >= second_hits + third_hits
