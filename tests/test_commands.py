"""Clarify-before-build and the unified command surface (T-007 Part 2).

Two promises are checked here:

* a request that would start executing while still underspecified is answered
  with questions, not with a confident guess — and answering with questions
  stores nothing;
* every action is reachable by one name, with one schema, from HTTP, the CLI
  and an MCP-shaped tool list, and all three route to the same handler.
"""

from __future__ import annotations

import json

import pytest

from backend.schemas.content import ContentSource
from backend.services import command_bus, preflight
from backend.schemas.task import TaskCreate

COMPLETE = {
    "title": "JWT 로그인 기능 추가",
    "description": "FastAPI 서비스에 이메일/비밀번호 로그인과 JWT 발급을 추가한다.",
    "domain": "backend",
    "success_criteria": ["잘못된 비밀번호는 401"],
    "auto_run": True,
}


def _task(**overrides) -> TaskCreate:
    data = dict(COMPLETE)
    data.update(overrides)
    return TaskCreate(**data)


# --------------------------------------------------------------------------
# Clarify before build
# --------------------------------------------------------------------------
def test_a_complete_request_is_not_interrupted():
    clarification = preflight.check(_task())
    assert clarification.needed is False
    assert clarification.questions == ()


def test_a_thin_request_is_asked_what_done_looks_like():
    clarification = preflight.check(_task(description="", success_criteria=[]))
    assert clarification.needed is True
    assert "brief" in {question.id for question in clarification.questions}
    question = next(item for item in clarification.questions if item.id == "brief")
    assert question.options, "a question without choices is homework, not a question"
    assert question.why


def test_a_side_effect_without_a_destination_is_asked_where():
    clarification = preflight.check(
        _task(
            title="완성된 영상을 배포하기",
            description="만든 영상을 배포하고 결과를 확인한다.",
        )
    )
    assert "destination" in {question.id for question in clarification.questions}


def test_naming_the_destination_settles_it():
    clarification = preflight.check(
        _task(
            title="완성된 영상을 유튜브 쇼츠에 배포하기",
            description="만든 영상을 유튜브 쇼츠에 올리고 결과를 확인한다.",
        )
    )
    assert "destination" not in {question.id for question in clarification.questions}


def test_money_without_a_ceiling_is_asked_about_the_budget():
    clarification = preflight.check(
        _task(
            title="광고 집행 준비",
            description="인스타그램 광고를 결제해서 집행할 준비를 한다.",
        )
    )
    assert "budget" in {question.id for question in clarification.questions}


def test_a_number_settles_the_budget_question():
    clarification = preflight.check(
        _task(
            title="광고 집행 준비",
            description="인스타그램 광고를 3만 원 한도로 결제해 집행할 준비를 한다.",
        )
    )
    assert "budget" not in {question.id for question in clarification.questions}


def test_an_irreversible_verb_without_scope_is_asked():
    clarification = preflight.check(_task(title="오래된 파일 삭제", description=""))
    assert "deletion_scope" in {question.id for question in clarification.questions}


def test_asking_does_not_happen_when_nothing_runs_yet():
    clarification = preflight.check(_task(description="", auto_run=False))
    assert clarification.needed is False


def test_at_most_four_questions_are_asked():
    clarification = preflight.check(
        _task(
            title="전부 삭제하고 배포 결제",
            description="",
            constraints=[],
            success_criteria=[],
        )
    )
    assert len(clarification.questions) <= 4


def test_http_create_answers_202_and_stores_nothing(client, db):
    from backend.models import Task
    from sqlalchemy import func, select

    before = db.scalar(select(func.count()).select_from(Task))
    response = client.post(
        "/api/tasks", json={"title": "돈 벌기", "description": "", "auto_run": True}
    )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "needs_clarification"
    assert body["task"] is None
    assert body["clarification"]["needed"] is True
    assert body["clarification"]["questions"]

    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Task)) == before


def test_http_create_still_runs_a_clear_task(client):
    response = client.post("/api/tasks", json=COMPLETE)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "created"
    assert body["task"]["status"] == "awaiting_approval"


# --------------------------------------------------------------------------
# The registry
# --------------------------------------------------------------------------
def test_every_command_is_describable_and_unique():
    commands = command_bus.catalogue()
    names = [item["name"] for item in commands]
    assert len(names) == len(set(names))
    assert "task.create" in names and "content.publish" in names
    for item in commands:
        assert item["summary"]
        assert item["input_schema"]["type"] == "object"
        assert isinstance(item["side_effect"], bool)


def test_side_effects_and_approvals_are_declared():
    publish = next(item for item in command_bus.catalogue() if item["name"] == "content.publish")
    assert publish["side_effect"] is True
    assert publish["requires_approval"] is True
    listing = next(item for item in command_bus.catalogue() if item["name"] == "task.list")
    assert listing["side_effect"] is False


