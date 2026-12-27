"""CLI adapter for the opt-in local controller. Machine-readable and silent on credentials."""

from __future__ import annotations

import argparse
import http.client
import sqlite3
import sys
import webbrowser
from pathlib import Path
from typing import TypeVar

from .. import __version__
from ..private import Problem, Record, encode, require
from . import (
    API,
    READABLE,
    SCHEMA,
    TARGET,
    client,
    identity,
    lifecycle,
    operations,
    plan_watch,
    records,
    review_history,
    screening,
    series_cli,
    store,
    trainer_cli,
)

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    cli = commands.add_parser("controller", help="persistent, isolated local CPU studies")
    cli.add_argument("--home", type=Path, dest="root", help="explicit isolated controller root")
    cli.add_argument("--json", action="store_true", help="JSON output (default)")
    sub = cli.add_subparsers(dest="operation", required=True)
    series_cli.register(sub)
    for name in (
        "capabilities",
        *trainer_cli.CONVERTERS,
        "init",
        "start",
        "serve",
        "status",
        "doctor",
        "diagnostics",
        "backup",
        "verify-backup",
        "restore",
        "continuation",
        "report-save",
        "reports",
        "report",
        "report-series",
        "report-export",
        "report-paired",
        "report-screen",
        "plan-watch",
        "race-preview",
        "race-start",
        "race-close",
        "races",
        "race",
        "open",
        "revisit",
        "pause",
        "resume",
        "drain",
        "stop",
        "restart",
        "health",
        "register",
        "projects",
        "draft",
        "plans",
        "approve",
        "review-request",
        "review-close",
        "templates",
        "template-save",
        "template-apply",
        "enqueue",
        "tasks",
        "task",
        "events",
        "compare",
        "cancel",
        "schedule",
        "grants",
        "grant",
        "revoke",
        "mcp",
    ):
        op = sub.add_parser(name)
        op.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
        if name in trainer_cli.CONVERTERS:
            trainer_cli.setup(op, name)
        if name in operations.WRITES and name != "stop":
            op.add_argument(
                "--request",
                required=name in ("race-start", "race-close"),
                help="stable 32-hex request ID for this decision",
            )
        if name in ("race-preview", "race-start", "races"):
            op.add_argument("--project", required=True)
        if name in ("race-preview", "race-start"):
            op.add_argument("--seeds", type=int, nargs="+", required=True)
            op.add_argument("--rates", type=int, nargs="+", required=True, help="thousandths")
            op.add_argument("--epochs", type=int, nargs="+", required=True, help="per-round limits")
            op.add_argument("--metric", required=True, choices=screening.METRICS)
            op.add_argument(
                "--target", type=int, help="stop after a round meets this target, in thousandths"
            )
        if name == "race-start":
            op.add_argument("--reviewed", required=True)
        if name in ("race-close", "race"):
            op.add_argument("--race", required=True)
        if name == "race-close":
            op.add_argument("--revision", type=int, required=True)
        if name == "races":
            op.add_argument("--before", type=int)
            op.add_argument("--limit", type=int)
        if name == "backup":
            op.add_argument("--output", type=Path, required=True)
        if name in ("restore", "verify-backup"):
            op.add_argument("--file", type=Path, required=True)
            op.add_argument("--sha256", required=True)
        if name == "restore":
            op.add_argument("--dry-run", action="store_true")
        if name == "init":
            op.add_argument(
                "--capacity", type=int, default=1, help="1–4 concurrent local CPU processes"
            )
        if name in ("open", "revisit"):
            op.description = (
                "Replace the browser pairing. All earlier tabs and remembered access will expire."
                if name == "open"
                else "Return to the remembered browser without replacing an existing pairing."
            )
            op.add_argument("--no-browser", action="store_true")
        if name in ("templates", "template-save", "template-apply"):
            op.add_argument("--template", required=name == "template-apply")
        if name in ("template-save", "template-apply"):
            op.add_argument("--head", required=name == "template-apply")
        if name == "template-save":
            op.add_argument("--name")
            op.add_argument("--plan", required=True)
            op.add_argument("--digest", required=True)
            op.add_argument("--revision", type=int, required=True)
        if name == "template-apply":
            op.add_argument("--version", type=int, required=True)
            op.add_argument("--digest", required=True)
            op.add_argument("--seeds", type=int, nargs="+")
            op.add_argument("--rates", type=int, nargs="+", help="thousandths")
            op.add_argument("--epochs", type=int)
            op.add_argument("--priority", type=int)
        if name == "templates":
            op.add_argument("--project")
            op.add_argument("--before", type=int)
            op.add_argument("--limit", type=int)
        if name == "register":
            op.add_argument("--name", required=True)
        if name in ("draft", "grant", "plans", "tasks", "events", "reports"):
            op.add_argument("--project", required=name in ("draft", "grant"))
        if name in ("plans", "tasks", "reports", "grants"):
            op.add_argument("--before", type=int)
        if name in ("task", "events", "report-series"):
            op.add_argument("--after", type=int)
        if name == "events":
            op.add_argument("--latest", action="store_true", help="most recent page")
            op.add_argument("--milestones", action="store_true", help="omit per-epoch updates")
        if name in ("task", "tasks", "events", "plans", "report-series", "reports", "grants"):
            op.add_argument("--limit", type=int)
        if name == "draft":
            op.add_argument("--seeds", type=int, nargs="+", required=True)
            op.add_argument("--rates", type=int, nargs="+", required=True, help="thousandths")
        if name in ("draft", "continuation"):
            op.add_argument("--epochs", type=int, required=True, help="absolute final epoch")
            op.add_argument("--priority", type=int)
        if name == "draft":
            op.add_argument("--after", help="task which must succeed first")
        if name == "plans":
            op.add_argument("--plan", help="one exact plan ID")
            op.add_argument("--review-state", choices=review_history.STATES)
        if name == "review-request":
            op.add_argument("--intent", choices=review_history.INTENTS, required=True)
        if name == "review-close":
            op.add_argument("--decision", choices=("DECLINE", "WITHDRAW"), required=True)
            op.add_argument("--reason", choices=review_history.REASONS, required=True)
        if name in ("approve", "enqueue", "review-request", "review-close", "grant"):
            op.add_argument(
                "--revision",
                type=int,
                required=name.startswith("review-"),
                help="displayed review revision, for grants only with submit",
            )
        if name in ("approve", "enqueue", "review-request", "review-close"):
            op.add_argument("--plan", required=True)
            op.add_argument("--digest", required=True, help="exact reviewed grid digest")
        if name == "report-paired":
            op.add_argument("--epochs", type=int, required=True)
            op.add_argument("--baseline", type=int, required=True, help="rate in thousandths")
            op.add_argument("--candidate", type=int, required=True, help="rate in thousandths")
        if name == "report-screen":
            op.add_argument("--epochs", type=int, required=True)
            op.add_argument("--metric", choices=screening.METRICS, required=True)
            op.add_argument("--top", type=int, required=True, help="keep ties at the cutoff")
            op.add_argument("--seeds", type=int, nargs="+", help="new seeds for replication")
        if name in ("report", "report-series", "report-export", "report-paired", "report-screen"):
            op.add_argument("--report", required=True)
        if name == "tasks":
            op.add_argument("--plan", help="only tasks from this exact plan")
            op.add_argument("--state", choices=records.STATES)
            op.add_argument("--held", action="store_true", default=None)
        if name == "schedule":
            op.add_argument("--revision", type=int, required=True)
            op.add_argument("--priority", type=int, required=True)
            disposition = op.add_mutually_exclusive_group(required=True)
            disposition.add_argument("--hold", action="store_true", dest="held")
            disposition.add_argument("--release", action="store_false", dest="held")
        if name in ("task", "cancel", "report-series", "continuation", "schedule"):
            op.add_argument("--task", required=True)
        if name in ("compare", "report-save"):
            op.add_argument("--tasks", nargs="+", required=True)
        if name in ("plan-watch", "grant"):
            watching = name == "plan-watch"
            op.add_argument("--plan", required=watching, help="one plan ID for submit or watch")
            op.add_argument(
                "--digest",
                required=watching,
                help="plan digest, report SHA-256 or reviewed search digest",
            )
            op.add_argument("--metric", choices=plan_watch.METRICS, required=watching)
            op.add_argument("--threshold", type=int, required=watching, help="goal in thousandths")
        if name == "grant":
            op.add_argument(
                "--role",
                choices=("read", "prepare", "execute", "submit", "report", "watch", "race"),
                required=True,
            )
            op.add_argument("--report", help="required only for a frozen report grant")
            op.add_argument("--race", help="required only to observe one search")
            op.add_argument("--approved-until", help="require the displayed approval expiry")
            op.add_argument("--seconds", type=int, required=True)
        if name in ("mcp", "revoke"):
            op.add_argument("--grant", required=True)
        if name == "mcp":
            op.add_argument("--legacy", action="store_true", help="require initialize handshake")


