"""CLI adapter for the local queue. No transport operations."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TypeVar

from ..private import Record
from . import queue

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    parser = commands.add_parser("queue", help="offline multi-host planning and local queue")
    actions = parser.add_subparsers(dest="operation", required=True)
    for name, help_text in (
        (
            "plan",
            "preview explicit Git inputs and rank hosts using cached or synthetic observations",
        ),
        ("explain", "show the original plan and its decision reasons"),
        ("enqueue", "approve and freeze one plan locally, requires an interactive terminal"),
        ("list", "list local queue items"),
        ("show", "inspect a frozen run and its last local check"),
        ("reconcile", "recheck local observations and frozen inputs, never contact a node"),
        ("reserve", "manually claim one local attempt after recheck, never submit"),
        ("release", "close a known unsent local attempt without restoring its budget"),
        ("hold", "quarantine an ambiguous attempt on its original host"),
        ("cancel", "cancel a local queue item before submission"),
    ):
        cmd = actions.add_parser(name, help=help_text, description=help_text)
        cmd.add_argument("--json", action="store_true")
        if name == "plan":
            cmd.add_argument("file", type=Path)
            cmd.add_argument(
                "--observations", type=Path, help="synthetic JSON only, default P01 caches"
            )
        elif name != "list":
            cmd.add_argument("key", metavar="PLAN" if name in ("enqueue", "explain") else "RUN")
        if name in ("reserve", "enqueue"):
            cmd.add_argument("--confirm", required=True, help="approved plan SHA-256")
        if name == "reserve":
            cmd.add_argument(
                "--number", type=int, required=True, help="next attempt number, starting at 1"
            )
        if name in ("release", "hold"):
            cmd.add_argument("--attempt", required=True, help="current attempt UUID")


def execute(a: argparse.Namespace) -> tuple[Record, int]:
    home = a.home
    op = a.operation
    if op == "plan":
        body = queue.preview(home, a.file, a.observations)
    elif op == "explain":
        body = queue.explain(home, a.key)
    elif op == "list":
        body = queue.listing(home)
    elif op == "show":
        body = queue.show(home, a.key)
    elif op == "enqueue":
        body = queue.enqueue(home, a.key, a.confirm)
    elif op == "reserve":
        body = queue.reserve(home, a.key, a.number, a.confirm)
    elif op == "reconcile":
        body = queue.reconcile(home, a.key)
    else:
        body = queue.manage(home, a.key, op, getattr(a, "attempt", None))
    return dict(queue_version=1, execution="not_submitted", **body), 0


def display(body: Record) -> None:
    print("Local queue only. No remote dispatch.")
    if "plan" in body:
        plan = body["plan"]
        print("Plan", plan["plan_id"], plan["observation_source"], "expires", plan["expires_at"])
        print("Digest", body["plan_digest"])
        for row in plan["candidates"]:
            print(
                row["host"],
                row["status"],
                row["observed_at"] or "unobserved",
                *row["blocked"],
                *row["waiting"],
                *row["target"]["devices"],
            )
        selected = plan["selected"]
        print("Selected", selected["host"] if selected else "none", plan["selection_reason"])
        print("Dispatch blocked", *plan["dispatch_blocks"])
        return
    for item in body.get("items", [body]):
        print(
            item["run_id"],
            item["status"],
            item["target"]["host"],
            f"{item['attempts_used']}/{item['max_attempts']} attempts",
            *item.get("blocked", []),
            *item.get("waiting", []),
        )
        if item.get("attempts"):
            print("Latest attempt", item["attempts"][-1]["attempt_id"])
        if item.get("local_fixture"):
            print("Local fixture execution", item["local_fixture"]["execution"])
        if item.get("required_action"):
            print(item["required_action"])
    if body.get("items") == []:
        print("Queue empty.")
