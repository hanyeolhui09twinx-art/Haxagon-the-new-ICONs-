"""One command registry for every Control Tower action.

The same action used to exist up to four times: an HTTP route, a button that
calls it, a test that calls the route, and a half-copied function somewhere in
a script. Each copy is a place where the meaning can drift. This module gives
each action one name, one input schema and one handler, and then exposes that
registry in the shapes callers actually use:

* **the web UI** — ``GET /api/commands`` to render what is available, and
  ``POST /api/commands/execute`` to run one;
* **JSON API clients** — the same two endpoints, with a stable envelope;
* **a CLI** — ``python -m backend.cli run task.list '{"limit": 5}'``;
* **an MCP-speaking agent** — ``GET /api/commands/tools`` returns the registry
  as ``{name, description, inputSchema}`` tools, which is the shape an MCP
  server advertises. HAXAGON does not ship an MCP server; it ships the schema
  so one can be written without re-describing a single action.

Every input schema is generated from the pydantic model the route already
validates against. That is the point: a second hand-written description of an
argument is a description that can be wrong.

Two rules are visible in the envelope rather than implied:

* a command that changes something is marked ``side_effect`` and the ones that
  need a person are marked ``requires_approval``;
* the envelope always says which command ran and whether it produced a result
  or a clarification request — never "ok" with nothing behind it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from ..models import TaskStatus
from ..schemas.content import ContentGenerateRequest
from ..schemas.task import ApprovalRequest, TaskCreate, TaskDetail, TaskSummary
from ..security.custos_gate import CustosAuditLog, CustosApprovalStore, record_human_decision
from . import content_service, memory_index, preflight, sovereignty_service, task_service
from .orchestrator import PersonalAgentOrchestrator, decide
from .task_flow import create_task as create_task_flow

COMMAND_SCHEMA = "haxagon.command.v1"


class CommandError(Exception):
    """A command failed in a way the caller can act on."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class CommandNotFound(CommandError):
    def __init__(self, name: str) -> None:
        super().__init__("command_not_found", f"알 수 없는 명령입니다: {name}", 404)


class CommandInvalid(CommandError):
    def __init__(self, message: str, errors: list[dict] | None = None) -> None:
        super().__init__("invalid_arguments", message, 422)
        self.errors = errors or []


@dataclass(frozen=True)
class CommandSpec:
    """One named action: what it is called, what it takes, what it does."""

    name: str
    summary: str
    category: str
    input_model: type[BaseModel]
    handler: Callable[[Session, Any], tuple[str, dict[str, Any]]]
    side_effect: bool = False
    requires_approval: bool = False

    @property
    def input_schema(self) -> dict[str, Any]:
        return self.input_model.model_json_schema()

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "summary": self.summary,
            "category": self.category,
            "side_effect": self.side_effect,
            "requires_approval": self.requires_approval,
            "input_schema": self.input_schema,
        }

    def mcp_tool(self) -> dict[str, Any]:
        """The MCP ``tools/list`` shape: name, description, inputSchema."""
        return {
            "name": self.name,
            "description": self.summary,
            "inputSchema": self.input_schema,
        }


# --------------------------------------------------------------------------
# Argument models — small, explicit, and the same ones the routes use
# --------------------------------------------------------------------------
class NoArgs(BaseModel):
    model_config = {"extra": "forbid"}


class TaskIdArgs(BaseModel):
    model_config = {"extra": "forbid"}

    task_id: str = Field(min_length=1, max_length=64)


class TaskListArgs(BaseModel):
    model_config = {"extra": "forbid"}

    status: str | None = Field(default=None, max_length=32)
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class TaskDecideArgs(ApprovalRequest):
    task_id: str = Field(min_length=1, max_length=64)


class ContentIdArgs(BaseModel):
    model_config = {"extra": "forbid"}

    artifact_id: str = Field(min_length=1, max_length=64)


class FunnelQueryArgs(BaseModel):
    model_config = {"extra": "forbid"}

    content_id: str | None = Field(default=None, max_length=40)
    days: int | None = Field(default=None, ge=1, le=365)


class MemoryQueryArgs(BaseModel):
    model_config = {"extra": "forbid"}

    q: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=10, ge=1, le=100)
    task_id: str | None = Field(default=None, max_length=64)


