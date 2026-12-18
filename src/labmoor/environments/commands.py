"""Controller-only environment commands."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TypeVar

from ..private import Record, require
from . import observe, records, spec, workflow

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)
ACTIONS = ("associate", "build", "validate", "reuse")


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    parser = commands.add_parser("env", help="local environment evidence and resource checks")
    actions = parser.add_subparsers(dest="operation", required=True)
    for command in ("target", "discover", "inspect", "plan", *ACTIONS, "ready", "drift"):
        p = actions.add_parser(command)
        p.add_argument("--json", action="store_true")
        if command not in ("target", "inspect"):
            p.add_argument("file", type=Path, help="private environment TOML")
        if command == "plan":
            p.add_argument("--action", dest="intent", choices=ACTIONS, required=True)
            p.add_argument("--compare", help="independent validated build for E3")
        if command in ("plan", "inspect", "ready", "drift"):
            p.add_argument("--record", required=command in ("inspect", "drift"))
        if command == "ready":
            p.add_argument("--expect", help="require this prior environment/resource binding")
        if command in ACTIONS:
            p.add_argument("--confirm", required=True, help="plan digest, followed by TTY approval")


def execute(a: argparse.Namespace) -> tuple[Record, int]:
    action = a.operation
    home = a.home
    if action == "target":
        return dict(target=observe.target(), controller=observe.local_identity()), 0
    if action == "inspect":
        return dict(
            record=a.record, history=records.load(workflow.private_store(home), "results", a.record)
        ), 0
    if action == "discover":
        row = workflow.sample(home, spec.load(a.file), None)
        if row["errors"]:
            return dict(
                observation=row, error=dict(code="OBSERVATION_INCOMPLETE", reasons=row["errors"])
            ), 6
        return dict(observation=row), 0
    if action == "plan":
        body = workflow.plan(home, a.file, a.intent, a.record, a.compare)
        return body, 3 if "error" in body else 0
    if action in ACTIONS:
        body = workflow.apply(home, a.file, action, a.confirm)
        return body, 5 if "error" in body else 0
    require(action in ("ready", "drift"), "INVALID_ACTION")
    body = workflow.assess(home, a.file, a.record, getattr(a, "expect", None))
    if body["reasons"] and (action == "ready" or body["drift"] or body["observed"]["errors"]):
        return dict(**body, error=dict(code="NOT_READY" if action == "ready" else "DRIFT")), 3
    return body, 0
