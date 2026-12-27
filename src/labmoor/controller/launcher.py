"""Bound local CPU entry. Never pass desktop arguments to the general CLI."""

from __future__ import annotations

import json
from pathlib import Path

from .. import installation
from ..private import Problem, require
from . import lifecycle

OPTIONS = ("--check", "--no-open", "--status", "--stop", "--manage")


def run(app: Path, pin: str, args: list[str]) -> int:
    if args and (len(args) != 1 or args[0] not in OPTIONS):
        raise SystemExit("Only --check, --no-open, --status, --stop or --manage is supported.")
    try:
        home, report, link, local = installation.audit(app, pin)
        if link["format"] != "local-cpu-2" or local is None:
            raise Problem("INCOMPATIBLE", 3)
        if args == ["--check"]:
            print(json.dumps(report, sort_keys=True))
            return 0
        if args == ["--manage"]:
            from . import desktop, maintenance

            desktop.run(maintenance.Center(home, link["controller"], report))
            return 0
        if args == ["--status"]:
            from ..cli import main

            return main(["controller", "--home", str(home), "status"])
        stopping = args == ["--stop"]
        if stopping or local["service"] != "STOPPED":
            status = lifecycle.status(home)
            require(status["service"] != "UNCONFIRMED", "RECOVERY_REQUIRED", 3)
        else:
            status = lifecycle.start(home, expected=local["review"])
        require(status["service"] == "ONLINE", "SERVICE_UNAVAILABLE", 4)
        require(status["controller"] == link["controller"], "CONTROLLER_CHANGED", 3)
        require(status["build"] == report["build"], "DIFFERENT_BUILD", 3)
        if stopping:
            result = lifecycle.stop(home, expected=status)
            print(json.dumps(dict(result, ok=True), sort_keys=True))
            return 0
        opened = lifecycle.open_page(home, browser=not args, expected=status, reuse=not args)
        if not opened["opened"] and "return_url" in opened:
            print("Use the remembered browser profile:", opened["return_url"])
            print("To replace the pairing, choose Re-pair in the manager or run --no-open.")
        elif not opened["opened"]:
            print("Open within 3 min under the controller root:", opened["launcher"])
        return 0
    except Problem as exc:
        raise SystemExit("Local controller unavailable. " + exc.code) from None
    except Exception:
        raise SystemExit("Invalid installation or private controller.") from None