# --------------------------------------------------------------------------
# Handlers — each one calls the service, never a copy of it
# --------------------------------------------------------------------------
def _task_preflight(db: Session, args: TaskCreate) -> tuple[str, dict]:
    clarification = preflight.check(args)
    return ("ok", {"clarification": clarification.as_dict()})


def _task_create(db: Session, args: TaskCreate) -> tuple[str, dict]:
    outcome = create_task_flow(db, args)
    if outcome.blocked is not None:
        raise CommandError("blocked_by_policy", outcome.blocked.message, 403)
    payload: dict[str, Any] = {
        "created": outcome.created,
        "message": outcome.message,
        "task": TaskDetail.model_validate(outcome.task).model_dump(mode="json")
        if outcome.task is not None
        else None,
        "clarification": outcome.clarification,
    }
    return ("created" if outcome.created else "needs_clarification", payload)


def _task_list(db: Session, args: TaskListArgs) -> tuple[str, dict]:
    if args.status:
        try:
            TaskStatus(args.status)
        except ValueError as exc:
            raise CommandInvalid(f"알 수 없는 상태: {args.status}") from exc
    tasks = task_service.list_tasks(db, status=args.status, limit=args.limit, offset=args.offset)
    return (
        "ok",
        {"tasks": [TaskSummary.model_validate(task).model_dump(mode="json") for task in tasks]},
    )


def _task_get(db: Session, args: TaskIdArgs) -> tuple[str, dict]:
    task = task_service.get_task(db, args.task_id)
    if task is None:
        raise CommandError("task_not_found", "과업을 찾을 수 없습니다.", 404)
    return ("ok", {"task": TaskDetail.model_validate(task).model_dump(mode="json")})


def _task_run(db: Session, args: TaskIdArgs) -> tuple[str, dict]:
    task = task_service.get_task(db, args.task_id)
    if task is None:
        raise CommandError("task_not_found", "과업을 찾을 수 없습니다.", 404)
    if task.status in {TaskStatus.APPROVED, TaskStatus.REJECTED}:
        raise CommandError("task_closed", "이미 종료된 과업입니다.", 409)
    task = PersonalAgentOrchestrator(db, task).run()
    return (
        "ok",
        {
            "ok": task.status is not TaskStatus.FAILED,
            "message": f"{task.current_stage} 단계 · {task.status.value}",
            "task": TaskDetail.model_validate(task).model_dump(mode="json"),
        },
    )


def _task_decide(db: Session, args: TaskDecideArgs) -> tuple[str, dict]:
    task = task_service.get_task(db, args.task_id)
    if task is None:
        raise CommandError("task_not_found", "과업을 찾을 수 없습니다.", 404)
    try:
        task = decide(db, task, decision=args.decision, note=args.note, approver=args.approver)
    except ValueError as exc:
        raise CommandError("task_not_awaiting", str(exc), 409) from exc
    record_human_decision(
        db,
        actor=args.approver,
        action="decide_task",
        resource=f"task:{task.id}",
        decision={"approve": "APPROVED", "reject": "REJECTED", "revision": "REVISION_REQUESTED"}[
            args.decision
        ],
        reason=args.note,
    )
    if args.decision == "revision":
        task = PersonalAgentOrchestrator(db, task).run()
    return ("ok", {"task": TaskDetail.model_validate(task).model_dump(mode="json")})


def _task_export(db: Session, args: TaskIdArgs) -> tuple[str, dict]:
    task = task_service.get_task(db, args.task_id)
    if task is None:
        raise CommandError("task_not_found", "과업을 찾을 수 없습니다.", 404)
    from ..models.task import _utcnow

    return (
        "ok",
        {
            "schema": "haxagon.task.v1",
            "exported_at": _utcnow().isoformat(),
            "task": TaskDetail.model_validate(task).model_dump(mode="json"),
        },
    )


def _content_generate(db: Session, args: ContentGenerateRequest) -> tuple[str, dict]:
    try:
        row = content_service.generate_content(db, args)
    except content_service.ContentPublishBlocked as exc:
        raise CommandError("gate_blocked", str(exc), 403) from exc
    return ("ok", {"artifact": content_service.to_response(row).model_dump(mode="json")})