def capabilities() -> Record:
    from ..agent import controller
    from . import (
        cohort,
        file_preview,
        lightning_csv,
        race_observer,
        race_rules,
        selection,
        tensorboard_events,
        training,
    )

    return dict(
        api=API,
        schema=SCHEMA,
        target=TARGET,
        version=__version__,
        build=identity.build(),
        source=training.source(),
        automatic_migration=False,
        offline_backup_schemas=list(READABLE),
        operator_features=[
            "continuation",
            "local-report-1",
            "local-backup-1",
            "local-diagnostics-1",
            "local-schedule-1",
            "local-paired-1",
            "approved-plan-grant-1",
            "local-measurements-1",
            "local-maintenance-1",
            "browser-revisit-1",
            "frozen-report-grant-1",
            "grant-pages-1",
            "local-alignment-1",
            "plan-review-1",
            "grid-templates-1",
            screening.FORMAT,
            "trainer-history-1",
            plan_watch.FORMAT,
            cohort.FORMAT,
            selection.FORMAT,
            race_rules.FORMAT,
            race_observer.FORMAT,
            lightning_csv.FORMAT,
            file_preview.FEATURE,
            tensorboard_events.FORMAT,
        ],
        remote=False,
        queue=operations.MAX_QUEUE,
        mcp={
            role: [item["name"] for item in controller.menu(role)]
            for role in ("read", "prepare", "execute", "submit", "report", "watch", "race")
        },
    )


