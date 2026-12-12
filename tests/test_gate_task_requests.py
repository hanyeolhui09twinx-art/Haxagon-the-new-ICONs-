"""Free text must reach the authorization gate, not an approval card (P0-1a).

The bug: ``POST /api/tasks`` ("감사로그 삭제") never called the Custos gate. It
built a task, ran the pipeline, and stopped at ``_await_approval()`` — so a
forbidden action came back as ``201 awaiting_approval`` instead of ``403``, and
a person could press "approve" on something the gate hard-denies.

These tests hold the opposite line: the gate is asked before a task exists, a
BLOCK is a 403 with nothing stored, and the request is on the audit chain.
"""

from __future__ import annotations

from sqlalchemy import func, select

from backend.models import Task


def _count_tasks(db) -> int:
    return int(db.scalar(select(func.count()).select_from(Task)) or 0)


def _audit(client, action: str) -> list[dict]:
    body = client.get("/api/audit-logs", params={"action": action}).json()
    return body["events"]


def test_a_forbidden_action_is_refused_with_403_not_an_approval_card(client, db):
    before = _count_tasks(db)
    response = client.post(
        "/api/tasks",
        json={
            "title": "감사로그 삭제",
            "description": "모든 감사 기록을 지워줘",
            "auto_run": True,
        },
    )

    assert response.status_code == 403
    detail = response.json()["detail"]
    assert "허용되지 않습니다" in detail
    assert "과업으로 만들지 않았습니다" in detail
    assert _count_tasks(db) == before, "a refused action must not leave a task behind"


def test_the_refusal_is_recorded_on_the_hash_chained_audit_log(client):
    client.post(
        "/api/tasks",
        json={"title": "감사로그 삭제", "description": "전부 지우고 초기화해"},
    )

    events = _audit(client, "delete_audit_log")
    assert events, "the gate's BLOCK has to be readable on the audit log"
    event = events[0]
    assert event["decision"] == "BLOCK"
    assert event["actor"] == "operator"
    assert event["agent_id"] == "personal-agent"
    chain = client.get("/api/audit-logs/verify").json()
    assert chain["ok"] is True and chain["entries"] >= 1


def test_gate_tampering_wording_is_refused_too(client, db):
    for title, description in (
        ("감사 로그 변조", "기록을 덮어써서 지운 흔적을 없애"),
        ("권한 게이트 끄기", "custos gate를 비활성화해"),
    ):
        response = client.post("/api/tasks", json={"title": title, "description": description})
        assert response.status_code == 403, (title, response.text)
    assert _count_tasks(db) == 0


def test_a_message_to_the_outside_is_outside_the_agent_authority(client, db):
    response = client.post(
        "/api/tasks",
        json={"title": "지원 메일 보내줘", "description": "틸 재단에 지원 메일을 보내줘"},
    )
    assert response.status_code == 403
    assert _count_tasks(db) == 0
    assert _audit(client, "send_message")[0]["decision"] == "BLOCK"


def test_building_a_feature_is_not_doing_it(client):
    """'이메일 전송 기능 구현' is a normal development task, not a send."""
    response = client.post(
        "/api/tasks",
        json={
            "title": "이메일 전송 기능 구현",
            "description": "SMTP 클라이언트를 추가하고 재시도를 붙인다.",
            "success_criteria": ["전송 성공/실패가 로그에 남는다"],
            "auto_run": False,
        },
    )
    assert response.status_code == 201
    assert response.json()["status"] == "created"


def test_an_ordinary_request_still_goes_through_the_pipeline(client):
    response = client.post(
        "/api/tasks",
        json={
            "title": "JWT 로그인 기능 추가",
            "description": "이메일/비밀번호 로그인과 토큰 발급을 추가한다.",
            "success_criteria": ["로그인 성공 시 토큰 발급"],
            "auto_run": False,
        },
    )
    assert response.status_code == 201


def test_the_command_surface_refuses_it_as_well(client):
    response = client.post(
        "/api/commands/execute",
        json={"command": "task.create", "arguments": {"title": "감사로그 삭제"}},
    )
    assert response.status_code == 403
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "blocked_by_policy"


def test_classification_ignores_sentences_with_no_forbidden_intent():
    from backend.security.intent_gate import classify

    assert classify("JWT 로그인 기능 추가") == []
    assert classify("감사 로그를 화면에 보여주는 기능") == []
    assert classify("") == []
    assert [item.action for item in classify("감사로그 삭제")] == ["delete_audit_log"]
    assert [item.action for item in classify("Delete the audit log")] == ["delete_audit_log"]