def _content_get(db: Session, args: ContentIdArgs) -> tuple[str, dict]:
    row = content_service.get_artifact(db, args.artifact_id)
    if row is None:
        raise CommandError("content_not_found", "콘텐츠를 찾을 수 없습니다.", 404)
    return ("ok", {"artifact": content_service.to_response(row).model_dump(mode="json")})


def _content_publish(db: Session, args: ContentIdArgs) -> tuple[str, dict]:
    row = content_service.get_artifact(db, args.artifact_id)
    if row is None:
        raise CommandError("content_not_found", "콘텐츠를 찾을 수 없습니다.", 404)
    try:
        result = content_service.publish_content(db, args.artifact_id)
    except content_service.ContentNotFound as exc:
        raise CommandError("content_not_found", str(exc), 404) from exc
    except content_service.ContentDigestMismatch as exc:
        raise CommandError("digest_mismatch", str(exc), 422) from exc
    except content_service.ContentPolicyBlocked as exc:
        raise CommandError("policy_failed", str(exc), 422) from exc
    except content_service.ContentPublishBlocked as exc:
        raise CommandError("gate_blocked", str(exc), 403) from exc
    db.refresh(row)
    return (
        "ok",
        {
            "status": result["status"],
            "artifact": content_service.to_response(row).model_dump(mode="json"),
            "approval": content_service.approval_ref(result["approval"]).model_dump(mode="json")
            if result["approval"] is not None
            else None,
            "package": result["package"],
            "reused": bool(result.get("reused")),
        },
    )


def _content_preview(db: Session, args: NoArgs) -> tuple[str, dict]:
    result = content_service.preview_artifact(content_service.PREVIEW_REQUEST)
    return (
        "ok",
        {
            "stored": False,
            "preview": result["artifact"],
            "policy": result["verdict"],
            "grounding": content_service.citation_report(result["artifact"]),
        },
    )


def _content_funnel(db: Session, args: FunnelQueryArgs) -> tuple[str, dict]:
    return ("ok", content_service.funnel_summary(db, content_id=args.content_id, days=args.days))


def _memory_search(db: Session, args: MemoryQueryArgs) -> tuple[str, dict]:
    try:
        results, backend, total = memory_index.search(db, args.q, task_id=args.task_id, limit=args.limit)
    except ValueError as exc:
        raise CommandInvalid(str(exc)) from exc
    return ("ok", {"backend": backend, "total": total, "results": results})


def _audit_verify(db: Session, args: NoArgs) -> tuple[str, dict]:
    result = CustosAuditLog(db).verify()
    return (
        "ok",
        {"ok": result.ok, "entries": result.entries, "detail": result.detail, "head_hash": result.head_hash},
    )


def _approvals_pending(db: Session, args: NoArgs) -> tuple[str, dict]:
    pending = CustosApprovalStore(db).pending()
    return (
        "ok",
        {
            "pending": [
                {
                    "id": item.id,
                    "agent_id": item.agent_id,
                    "action": item.action,
                    "resource": item.resource,
                    "status": item.status,
                    "reason": item.reason,
                    "expires_at": item.expires_at.isoformat(),
                }
                for item in pending
            ]
        },
    )


def _system_meta(db: Session, args: NoArgs) -> tuple[str, dict]:
    from ..config import settings

    return (
        "ok",
        {
            "name": settings.app_name,
            "version": settings.version,
            "offline": not settings.llm_enabled,
            "engine": "hybrid" if settings.llm_enabled else "local",
            "auth_required": settings.auth_required,
            "sovereignty": sovereignty_service.get_preferences(db),
            "commands": len(COMMANDS),
        },
    )


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------
def _spec(*specs: CommandSpec) -> dict[str, CommandSpec]:
    return {spec.name: spec for spec in specs}