def execute(args: argparse.Namespace) -> Record:
    name = args.operation
    if name == "capabilities":
        return dict(capabilities=capabilities())
    if name in trainer_cli.CONVERTERS:
        return trainer_cli.run(args)
    if name == "verify-backup":
        from . import backup

        return backup.verify(args.file, args.sha256)
    require(args.root is not None, "EXPLICIT_ROOT_REQUIRED", 3)
    home = identity.location(args.root)
    if name.startswith("series-"):
        return series_cli.execute(home, args)
    if name in ("backup", "restore"):
        from . import backup

        if name == "backup":
            return backup.export(home, args.output)
        return backup.restore(home, args.file, args.sha256, dry_run=args.dry_run)
    if name == "init":
        root = store.initialize(home, args.capacity)
        return dict(controller=root.id, target=TARGET, capacity=root.capacity, schema=SCHEMA)
    if name == "serve":
        lifecycle.serve(home)
        return dict(service="STOPPED")
    if name == "open":
        return lifecycle.open_page(home, browser=not args.no_browser)
    if name == "revisit":
        return lifecycle.revisit(home, browser=not args.no_browser)
    if name == "doctor":
        root = identity.load(home, accept_previous=True)
        return dict(
            installation=capabilities(),
            ledger=store.offline(root),
            status=lifecycle.status(home)
            if root.schema == SCHEMA
            else dict(service="OFFLINE_ONLY"),
        )
    if name in ("start", "status", "stop", "restart"):
        return {
            "start": lifecycle.start,
            "status": lifecycle.status,
            "stop": lifecycle.stop,
            "restart": lifecycle.restart,
        }[name](home)
    params = {
        k: v
        for k, v in vars(args).items()
        if k not in {"action", "home", "root", "operation", "json"} and v is not None
    }
    if name in ("race-preview", "race-start"):
        params["target"] = args.target
    if name in operations.WRITES:
        params.setdefault("request", identity.new_id())
        args.request = params["request"]
    response = client.call(home, name, params)
    if "request" in params:
        response["request"] = params["request"]
    return response


def run(args: argparse.Namespace) -> int:
    if args.operation == "mcp":
        from ..agent import controller

        if args.root is None:
            return 3
        return controller.run(
            args.root, args.grant, sys.stdin.buffer, sys.stdout.buffer, legacy=args.legacy
        )
    try:
        result = execute(args)
    except (
        Problem,
        OSError,
        sqlite3.Error,
        ValueError,
        RuntimeError,
        webbrowser.Error,
        http.client.HTTPException,
    ) as exc:
        error = exc if isinstance(exc, Problem) else Problem("LOCAL_IO", 5)
        record: Record = dict(ok=False, error=dict(code=error.code))
        if getattr(args, "request", None):
            try:
                record["request"] = identity.identifier(args.request)
            except Problem:
                pass
        print(encode(record).decode())
        return error.status
    print(encode(dict(ok=True, **result)).decode())
    return 0
