"""A command line over the same registry the web UI uses.

    python -m backend.cli list
    python -m backend.cli describe content.publish
    python -m backend.cli run task.list '{"limit": 5}'
    python -m backend.cli run memory.search '{"q": "배포"}'

It opens the same SQLite file as the app and calls
:func:`backend.services.command_bus.execute`. Nothing here re-implements a
command, so a CLI result and a UI result cannot disagree.

Exit codes: 0 success, 1 command error (the envelope is printed either way),
2 bad usage. That is enough for a shell script or a cron job to branch on
without parsing English.
"""

from __future__ import annotations

import argparse
import json
import sys

from .database import SessionLocal, init_db
from .services import command_bus


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="haxagon", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)

    sub.add_parser("list", help="사용 가능한 명령 목록")
    describe = sub.add_parser("describe", help="한 명령의 스키마")
    describe.add_argument("command")
    run = sub.add_parser("run", help="명령 실행")
    run.add_argument("command")
    run.add_argument("arguments", nargs="?", default="{}", help="JSON 객체")

    args = parser.parse_args(argv)

    if args.action == "list":
        _print({"ok": True, "count": len(command_bus.COMMANDS), "commands": command_bus.names()})
        return 0

    if args.action == "describe":
        try:
            spec = command_bus.get_spec(args.command)
        except command_bus.CommandNotFound as exc:
            _print({"ok": False, "error": {"code": exc.code, "message": exc.message}})
            return 2
        _print({"ok": True, "command": spec.describe()})
        return 0

    try:
        arguments = json.loads(args.arguments or "{}")
    except json.JSONDecodeError as exc:
        _print({"ok": False, "error": {"code": "invalid_json", "message": str(exc)}})
        return 2
    if not isinstance(arguments, dict):
        _print({"ok": False, "error": {"code": "invalid_json", "message": "인자는 JSON 객체여야 합니다."}})
        return 2

    init_db()
    session = SessionLocal()
    try:
        envelope = command_bus.execute(session, args.command, arguments)
    except command_bus.CommandError as exc:
        _print(
            {
                "ok": False,
                "command": args.command,
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    **({"errors": exc.errors} if isinstance(exc, command_bus.CommandInvalid) else {}),
                },
            }
        )
        return 1
    finally:
        session.close()
    _print(envelope)
    return 0 if envelope.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    sys.exit(main())
