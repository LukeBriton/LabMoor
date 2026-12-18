"""Offline queue and separate production CPU commands."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TypeVar

from ..private import Record
from . import authority, placement, production, queue, recovery

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    cpu = commands.add_parser(
        "cpu", help="explicit production CPU execution on a frozen queue item"
    )
    ops = cpu.add_subparsers(dest="operation", required=True)
    for name, help_text in (
        ("authorize", "approve the private site capability for one Run, offline"),
        ("revoke", "revoke this Run's local CPU capability"),
        ("plan", "review fresh evidence and prepare a single execution, offline"),
        ("apply", "approve one upload and submission over SSH"),
        ("status", "show offline queue, approvals and connection charges"),
        ("history", "read one recorded Attempt, including archived evidence"),
        ("abort", "fence a PREPARING sender locally, possible residual files"),
        ("reconcile", "request the original Attempt receipt via SSH"),
        ("cancel", "request cancellation of the verified direct child via SSH"),
        ("sync", "continue bounded stdout and stderr downloads via SSH"),
        ("artifacts", "retrieve approved terminal artifacts via SSH"),
        ("residuals", "list offline candidates only, no remote inspection or cleanup"),
    ):
        cmd = ops.add_parser(name, help=help_text, description=help_text)
        cmd.add_argument("key", metavar="RUN")
        cmd.add_argument("--json", action="store_true")
        if name == "authorize":
            cmd.add_argument("file", type=Path)
        if name == "apply":
            cmd.add_argument("--confirm", required=True, help="exact CPU plan SHA-256")
        if name in ("history", "abort", "reconcile", "cancel", "sync", "artifacts"):
            cmd.add_argument("--attempt", required=True, help="Attempt UUID")
        if name == "sync":
            cmd.add_argument(
                "--blocks", type=int, default=1, choices=range(1, 5), help="per stream"
            )
    parser = commands.add_parser("queue", help="offline multi-host planning and local queue")
    actions = parser.add_subparsers(dest="operation", required=True)
    for name, help_text in (
        (
            "plan",
            "preview explicit Git inputs and rank hosts using cached or synthetic observations",
        ),
        ("replan", "preview an eligible new host or device choice for the same frozen Run"),
        ("revise", "approve a replacement placement before any execution intent"),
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
        if name == "replan":
            cmd.add_argument("--host", required=True)
        if name in ("reserve", "enqueue", "revise"):
            cmd.add_argument("--confirm", required=True, help="approved plan SHA-256")
        if name == "reserve":
            cmd.add_argument(
                "--number", type=int, required=True, help="next attempt number, starting at 1"
            )
        if name in ("release", "hold"):
            cmd.add_argument("--attempt", required=True, help="current attempt UUID")


def cpu(a: argparse.Namespace) -> Record:
    home, run, op = a.home, a.key, a.operation
    if op == "authorize":
        return authority.authorize(home, run, a.file)
    if op == "revoke":
        return authority.revoke(home, run)
    if op == "plan":
        return production.prepare(home, run)
    if op == "apply":
        return production.apply(home, run, a.confirm)
    if op == "status":
        return recovery.status(home, run)
    if op == "history":
        return recovery.history(home, run, a.attempt)
    if op == "residuals":
        return recovery.residuals(home, run)
    if op == "abort":
        return recovery.abort(home, run, a.attempt)
    return recovery.execute(home, run, a.attempt, op, getattr(a, "blocks", 1))


def execute(a: argparse.Namespace) -> tuple[Record, int]:
    if a.action == "cpu":
        return cpu(a), 0
    home = a.home
    op = a.operation
    if op == "plan":
        body = queue.preview(home, a.file, a.observations)
    elif op == "replan":
        body = placement.preview(home, a.key, a.host)
    elif op == "revise":
        body = placement.approve(home, a.key, a.confirm)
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
    return dict(
        queue_version=1,
        execution=body.get("queue_cpu", {}).get("execution", "not_submitted"),
        **body,
    ), 0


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
        if "prior_target" in plan:
            print("Replaces", plan["prior_target"]["host"], *plan["prior_target"]["devices"])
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
        if item.get("queue_cpu"):
            print("CPU execution", item["queue_cpu"]["execution"])
        if item.get("local_fixture"):
            print("Local fixture execution", item["local_fixture"]["execution"])
        if item.get("required_action"):
            print(item["required_action"])
    if body.get("items") == []:
        print("Queue empty.")
