"""CLI adapter. Offline reads never fall through to the transport."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TypeVar

from ..private import Record, local_file
from ..snapshot import planning, results
from . import bundle, controller, ledger

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)
ACTIONS = (
    "plan",
    "apply",
    "runner",
    "runs",
    "status",
    "receipt",
    "events",
    "logs",
    "reconcile",
    "cancel",
    "sync",
    "artifacts",
    "summary",
)


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    for name in ACTIONS:
        help_text = (
            "offline"
            if name in ("plan", "runs", "summary")
            else "offline by default, --refresh uses SSH"
            if name in ("events", "status", "receipt")
            else "offline bundle or authorized SSH inspection"
            if name == "runner"
            else "requires interactive SSH authorization"
        )
        p = commands.add_parser(name, help=help_text)
        if name == "runner":
            actions = p.add_subparsers(dest="operation", required=True)
            build = actions.add_parser("bundle")
            build.add_argument("--snapshot", action="store_true", help="build p03.1")
            build.add_argument(
                "--directory", type=Path, help="save into an existing local directory"
            )
            build.add_argument("--json", action="store_true")
            p = actions.add_parser("inspect")
            p.add_argument("--snapshot", action="store_true", help="inspect p03.1")
            p.add_argument(
                "--record-transport",
                action="store_true",
                help="strict private evidence for p03.1 inspection",
            )
            p.add_argument("--host", required=True)
        elif name == "runs":
            p.add_argument("operation", choices=["list"])
        elif name == "plan":
            p.add_argument(
                "--snapshot", action="store_true", help="preview selected Git project files"
            )
            p.add_argument("path", type=Path)
        elif name == "apply":
            p.add_argument("plan")
            p.add_argument("--confirm", required=True)
        else:
            p.add_argument("run")
            if name == "sync":
                p.add_argument("--blocks", type=int, default=4, help="1-16 blocks per stream")
            if name in ("events", "status", "receipt"):
                p.add_argument(
                    "--refresh", action="store_true", help="connect to the original host"
                )
            elif name == "logs":
                p.add_argument("--stream", choices=("stdout", "stderr"), default="stdout")
                p.add_argument("--offset", type=int, default=0)
                p.add_argument("--limit", type=int, default=4096)
        p.add_argument("--json", action="store_true")


def execute(a: argparse.Namespace) -> tuple[Record, int]:
    home = local_file(a.home)
    if a.action == "runner":
        if a.operation == "bundle":
            return bundle.build(a.directory, snapshot=a.snapshot), 0
        return controller.inspect(home, a.host, snapshot=a.snapshot), 0
    if a.action == "plan":
        if a.snapshot:
            return planning.plan(home, a.path), 0
        return controller.plan(home, a.path), 0
    if a.action == "summary":
        return results.summary(home, a.run), 0
    if a.action in ("sync", "artifacts"):
        return results.synchronize(home, a.run, a.action, getattr(a, "blocks", 4))
    if a.action == "apply":
        return controller.apply(home, a.plan, a.confirm)
    if a.action == "runs":
        return dict(runs=ledger.runs(home)), 0
    if a.action in ("status", "receipt", "events") and not a.refresh:
        return dict(run=ledger.view(home, a.run, events=a.action != "status")), 0
    if a.action == "logs":
        return controller.query(
            home, a.run, "logs", stream=a.stream, offset=a.offset, limit=a.limit
        )
    return controller.query(home, a.run, a.action)