COMMANDS: dict[str, CommandSpec] = _spec(
    CommandSpec(
        "task.preflight",
        "과업을 실행하기 전에 모호한 부분만 질문으로 돌려줍니다. 아무것도 저장하지 않습니다.",
        "tasks",
        TaskCreate,
        _task_preflight,
    ),
    CommandSpec(
        "task.create",
        "과업을 만들고, 충분히 구체적이면 파이프라인을 시작합니다.",
        "tasks",
        TaskCreate,
        _task_create,
    ),
    CommandSpec("task.list", "과업 목록을 최신순으로 조회합니다.", "tasks", TaskListArgs, _task_list),
    CommandSpec("task.get", "과업 하나의 전체 기록을 조회합니다.", "tasks", TaskIdArgs, _task_get),
    CommandSpec("task.run", "저장된 과업의 파이프라인을 이어서 실행합니다.", "tasks", TaskIdArgs, _task_run),
    CommandSpec(
        "task.decide",
        "승인 대기 중인 과업을 승인·거절·수정 요청합니다. 사람의 결정입니다.",
        "tasks",
        TaskDecideArgs,
        _task_decide,
        requires_approval=True,
    ),
    CommandSpec("task.export", "과업 기록 전체를 portable JSON으로 내보냅니다.", "tasks", TaskIdArgs, _task_export),
    CommandSpec(
        "content.generate",
        "주제와 출처로 초안을 만들고 정책 검사를 실행합니다. 발행은 하지 않습니다.",
        "content",
        ContentGenerateRequest,
        _content_generate,
    ),
    CommandSpec("content.get", "콘텐츠 초안과 검사 결과를 조회합니다.", "content", ContentIdArgs, _content_get),
    CommandSpec(
        "content.publish",
        "발행 준비물을 요청합니다. 사람의 승인과 1회용 실행 증표가 필요합니다.",
        "content",
        ContentIdArgs,
        _content_publish,
        side_effect=True,
        requires_approval=True,
    ),
    CommandSpec(
        "content.preview",
        "고정된 예시로 이 서버의 엔진이 지금 만드는 결과를 확인합니다. 저장하지 않습니다.",
        "content",
        NoArgs,
        _content_preview,
    ),
    CommandSpec("content.funnel", "5단계 퍼널의 집계를 조회합니다.", "content", FunnelQueryArgs, _content_funnel),
    CommandSpec("memory.search", "축적된 과업 기억을 검색합니다.", "memory", MemoryQueryArgs, _memory_search),
    CommandSpec(
        "governance.audit.verify",
        "감사 로그 해시 체인 전체를 검증합니다.",
        "governance",
        NoArgs,
        _audit_verify,
    ),
    CommandSpec(
        "governance.approvals.list",
        "사람의 결정을 기다리는 승인 목록입니다.",
        "governance",
        NoArgs,
        _approvals_pending,
    ),
    CommandSpec("system.meta", "서버 구성과 사용 가능한 명령 수를 확인합니다.", "system", NoArgs, _system_meta),
)


def names() -> list[str]:
    return sorted(COMMANDS)


def get_spec(name: str) -> CommandSpec:
    spec = COMMANDS.get(name)
    if spec is None:
        raise CommandNotFound(name)
    return spec


def catalogue() -> list[dict[str, Any]]:
    return [COMMANDS[name].describe() for name in names()]


def mcp_tools() -> list[dict[str, Any]]:
    return [COMMANDS[name].mcp_tool() for name in names()]


def execute(db: Session, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate the arguments, run the handler, and answer in one envelope."""
    spec = get_spec(name)
    started = time.perf_counter()
    try:
        args = spec.input_model.model_validate(arguments or {})
    except ValidationError as exc:
        errors = [
            {"loc": list(error.get("loc", ())), "msg": error.get("msg", ""), "type": error.get("type", "")}
            for error in exc.errors()
        ]
        raise CommandInvalid(
            "인자가 명령의 스키마와 맞지 않습니다: "
            + ", ".join("/".join(str(part) for part in item["loc"]) + " " + item["msg"] for item in errors[:3]),
            errors,
        ) from exc

    status, result = spec.handler(db, args)
    return {
        "ok": True,
        "schema": COMMAND_SCHEMA,
        "command": spec.name,
        "status": status,
        "side_effect": spec.side_effect,
        "result": result,
        "error": None,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }


__all__ = [
    "COMMANDS",
    "COMMAND_SCHEMA",
    "CommandError",
    "CommandInvalid",
    "CommandNotFound",
    "CommandSpec",
    "catalogue",
    "execute",
    "get_spec",
    "mcp_tools",
    "names",
]
