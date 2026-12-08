"""The command surface: what can be done, and doing it.

``GET  /api/commands``        the registry, with each command's JSON Schema
``GET  /api/commands/tools``  the same registry as MCP tool definitions
``POST /api/commands/execute`` run one command by name

The list is public because it is documentation, not data: it says which actions
exist and what they take. Executing one is protected exactly like the route it
wraps — the same token, the same gate.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..security.auth import require_api_auth
from ..services import command_bus

router = APIRouter(prefix="/api/commands", tags=["commands"])


class ExecuteRequest(BaseModel):
    model_config = {"extra": "forbid"}

    command: str = Field(min_length=1, max_length=80, examples=["task.list"])
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get("")
def list_commands() -> dict[str, Any]:
    """Every action, its schema, and whether it changes anything."""
    return {
        "ok": True,
        "schema": command_bus.COMMAND_SCHEMA,
        "count": len(command_bus.COMMANDS),
        "commands": command_bus.catalogue(),
    }


@router.get("/tools")
def list_tools() -> dict[str, Any]:
    """The registry as MCP ``tools/list`` entries."""
    return {"ok": True, "tools": command_bus.mcp_tools()}


@router.post("/execute", dependencies=[Depends(require_api_auth)])
def execute_command(
    payload: ExecuteRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        envelope = command_bus.execute(db, payload.command, payload.arguments)
    except command_bus.CommandError as exc:
        response.status_code = exc.status
        return {
            "ok": False,
            "schema": command_bus.COMMAND_SCHEMA,
            "command": payload.command,
            "status": "error",
            "result": None,
            "error": {
                "code": exc.code,
                "message": exc.message,
                **({"errors": getattr(exc, "errors", [])} if isinstance(exc, command_bus.CommandInvalid) else {}),
            },
        }
    if envelope["status"] == "needs_clarification":
        # 202: nothing ran, and the answer is a question. The status line says
        # the same thing the body does, so a client that only reads the code
        # cannot mistake it for a completed action.
        response.status_code = 202
    return envelope


@router.get("/{name}")
def describe(name: str) -> dict[str, Any]:
    try:
        spec = command_bus.get_spec(name)
    except command_bus.CommandNotFound as exc:
        raise HTTPException(404, exc.message) from exc
    return {"ok": True, "command": spec.describe()}
