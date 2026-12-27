"""Typed projections shared by all clients. A grant is filtered before paging or counting."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from .. import __version__
from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import API, TARGET, identity, permits, series, store
from .identity import OPERATOR, fields, identifier, number
from .store import DB, Store

READ = {"health", "projects", "plans", "tasks", "task", "events", "compare"}
SHARED = {"shared-summary", "shared-series", "shared-paired"}
WATCH = {"watch-status", "watch-curve"}
MANAGE = {"pause", "resume", "drain", "stop"}
STATES = (
    "QUEUED",
    "RUNNING",
    "CANCEL_REQUESTED",
    "CANCELLED",
    "SUCCEEDED",
    "FAILED",
    "INTERRUPTED",
    "BLOCKED",
)
PENDING = ("QUEUED", "RUNNING", "CANCEL_REQUESTED")


@dataclass(frozen=True)
class Scope:
    actor: str = OPERATOR
    role: str = OPERATOR
    project: str | None = None
    expires: str | None = None
    permit: Record | None = None
    snapshot: Record | None = None
    watch: Record | None = None
    # A private, verified replay. Only used while this read transaction is open.
    observed: Record | None = field(default=None, repr=False)

    def select(self, project: str | None) -> str | None:
        require(
            self.snapshot is None
            and self.watch is None
            and self.observed is None
            and self.role not in ("report", "watch", "race"),
            "PERMISSION_DENIED",
            3,
        )
        if project is None:
            return self.project
        identifier(project)
        require(self.project in (None, project), "PERMISSION_DENIED", 3)
        return project


def authorize(db: DB, service: Store, actor: str, action: str) -> Scope:
    if actor == OPERATOR:
        return Scope()
    row = db.execute("SELECT rowid,* FROM grants WHERE id=?", (identifier(actor),)).fetchone()
    require(row and 0 < row["rowid"] < permits.CURSOR_END, "GRANT_DENIED", 3)
    require(row["revoked"] is None, "GRANT_REVOKED", 3)
    summary, observed = permits.resolve(db, dict(row))
    require(
        not db.execute(
            "SELECT 1 FROM events WHERE kind='REVOKED' AND subject=?", (actor,)
        ).fetchone(),
        "GRANT_DENIED",
        3,
    )
    codec.timestamp(row["expires"])
    require(row["expires"] > codec.now(), "GRANT_EXPIRED", 3)
    require(row["fingerprint"] == policy.hash_bytes(service.root.key(actor)), "GRANT_DENIED", 3)
    role = summary["role"]
    if role == "race":
        from . import race_observer

        require(action in race_observer.READS or action == "health", "PERMISSION_DENIED", 3)
        return Scope(actor, role, row["project"], row["expires"], observed=observed)
    if role == "watch":
        require(action in WATCH or action == "health", "PERMISSION_DENIED", 3)
        return Scope(actor, role, row["project"], row["expires"], watch=summary["watch"])
    if role == "report":
        require(action in SHARED or action == "health", "PERMISSION_DENIED", 3)
        return Scope(actor, role, row["project"], row["expires"], snapshot=summary["snapshot"])
    require(
        action in READ
        or (action in ("draft", "review-request") and role in ("prepare", "execute"))
        or (action == "enqueue" and role in ("execute", "submit")),
        "PERMISSION_DENIED",
        3,
    )
    return Scope(actor, role, row["project"], row["expires"], summary.get("permit"))


def visible(scope: Scope, result: Record) -> Record:
    """Keep operator-only provenance out of both signed grant responses and retries."""
    if scope.actor == OPERATOR:
        return result
    for name in ("plan", "task"):
        if name in result:
            result[name].pop("runtime", None)
            result[name].pop("continuation", None)
            result[name].pop("template", None)
    for name in ("items", "tasks"):
        for row in result.get(name, []):
            row.pop("runtime", None)
            row.pop("continuation", None)
            row.pop("template", None)
    return result


def project_info(db: DB, scope: Scope, key: str) -> Record:
    project = scope.select(identifier(key))
    row = db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()
    require(row, "UNKNOWN_PROJECT")
    return dict(row)


def plan_info(db: DB, scope: Scope, key: str) -> Record:
    row = db.execute("SELECT * FROM plans WHERE id=?", (identifier(key),)).fetchone()
    require(row and row["project"] == (scope.project or row["project"]), "UNKNOWN_PLAN")
    data = decode(row["body"])
    require(
        data.get("id") == row["id"]
        and data.get("project") == row["project"]
        and encode(data) == row["body"]
        and not {"state", "digest", "expires"}.intersection(data)
        and digest(data) == row["digest"],
        "INPUT_CHANGED",
        3,
    )
    return dict(**data, state=row["state"], expires=row["expires"], digest=row["digest"])


def point(row: sqlite3.Row) -> Record:
    data = decode(row["body"])
    require(
        type(data.get("epoch")) is int
        and data["epoch"] == row["epoch"]
        and row["stamp"] == digest([row["task"], data]),
        "METRICS_CHANGED",
        5,
    )
    return data


def task_info(db: DB, scope: Scope, key: str) -> Record:
    row = db.execute("SELECT * FROM tasks WHERE id=?", (identifier(key),)).fetchone()
    require(row and row["project"] == (scope.project or row["project"]), "UNKNOWN_TASK")
    task = dict(row)
    task["after"] = task.pop("dependency")
    checkpoint = task.pop("checkpoint")
    stamp = task.pop("stamp")
    task["metrics"] = None
    plan = plan_info(db, scope, task["plan"])
    require(
        plan["state"] == "CONSUMED"
        and plan["project"] == task["project"]
        and task["rate"] in plan["rates"]
        and task["seed"] in plan["seeds"]
        and task["epochs"] == plan["epochs"]
        and task["priority"] == plan["priority"]
        and task["after"] == plan["after"],
        "INPUT_CHANGED",
        3,
    )
    task["source"] = plan["source"]
    if "continuation" in plan:
        task["continuation"] = plan["continuation"]
    require(
        0 <= task["epoch"] <= task["epochs"]
        and (task["state"] == "SUCCEEDED") == (task["epoch"] == task["epochs"])
        and db.execute("SELECT count(*) FROM points WHERE task=?", (key,)).fetchone()[0]
        == task["epoch"],
        "METRICS_GAP",
        5,
    )
    if task["epoch"]:
        latest = db.execute(
            "SELECT * FROM points WHERE task=? AND epoch=?", (key, task["epoch"])
        ).fetchone()
        proof = db.execute(
            "SELECT evidence FROM events WHERE task=? AND kind='PROGRESS' "
            "ORDER BY seq DESC LIMIT 1",
            (key,),
        ).fetchone()
        frame = decode(checkpoint) if checkpoint else {}
        require(
            latest
            and proof
            and proof[0] == digest([latest["stamp"], stamp])
            and digest(frame) == stamp
            and all(frame.get(k) == task[k] for k in ("seed", "rate", "source", "epoch")),
            "CHECKPOINT_CHANGED",
            5,
        )
        task["metrics"] = point(latest)
    else:
        require(checkpoint is None and stamp is None, "CHECKPOINT_CHANGED", 5)
    return task


def check_transitions(db: DB, task: Record) -> None:
    queued = dict(task, epoch=0, updated=task["created"], state="QUEUED", reason=None, metrics=None)
    rows = db.execute(
        "SELECT actor,project,subject,evidence,state FROM events "
        "WHERE task=? AND kind='TASK' ORDER BY seq",
        (task["id"],),
    ).fetchall()
    require(
        rows
        and rows[0]["state"] == "QUEUED"
        and rows[0]["subject"] == task["plan"]
        and rows[0]["evidence"] == digest(queued)
        and all(row["project"] == task["project"] for row in rows),
        "INPUT_CHANGED",
        5,
    )
    transitions = {
        "QUEUED": ("RUNNING", "BLOCKED", "CANCELLED"),
        "RUNNING": ("CANCEL_REQUESTED", "FAILED", "INTERRUPTED", "SUCCEEDED"),
        "CANCEL_REQUESTED": ("CANCELLED", "FAILED", "INTERRUPTED"),
    }
    state = "QUEUED"
    for row in rows[1:]:
        require(row["state"] in transitions.get(state, ()), "TASK_CHANGED", 5)
        state = row["state"]
    reason = (
        rows[-1]["evidence"]
        if state in ("FAILED", "BLOCKED")
        else {
            "CANCELLED": "CANCELLED_BY_OPERATOR",
            "INTERRUPTED": "SERVICE_INTERRUPTED",
        }.get(state)
    )
    require(
        state == task["state"]
        and reason == task["reason"]
        and (task["epoch"] == 0 or any(row["state"] == "RUNNING" for row in rows)),
        "TASK_CHANGED",
        5,
    )


def history(db: DB, task: Record) -> list[Record]:
    """Verify all committed measurements. Old plans only sealed the latest frame in full."""
    check_transitions(db, task)
    key = task["id"]
    plan = plan_info(db, Scope(), task["plan"])
    proofs = db.execute(
        "SELECT actor,project,state,subject,evidence FROM events "
        "WHERE task=? AND kind='PROGRESS' ORDER BY seq",
        (key,),
    ).fetchall()
    rows = db.execute("SELECT * FROM points WHERE task=? ORDER BY epoch", (key,)).fetchall()
    require(len(rows) == len(proofs) == task["epoch"], "METRICS_GAP", 5)
    points = []
    for epoch, (row, proof) in enumerate(zip(rows, proofs, strict=True), 1):
        data = point(row)
        require(
            data["epoch"] == epoch
            and encode(data) == row["body"]
            and proof["project"] == task["project"]
            and proof["actor"] == "worker"
            and proof["state"] == "RUNNING",
            "METRICS_CHANGED",
            5,
        )
        if "runtime" in plan:
            require(
                isinstance(proof["subject"], str)
                and len(proof["subject"]) == 64
                and proof["evidence"] == digest([row["stamp"], proof["subject"]]),
                "METRICS_CHANGED",
                5,
            )
        else:
            require(proof["subject"] is None, "METRICS_CHANGED", 5)
        points.append(data)
    return points


def task_detail(db: DB, scope: Scope, args: Record) -> Record:
    fields(args, "task", "after limit")
    task = task_info(db, scope, args["task"])
    after = number(args.get("after", 0), 0, task["epoch"])
    limit = number(args.get("limit", 20), 1, 50)
    end = min(task["epoch"], after + limit)
    points = history(db, task)[after:end]
    stamp = db.execute("SELECT stamp FROM tasks WHERE id=?", (task["id"],)).fetchone()[0]
    result: Record = dict(
        task=task, points=points, next=end if end < task["epoch"] else None, checkpoint=stamp
    )
    if scope.actor == OPERATOR:
        from . import continuation, scheduling

        result["task"] = scheduling.project(db, task)
        reason = continuation.reason(db, task)
        result.update(can_continue=reason is None, continuation_reason=reason)
    return result


def page(db: DB, scope: Scope, table: str, args: Record) -> Record:
    from . import scheduling

    if table == "plans":
        from . import reviews

        return reviews.page(db, scope, args)
    operator_tasks = table == "tasks" and scope.actor == OPERATOR
    fields(args, "", "project before limit" + (" state held plan" if operator_tasks else ""))
    project = scope.select(args.get("project"))
    before = number(args.get("before", 2**53 - 1), 1, 2**53 - 1)
    limit = number(args.get("limit", 20), 1, 50)
    query = f"SELECT rowid,id FROM {table} WHERE rowid<?"
    params: list[object] = [before]
    if project:
        query += " AND project=?"
        params.append(project)
    if "plan" in args:
        query += " AND plan=?"
        params.append(identifier(args["plan"]))
    if "state" in args:
        require(args["state"] in STATES, "INVALID_REQUEST")
        query += " AND state=?"
        params.append(args["state"])
    if "held" in args:
        require(args["held"] is True and args.get("state", "QUEUED") == "QUEUED", "INVALID_REQUEST")
        query += " AND " + scheduling.HELD_QUERY
    rows = db.execute(query + " ORDER BY rowid DESC LIMIT ?", (*params, limit + 1)).fetchall()
    items = [task_info(db, scope, row["id"]) for row in rows[:limit]]
    if operator_tasks:
        items = [scheduling.project(db, item) for item in items]
    return dict(
        items=items,
        next=rows[limit - 1]["rowid"] if len(rows) > limit else None,
    )


def events(db: DB, scope: Scope, args: Record) -> Record:
    fields(args, "", "project after limit latest milestones")
    latest = args.get("latest", False)
    milestones = args.get("milestones", False)
    require(
        type(latest) is bool and type(milestones) is bool and not (latest and "after" in args),
        "INVALID_REQUEST",
    )
    project = scope.select(args.get("project"))
    after = number(args.get("after", 0), 0, 2**53 - 1)
    limit = number(args.get("limit", 20), 1, 50)
    query = "SELECT seq,at,kind,project,task,state,actor FROM events WHERE seq>?"
    params: list[object] = [after]
    if project:
        query += " AND project=?"
        params.append(project)
    if scope.actor != OPERATOR:
        query += " AND kind NOT IN ('REPORT','INHERITED','SCHEDULE','TEMPLATE_SAVED')"
        query += " AND kind NOT GLOB 'RACE_*'"
    if milestones:
        query += " AND kind != 'PROGRESS'"
    if latest:
        rows = db.execute(query + " ORDER BY seq DESC LIMIT ?", (*params, limit)).fetchall()[::-1]
    else:
        rows = db.execute(query + " ORDER BY seq LIMIT ?", (*params, limit + 1)).fetchall()
    items = [dict(row) for row in rows[:limit]]
    return dict(items=items, next=items[-1]["seq"] if items else after, more=len(rows) > limit)


def _grants(db: DB, args: Record) -> Record:
    from .client import MAX_FRAME

    fields(args, "", "before limit")
    permits.check_index(db)
    before = number(args.get("before", permits.CURSOR_END), 1, permits.CURSOR_END)
    limit = number(args.get("limit", 20), 1, 50) if args else permits.MAX_GRANTS
    rows = db.execute(
        "SELECT rowid,id,project,role,expires,revoked FROM grants WHERE rowid<? "
        "ORDER BY rowid DESC LIMIT ?",
        (before, limit + 1),
    ).fetchall()
    cache: permits.WatchCache = {}
    page: Record = dict(
        grants=[permits.issued(db, dict(row), watch_cache=cache) for row in rows[:limit]]
    )
    if args:
        page["next"] = rows[limit - 1]["rowid"] if len(rows) > limit else None
    else:
        # Preserve the original all-or-error contract. Never return a silent prefix.
        require(
            len(rows) <= limit and len(encode(page)) <= MAX_FRAME - 512,
            "PAGINATION_REQUIRED",
            3,
        )
    return page


def _shared(db: DB, service: Store, scope: Scope, action: str, args: Record) -> Record:
    if scope.project is None or scope.snapshot is None or scope.role != "report":
        raise Problem("PERMISSION_DENIED", 3)
    if action == "health":
        fields(args)
        return dict(
            api=API,
            schema=service.root.schema,
            version=__version__,
            build=identity.build(),
            controller=service.root.id,
            instance=service.instance,
            target=TARGET,
            at=codec.now(),
            role=scope.role,
            expires=scope.expires,
            report_sha256=scope.snapshot["sha256"],
        )
    require(action in SHARED, "PERMISSION_DENIED", 3)
    from . import shared_report

    return shared_report.read(db, scope.project, scope.snapshot, action, args)


def _watched(db: DB, service: Store, scope: Scope, action: str, args: Record) -> Record:
    """The observer supplies no project, plan, metric or task selector."""
    if scope.project is None or scope.watch is None or scope.role != "watch":
        raise Problem("PERMISSION_DENIED", 3)
    binding = scope.watch
    if action == "health":
        fields(args)
        return dict(
            api=API,
            schema=service.root.schema,
            version=__version__,
            build=identity.build(),
            controller=service.root.id,
            instance=service.instance,
            target=TARGET,
            at=codec.now(),
            role=scope.role,
            expires=scope.expires,
            plan_digest=binding["digest"],
            metric=binding["metric"],
            threshold=binding["threshold"],
        )
    require(action in WATCH, "PERMISSION_DENIED", 3)
    from . import plan_watch

    if action == "watch-status":
        fields(args)
        return plan_watch.status(db, scope.project, binding)
    return plan_watch.curve(db, scope.project, binding, args)


def read(db: DB, service: Store, scope: Scope, action: str, args: Record) -> Record:
    from . import race_observer

    if scope.role == "race" or action in race_observer.READS:
        return race_observer.read(db, service, scope, action, args)
    if action in ("race-preview", "race", "races"):
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        from . import racing

        return racing.read(db, service, action, args)
    if scope.role == "watch" or action in WATCH:
        return _watched(db, service, scope, action, args)
    if action == "plan-watch":
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        from . import plan_watch

        return plan_watch.status(db, None, args)
    if scope.role == "report" or action in SHARED:
        return _shared(db, service, scope, action, args)
    if action in series.READS:
        return series.read(db, scope.actor, action, args)
    if action == "diagnostics":
        from . import diagnostics

        return diagnostics.snapshot(db, service, scope, args)
    if action == "health":
        fields(args)
        counts = dict.fromkeys(STATES, 0)
        counts.update(
            dict(
                db.execute(
                    "SELECT state,count(*) FROM tasks WHERE (? IS NULL OR project=?) "
                    "GROUP BY state",
                    (scope.project, scope.project),
                )
            )
        )
        health: Record = dict(
            api=API,
            schema=service.root.schema,
            version=__version__,
            build=identity.build(),
            controller=service.root.id,
            instance=service.instance,
            target=TARGET,
            capacity=service.root.capacity,
            mode="STOPPING" if service.stopping.is_set() else store.mode(db),
            counts=counts,
            at=codec.now(),
            role=scope.role,
            project=scope.project,
            expires=scope.expires,
        )
        if scope.actor == OPERATOR:
            from . import (
                cohort,
                file_preview,
                operations,
                plan_watch,
                race_rules,
                scheduling,
                screening,
                selection,
                tensorboard_events,
            )

            health["features"] = [
                "browser-revisit-1",
                file_preview.FEATURE,
                tensorboard_events.FORMAT,
                "local-alignment-1",
                "plan-review-1",
                "grid-templates-1",
                screening.FORMAT,
                plan_watch.FORMAT,
                cohort.FORMAT,
                selection.FORMAT,
                race_rules.FORMAT,
                race_observer.FORMAT,
            ]
            health["queue"] = scheduling.counts(db, counts, operations.MAX_QUEUE)
        elif scope.permit is not None:
            health["permit"] = scope.permit
        return health
    if action == "projects":
        fields(args)
        rows = db.execute(
            "SELECT * FROM projects WHERE (? IS NULL OR id=?) ORDER BY rowid DESC",
            (scope.project, scope.project),
        )
        return dict(projects=[dict(r) for r in rows])
    if action == "templates":
        from . import grid_templates

        require(scope == Scope(), "PERMISSION_DENIED", 3)
        return grid_templates.page(db, args)
    if action == "grants":
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        return _grants(db, args)
    if action in ("plans", "tasks"):
        return page(db, scope, action, args)
    if action == "task":
        return task_detail(db, scope, args)
    if action == "events":
        return events(db, scope, args)
    if action == "report-paired":
        from . import paired

        return paired.read(db, scope, args)
    if action == "report-screen":
        from . import screening

        return screening.read(db, scope, args)
    if action in ("reports", "report", "report-series", "report-export"):
        from . import reports

        require(scope == Scope(), "PERMISSION_DENIED", 3)
        if action == "report-export":
            return reports.export(db, service.root, scope, args)
        return reports.read(db, scope, action, args)
    if action == "compare":
        from . import analysis

        fields(args, "tasks")
        keys = args["tasks"]
        require(type(keys) is list and 1 <= len(keys) <= 16, "INVALID_REQUEST")
        return dict(report=analysis.compare([task_info(db, scope, key) for key in keys]))
    raise Problem("UNSUPPORTED_OPERATION")