def test_mcp_tools_carry_name_description_and_input_schema():
    tools = command_bus.mcp_tools()
    assert {tool["name"] for tool in tools} == set(command_bus.names())
    for tool in tools:
        assert set(tool) == {"name", "description", "inputSchema"}
        assert tool["inputSchema"]["type"] == "object"


def test_http_catalogue_and_tool_list(client):
    body = client.get("/api/commands").json()
    assert body["ok"] is True
    assert body["schema"] == command_bus.COMMAND_SCHEMA
    assert body["count"] == len(command_bus.COMMANDS)

    tools = client.get("/api/commands/tools").json()["tools"]
    assert [tool["name"] for tool in tools] == sorted(tool["name"] for tool in tools)

    described = client.get("/api/commands/task.create").json()["command"]
    assert described["input_schema"]["properties"]["title"]["type"] == "string"
    assert client.get("/api/commands/nope.nope").status_code == 404


# --------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------
def test_execute_runs_a_read_only_command(client):
    body = client.post(
        "/api/commands/execute", json={"command": "system.meta", "arguments": {}}
    ).json()
    assert body["ok"] is True
    assert body["command"] == "system.meta"
    assert body["schema"] == command_bus.COMMAND_SCHEMA
    assert body["result"]["name"]
    assert isinstance(body["duration_ms"], int)


def test_execute_reports_an_unknown_command(client):
    response = client.post("/api/commands/execute", json={"command": "nope.nope"})
    assert response.status_code == 404
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "command_not_found"


def test_execute_reports_which_argument_is_wrong(client):
    response = client.post(
        "/api/commands/execute", json={"command": "task.list", "arguments": {"limit": 9999}}
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_arguments"
    assert error["errors"][0]["loc"] == ["limit"]


def test_execute_answers_needs_clarification_with_202(client):
    response = client.post(
        "/api/commands/execute",
        json={"command": "task.create", "arguments": {"title": "돈 벌기", "auto_run": True}},
    )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "needs_clarification"
    assert body["result"]["created"] is False
    assert body["result"]["clarification"]["questions"]


def test_the_command_and_the_route_produce_the_same_result(client):
    """One implementation: the same clear task through both surfaces."""
    via_route = client.post("/api/tasks", json=COMPLETE).json()
    via_command = client.post(
        "/api/commands/execute", json={"command": "task.create", "arguments": COMPLETE}
    ).json()
    assert via_route["task"]["status"] == via_command["result"]["task"]["status"]
    assert via_route["message"] == via_command["result"]["message"]
    assert via_route["task"]["current_stage"] == via_command["result"]["task"]["current_stage"]


def test_a_content_draft_flows_through_commands(client):
    generated = client.post(
        "/api/commands/execute",
        json={
            "command": "content.generate",
            "arguments": {
                "topic": "AI로 콘텐츠 만들어 첫 판매까지",
                "key_points": ["기획은 30분, 촬영은 한 번입니다 [출처 1]"],
                "sources": [
                    ContentSource(
                        title="콘텐츠 제작 시간 측정 노트",
                        url="https://example.com/notes/time",
                        excerpt="실측 기록: 기획은 30분, 촬영은 한 번, 편집은 템플릿으로 끝냅니다.",
                    ).model_dump()
                ],
            },
        },
    ).json()
    artifact = generated["result"]["artifact"]
    assert artifact["policy"]["passed"] is True

    published = client.post(
        "/api/commands/execute",
        json={"command": "content.publish", "arguments": {"artifact_id": artifact["id"]}},
    ).json()
    assert published["result"]["status"] == "awaiting_approval"
    assert published["side_effect"] is True


def test_preflight_command_stores_nothing(client, db):
    from backend.models import Task
    from sqlalchemy import func, select

    before = db.scalar(select(func.count()).select_from(Task))
    body = client.post(
        "/api/commands/execute",
        json={"command": "task.preflight", "arguments": {"title": "돈 벌기", "auto_run": True}},
    ).json()
    assert body["result"]["clarification"]["needed"] is True
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Task)) == before


# --------------------------------------------------------------------------
# The CLI is the same registry
# --------------------------------------------------------------------------
def test_cli_list_and_describe(capsys):
    from backend.cli import main

    assert main(["list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["count"] == len(command_bus.COMMANDS)

    assert main(["describe", "task.list"]) == 0
    described = json.loads(capsys.readouterr().out)
    assert described["command"]["name"] == "task.list"


def test_cli_run_and_error_codes(capsys):
    from backend.cli import main

    assert main(["run", "governance.audit.verify", "{}"]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["result"]["ok"] is True

    assert main(["run", "nope.nope", "{}"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "command_not_found"

    assert main(["run", "task.list", "not json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_json"
