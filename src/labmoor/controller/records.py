"""Typed projections shared by all clients. A grant is filtered before paging or counting."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .. import __version__
from ..execution import codec
from ..private import Problem, Record, decode, digest, require
from ..snapshot import policy
from . import API, TARGET, identity, store
from .identity import OPERATOR, fields, identifier, number
from .store import DB, Store

READ = {"health", "projects", "plans", "tasks", "task", "events", "compare"}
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

    def select(self, project: str | None) -> str | None:
        if project is None:
            return self.project
        identifier(project)
        require(self.project in (None, project), "PERMISSION_DENIED", 3)
        return project


def authorize(db: DB, service: Store, actor: str, action: str) -> Scope:
    if actor == OPERATOR:
        return Scope()
    row = db.execute("SELECT * FROM grants WHERE id=?", (identifier(actor),)).fetchone()
    require(row, "GRANT_DENIED", 3)
    require(row["revoked"] is None, "GRANT_REVOKED", 3)
    issued = db.execute(
        "SELECT actor,project,evidence FROM events WHERE kind='GRANT' AND subject=?", (actor,)
    ).fetchall()
    summary = {name: row[name] for name in ("id", "project", "role", "expires", "revoked")}
    require(
        len(issued) == 1
        and issued[0]["actor"] == OPERATOR
        and issued[0]["project"] == row["project"]
        and issued[0]["evidence"] == digest(summary)
        and not db.execute(
            "SELECT 1 FROM events WHERE kind='REVOKED' AND subject=?", (actor,)
        ).fetchone(),
        "GRANT_DENIED",
        3,
    )
    codec.timestamp(row["expires"])
    require(row["expires"] > codec.now(), "GRANT_EXPIRED", 3)
    require(row["fingerprint"] == policy.hash_bytes(service.root.key(actor)), "GRANT_DENIED", 3)
    role = row["role"]
    require(
        action in READ
        or (action == "draft" and role in ("prepare", "execute"))
        or (action == "enqueue" and role == "execute"),
        "PERMISSION_DENIED",
        3,
    )
    return Scope(actor, role, row["project"], row["expires"])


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
        data["id"] == row["id"]
        and data["project"] == row["project"]
        and digest(data) == row["digest"],
        "INPUT_CHANGED",
        3,
    )
    return dict(**data, state=row["state"], expires=row["expires"], digest=row["digest"])


def point(row: sqlite3.Row) -> Record:
    data = decode(row["body"])
    require(
        data["epoch"] == row["epoch"] and row["stamp"] == digest([row["task"], data]),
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


def task_detail(db: DB, scope: Scope, args: Record) -> Record:
    fields(args, "task", "after limit")
    task = task_info(db, scope, args["task"])
    after = number(args.get("after", 0), 0, task["epoch"])
    limit = number(args.get("limit", 20), 1, 50)
    rows = db.execute(
        "SELECT * FROM points WHERE task=? AND epoch>? ORDER BY epoch LIMIT ?",
        (task["id"], after, limit),
    )
    points = [point(row) for row in rows]
    end = min(task["epoch"], after + limit)
    require([p["epoch"] for p in points] == list(range(after + 1, end + 1)), "METRICS_GAP", 5)
    stamp = db.execute("SELECT stamp FROM tasks WHERE id=?", (task["id"],)).fetchone()[0]
    return dict(
        task=task, points=points, next=end if end < task["epoch"] else None, checkpoint=stamp
    )


def page(db: DB, scope: Scope, table: str, args: Record) -> Record:
    fields(args, "", "project before limit")
    project = scope.select(args.get("project"))
    before = number(args.get("before", 2**53 - 1), 1, 2**53 - 1)
    limit = number(args.get("limit", 20), 1, 50)
    read = plan_info if table == "plans" else task_info
    query = f"SELECT rowid,id FROM {table} WHERE rowid<?"
    params: list[object] = [before]
    if project:
        query += " AND project=?"
        params.append(project)
    rows = db.execute(query + " ORDER BY rowid DESC LIMIT ?", (*params, limit + 1)).fetchall()
    return dict(
        items=[read(db, scope, row["id"]) for row in rows[:limit]],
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
    if milestones:
        query += " AND kind != 'PROGRESS'"
    if latest:
        rows = db.execute(query + " ORDER BY seq DESC LIMIT ?", (*params, limit)).fetchall()[::-1]
    else:
        rows = db.execute(query + " ORDER BY seq LIMIT ?", (*params, limit + 1)).fetchall()
    items = [dict(row) for row in rows[:limit]]
    return dict(items=items, next=items[-1]["seq"] if items else after, more=len(rows) > limit)


def read(db: DB, service: Store, scope: Scope, action: str, args: Record) -> Record:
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
        return dict(
            api=API,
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
    if action == "projects":
        fields(args)
        rows = db.execute(
            "SELECT * FROM projects WHERE (? IS NULL OR id=?) ORDER BY rowid DESC",
            (scope.project, scope.project),
        )
        return dict(projects=[dict(r) for r in rows])
    if action == "grants":
        fields(args)
        rows = db.execute("SELECT id,project,role,expires,revoked FROM grants ORDER BY rowid DESC")
        return dict(grants=[dict(row) for row in rows])
    if action in ("plans", "tasks"):
        return page(db, scope, action, args)
    if action == "task":
        return task_detail(db, scope, args)
    if action == "events":
        return events(db, scope, args)
    if action == "compare":
        from . import analysis

        fields(args, "tasks")
        keys = args["tasks"]
        require(type(keys) is list and 1 <= len(keys) <= 16, "INVALID_REQUEST")
        return dict(report=analysis.compare([task_info(db, scope, key) for key in keys]))
    raise Problem("UNSUPPORTED_OPERATION")
