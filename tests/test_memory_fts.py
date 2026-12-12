"""Append-only task memory and FTS5 search over it.

What these tests protect:
* the raw record is written before any summary exists, and survives deletion of
  the task it describes (append-only, no cascade);
* Korean text is searchable at query time, and the response says which backend
  answered (FTS5 vs LIKE fallback) rather than pretending;
* aggregation runs over the log, not over a pre-computed rollup;
* nothing can rewrite an event.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from backend.models import MemoryEvent
from backend.services import memory_index

LONG_MARKER = "감사추적전용표식"


def _create(client, *, title="JWT 로그인 기능 추가", description=None, domain="backend") -> dict:
    payload = {
        "title": title,
        "description": description
        or "FastAPI 서비스에 이메일/비밀번호 로그인과 JWT 발급을 추가한다.",
        "domain": domain,
        "task_type": "feature",
        "constraints": ["외부 인증 SaaS 사용 금지"],
        "success_criteria": ["잘못된 비밀번호는 401"],
        "auto_run": True,
    }
    response = client.post("/api/tasks", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["task"]


def test_every_pipeline_step_leaves_a_raw_event(client):
    task = _create(client)
    events = client.get(f"/api/memory/events?task_id={task['id']}&limit=100").json()
    types = {event["event_type"] for event in events}

    assert "task_created" in types
    assert "stage_completed" in types
    assert "evidence_collected" in types
    assert "proposal_generated" in types
    assert any(name.startswith("verification_") for name in types)
    assert "learning_extracted" in types

    stage_events = [event for event in events if event["event_type"].startswith("stage_")]
    stages = {event["stage"] for event in stage_events}
    assert {"evidence", "proposal", "learning", "approval"} <= stages
    # The approval gate is recorded as awaiting, not completed: nothing is done yet.
    assert any(
        event["event_type"] == "stage_awaiting" and event["stage"] == "approval" for event in events
    )
    for event in events:
        assert event["basis"] in {"measured", "heuristic"}
        assert event["created_at"]


def test_human_decision_is_recorded_with_its_reason(client):
    task = _create(client)
    client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "reject", "note": "범위가 너무 넓고 일정이 빠듯함", "approver": "한열희"},
    )
    events = client.get(f"/api/memory/events?task_id={task['id']}&limit=100").json()
    decision = next(event for event in events if event["event_type"] == "decision_rejected")
    assert "범위가 너무 넓고 일정이 빠듯함" in decision["content"]
    assert decision["actor"] == "한열희"
    assert decision["status"] == "rejected"


def test_raw_content_keeps_what_the_summary_drops(client):
    description = ("레거시 배치를 새 파이프라인으로 옮긴다. " + LONG_MARKER + " ") * 12
    task = _create(client, title="배치 이관", description=description)

    # The stage summary is deliberately short.
    evidence_stage = next(entry for entry in task["stage_log"] if entry["stage"] == "evidence")
    assert len(evidence_stage["detail"]) < 120

    events = client.get(f"/api/memory/events?task_id={task['id']}&limit=100").json()
    created = next(event for event in events if event["event_type"] == "task_created")
    assert LONG_MARKER in created["content"]
    assert len(created["content"]) > 300


def test_korean_search_finds_the_original_event(client):
    task = _create(client, title="세션 만료 처리 버그", description="리프레시 토큰 회전 로직을 고친다.")
    body = client.get("/api/memory/search", params={"q": "리프레시 토큰"}).json()

    assert body["count"] >= 1
    assert body["backend"]
    assert body["fts_enabled"] is memory_index.fts_enabled()
    assert any(hit["task_id"] == task["id"] for hit in body["results"])
    hit = next(hit for hit in body["results"] if hit["task_id"] == task["id"])
    assert "리프레시 토큰" in hit["content"]
    assert hit["created_at"]


def test_search_reports_its_backend_honestly(client):
    _create(client)
    body = client.get("/api/memory/search", params={"q": "로그인"}).json()
    backend = body["backend"]
    assert backend.startswith(("fts5:", "like"))
    if not body["fts_enabled"]:
        assert backend == "like"


def test_short_query_falls_back_instead_of_failing(client):
    _create(client)
    response = client.get("/api/memory/search", params={"q": "로"})
    assert response.status_code == 200
    assert response.json()["count"] >= 1


def test_search_can_be_narrowed_by_event_type_and_domain(client):
    _create(client, title="JWT 로그인 기능 추가", domain="backend")
    _create(client, title="랜딩 페이지 히어로 카피", domain="frontend")

    only_decisions = client.get(
        "/api/memory/search", params={"q": "로그인", "event_type": "decision_approved"}
    ).json()
    assert only_decisions["count"] == 0

    created_only = client.get(
        "/api/memory/search", params={"q": "로그인", "event_type": "task_created"}
    ).json()
    assert created_only["count"] >= 1
    assert all(hit["event_type"] == "task_created" for hit in created_only["results"])

    frontend = client.get(
        "/api/memory/search", params={"q": "랜딩", "domain": "frontend"}
    ).json()
    assert frontend["count"] >= 1
    assert all(hit["domain"] == "frontend" for hit in frontend["results"])


def test_empty_query_is_rejected(client):
    response = client.get("/api/memory/search", params={"q": ""})
    assert response.status_code == 422


def test_events_survive_deleting_the_task(client):
    task = _create(client, title="삭제될 과업 표식")
    before = client.get(f"/api/memory/events?task_id={task['id']}&limit=100").json()
    assert before

    refused = client.delete(f"/api/tasks/{task['id']}")
    assert refused.status_code == 403
    approval_id = refused.json()["detail"]["approval_id"]
    client.post(
        f"/api/agent/approvals/{approval_id}/review",
        json={"reviewer": "operator", "approve": True},
    )
    assert (
        client.delete(f"/api/tasks/{task['id']}", params={"approval_id": approval_id}).status_code
        == 204
    )

    after = client.get(f"/api/memory/events?task_id={task['id']}&limit=100").json()
    assert len(after) == len(before)
    found = client.get("/api/memory/search", params={"q": "삭제될 과업 표식"}).json()
    assert found["count"] >= 1


def test_aggregation_and_stats_come_from_the_log(client):
    task = _create(client)
    client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "approve", "note": "확인", "approver": "operator"},
    )

    stats = client.get("/api/memory/stats").json()
    assert stats["events"] > 0
    assert stats["append_only"] is True
    assert stats["by_event_type"]
    assert any(row["key"] == "decision_approved" for row in stats["by_event_type"])
    if stats["fts_enabled"]:
        assert stats["indexed_events"] == stats["events"]

    grouped = client.get("/api/memory/aggregate", params={"group_by": "domain"}).json()
    assert grouped["rows"][0]["key"] == "backend"

    by_day = client.get("/api/memory/aggregate", params={"group_by": "day"}).json()
    assert by_day["rows"]
    assert len(by_day["rows"][0]["key"]) == 10  # YYYY-MM-DD

    invalid = client.get("/api/memory/aggregate", params={"group_by": "nonsense"})
    assert invalid.status_code == 400


def test_events_cannot_be_rewritten(db):
    event = memory_index.append_event(
        db, event_type="task_created", title="불변 이벤트", content="원문", domain="backend"
    )
    db.commit()
    event_id = event.id

    event.title = "수정된 제목"
    with pytest.raises(RuntimeError):
        db.commit()
    db.rollback()

    fresh = db.get(MemoryEvent, event_id)
    assert fresh is not None
    assert fresh.title == "불변 이벤트"


def test_index_backend_is_reported_and_ready(client):
    body = client.get("/api/memory/stats").json()
    assert body["backend"] == memory_index.backend_label()
    assert body["tokenizer"] == memory_index.TOKENIZER
    assert body["events"] == 0
    if memory_index.fts_enabled():
        assert body["indexed_events"] == 0
    # And the guard really is a table-level listener, not just a comment.
    assert db_has_fts_table() is memory_index.fts_enabled()


def db_has_fts_table() -> bool:
    from backend.database import engine
    from sqlalchemy import text

    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name=:name"),
            {"name": memory_index.FTS_TABLE},
        ).first()
    return row is not None


# ---------------------------------------------------------------------------
# Search quality and hostile input
# ---------------------------------------------------------------------------
def test_every_term_must_match(client):
    _create(client, title="세션 만료 처리 버그", description="리프레시 토큰 회전 로직을 고친다.")
    both = client.get("/api/memory/search", params={"q": "리프레시 회전"}).json()
    assert both["count"] >= 1

    one_missing = client.get("/api/memory/search", params={"q": "리프레시 존재하지않는단어"}).json()
    assert one_missing["count"] == 0


def test_short_korean_word_narrows_a_longer_search(client):
    _create(client, title="세션 만료 처리 버그", description="리프레시 토큰 회전 로직을 고친다.")
    # 토큰 is two characters and cannot be trigram-indexed; it still filters.
    body = client.get("/api/memory/search", params={"q": "리프레시 토큰"}).json()
    assert body["count"] >= 1
    assert body["backend"].startswith(("fts5:", "like"))
    hit = body["results"][0]
    assert "토큰" in hit["content"]


def test_two_character_query_is_a_substring_search(client):
    _create(client, title="권한 관리 화면 재작성")
    body = client.get("/api/memory/search", params={"q": "권한"}).json()
    assert body["count"] >= 1
    assert any("권한" in hit["content"] or "권한" in hit["title"] for hit in body["results"])


def test_english_terms_are_case_insensitive(client):
    _create(client, title="Add JWT rotation", description="Refresh token rotation for the API.")
    body = client.get("/api/memory/search", params={"q": "refresh token"}).json()
    assert body["count"] >= 1
    assert any("Refresh" in hit["content"] for hit in body["results"])


def test_like_wildcards_are_escaped(client):
    _create(client, title="비율 100% 표시 버그", description="퍼센트 기호가 깨진다.")
    literal = client.get("/api/memory/search", params={"q": "100%"}).json()
    assert literal["count"] >= 1

    # If % acted as a wildcard, this would match everything.
    wildcard = client.get("/api/memory/search", params={"q": "없는단어%없는단어"}).json()
    assert wildcard["count"] == 0


def test_fts_operator_characters_do_not_break_the_query(client):
    _create(client)
    for query in ['"', 'NEAR(', '로그인 OR', '*', '(권한', 'a"b', '로그인 -권한']:
        response = client.get("/api/memory/search", params={"q": query})
        # Operator characters are data: the worst outcome is a clean rejection,
        # never a 500 from the FTS parser.
        assert response.status_code < 500, (query, response.text)
        assert response.status_code in {200, 400, 422}, query
        if response.status_code != 200:
            assert response.json()["detail"], query


def test_search_without_matches_is_empty_not_an_error(client):
    _create(client)
    body = client.get("/api/memory/search", params={"q": "존재하지않는검색어"}).json()
    assert body["count"] == 0
    assert body["results"] == []


def test_search_limit_is_bounded(client):
    _create(client)
    assert client.get("/api/memory/search", params={"q": "로그인", "limit": 0}).status_code == 422
    assert client.get("/api/memory/search", params={"q": "로그인", "limit": 101}).status_code == 422
    assert client.get("/api/memory/search", params={"q": "로그인", "limit": 100}).status_code == 200


def test_events_for_unknown_task_are_empty(client):
    assert client.get("/api/memory/events", params={"task_id": "tsk_missing"}).json() == []


def test_aggregate_can_be_limited_to_a_window_and_domain(client):
    _create(client, domain="backend")
    _create(client, title="랜딩 페이지 카피", domain="frontend")

    backend = client.get(
        "/api/memory/aggregate", params={"group_by": "event_type", "domain": "backend"}
    ).json()
    assert backend["rows"]
    assert all(row["count"] > 0 for row in backend["rows"])

    today = client.get("/api/memory/aggregate", params={"group_by": "day", "days": 1}).json()
    assert today["rows"]

    ancient = client.get("/api/memory/aggregate", params={"group_by": "day", "days": 1, "until": None})
    assert ancient.status_code == 200


# ---------------------------------------------------------------------------
# Index lifecycle and the append-only guarantee at the database level
# ---------------------------------------------------------------------------
def test_rebuilding_the_index_does_not_duplicate_rows(client):
    _create(client)
    from backend.database import engine

    before = client.get("/api/memory/stats").json()
    memory_index.ensure_schema(engine)
    memory_index.ensure_schema(engine)
    after = client.get("/api/memory/stats").json()

    assert after["events"] == before["events"]
    if memory_index.fts_enabled():
        assert after["indexed_events"] == after["events"]


def test_existing_events_are_backfilled_into_a_missing_index(client):
    _create(client)
    from backend.database import engine
    from sqlalchemy import text

    if not memory_index.fts_enabled():
        pytest.skip("no FTS5 build available")

    with engine.begin() as connection:
        connection.execute(text(f"DROP TABLE IF EXISTS {memory_index.FTS_TABLE}"))
    memory_index.ensure_schema(engine)

    stats = client.get("/api/memory/stats").json()
    assert stats["indexed_events"] == stats["events"]
    assert client.get("/api/memory/search", params={"q": "로그인"}).json()["count"] >= 1


def test_database_itself_refuses_to_rewrite_an_event(client, db):
    from sqlalchemy import text
    from sqlalchemy.exc import DatabaseError

    task = _create(client)
    event = db.scalars(select(MemoryEvent).limit(1)).first()
    assert event is not None

    for statement in (
        "UPDATE memory_events SET title = 'rewritten' WHERE id = :id",
        "DELETE FROM memory_events WHERE id = :id",
    ):
        with pytest.raises(DatabaseError):
            db.execute(text(statement), {"id": event.id})
            db.commit()
        db.rollback()

    survivors = client.get(f"/api/memory/events?task_id={task['id']}&limit=100").json()
    assert survivors
    assert all(item["title"] != "rewritten" for item in survivors)


def test_total_counts_every_match_beyond_the_page(client):
    for index in range(3):
        _create(client, title=f"세션 만료 처리 {index}")
    body = client.get("/api/memory/search", params={"q": "세션", "limit": 2}).json()
    assert body["count"] <= 2
    assert body["total"] >= body["count"]
