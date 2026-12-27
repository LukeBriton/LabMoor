"""Review, consume, and enqueue exact local grids within one authority transaction."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_bytes

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import TARGET, continuation, permits, records, reviews, series, store, training
from .identity import OPERATOR, fields, identifier, label, new_id, number
from .records import Scope, plan_info, project_info, task_info
from .store import DB, Store, event

WRITES = (
    {
        "register",
        "draft",
        "approve",
        "review-request",
        "review-close",
        "template-save",
        "template-apply",
        "race-start",
        "race-close",
        "enqueue",
        "cancel",
        "grant",
        "revoke",
        "continuation",
        "report-save",
        "schedule",
    }
    | records.MANAGE
    | series.WRITES
)
MAX_QUEUE = 128
APPROVAL_SECONDS = 300


def expiry(seconds: int) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def register(db: DB, args: Record) -> Record:
    fields(args, "name")
    name = label(args["name"])
    require(
        not db.execute("SELECT 1 FROM projects WHERE name=?", (name,)).fetchone(),
        "PROJECT_EXISTS",
        3,
    )
    require(db.execute("SELECT count(*) FROM projects").fetchone()[0] < 128, "PROJECT_LIMIT")
    raw = policy.stable(Path(training.__file__).absolute(), 128 * 1024)
    source = training.source()
    require(policy.hash_bytes(raw) == source, "INPUT_CHANGED", 3)
    db.execute("INSERT OR IGNORE INTO sources VALUES(?,?)", (source, raw))
    check_source(db, source)
    key = new_id()
    db.execute("INSERT INTO projects VALUES(?,?,?,?)", (key, name, source, codec.now()))
    project = project_info(db, Scope(), key)
    event(db, OPERATOR, "PROJECT", project=key, evidence=digest(project))
    return dict(project=project)


def check_source(db: DB, source: str) -> None:
    row = db.execute("SELECT content FROM sources WHERE id=?", (source,)).fetchone()
    require(row and policy.hash_bytes(row[0]) == source == training.source(), "INPUT_CHANGED", 3)


def draft(
    db: DB,
    scope: Scope,
    args: Record,
    *,
    lineage: Record | None = None,
    template: Record | None = None,
    draft_limit: int = 64,
) -> Record:
    fields(args, "project seeds rates epochs", "priority after")
    project = project_info(db, scope, args["project"])
    check_source(db, project["source"])
    seeds, rates, epochs = args["seeds"], args["rates"], args["epochs"]
    require(
        type(seeds) is list
        and 1 <= len(seeds) <= 8
        and type(rates) is list
        and 1 <= len(rates) <= 4
        and len(seeds) * len(rates) <= 16
        and all(type(v) is int for v in seeds + rates)
        and len(set(seeds)) == len(seeds)
        and len(set(rates)) == len(rates),
        "INVALID_GRID",
    )
    for seed, rate in itertools.product(seeds, rates):
        training.parameters(seed, rate, epochs)
    priority = number(args.get("priority", 5), 0, 9)
    after = args.get("after")
    if after is not None:
        parent = task_info(db, scope, after)
        require(parent["project"] == project["id"], "DEPENDENCY_MISMATCH", 3)
    if scope.project:
        count = db.execute(
            "SELECT count(*) FROM requests WHERE actor=? AND action='draft'", (scope.actor,)
        ).fetchone()[0]
        require(count < draft_limit, "DRAFT_LIMIT", 3)
    key = new_id()
    body: Record = dict(
        id=key,
        runtime=continuation.runtime(),
        project=project["id"],
        source=project["source"],
        created=codec.now(),
        actor=scope.actor,
        seeds=seeds,
        rates=rates,
        epochs=epochs,
        priority=priority,
        after=after,
        target=TARGET,
    )
    if template is not None:
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        require(lineage is None and after is None, "TEMPLATE_SOURCE", 3)
        body["template"] = template
    if lineage is not None:
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        body["continuation"] = lineage
    stamp = digest(body)
    db.execute(
        "INSERT INTO plans VALUES(?,?,?,?,'DRAFT',NULL)", (key, project["id"], encode(body), stamp)
    )
    event(
        db, scope.actor, "DRAFT", project=project["id"], subject=key, state="DRAFT", evidence=stamp
    )
    return dict(plan=plan_info(db, scope, key))


def reviewed(db: DB, scope: Scope, args: Record, *, approving: bool = False) -> Record:
    fields(args, "plan digest", "revision")
    plan = plan_info(db, scope, args["plan"])
    require(args["digest"] == plan["digest"], "INPUT_CHANGED", 3)
    require(plan["state"] != "CONSUMED", "ALREADY_CONSUMED", 3)
    require(
        not db.execute(
            "SELECT 1 FROM events WHERE kind='CONSUMED' AND subject=?", (plan["id"],)
        ).fetchone(),
        "ALREADY_CONSUMED",
        3,
    )
    reviews.guard(db, plan, args, approving=approving)
    project = project_info(db, scope, plan["project"])
    require(project["source"] == plan["source"], "INPUT_CHANGED", 3)
    check_source(db, plan["source"])
    if "continuation" in plan:
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        continuation.check(db, plan)
    blocker = continuation.review_blocker(plan)
    if blocker:
        raise Problem(blocker, 3)
    return plan


def approve(db: DB, scope: Scope, args: Record) -> Record:
    plan = reviewed(db, scope, args, approving=True)
    require(plan["state"] == "DRAFT" or plan["expires"] <= codec.now(), "ALREADY_APPROVED", 3)
    expires = expiry(APPROVAL_SECONDS)
    db.execute("UPDATE plans SET state='APPROVED',expires=? WHERE id=?", (expires, plan["id"]))
    event(
        db,
        scope.actor,
        "APPROVED",
        project=plan["project"],
        state="APPROVED",
        subject=plan["id"],
        evidence=digest([plan["digest"], expires]),
    )
    return dict(plan=plan_info(db, scope, plan["id"]))


def enqueue(db: DB, scope: Scope, args: Record) -> Record:
    if scope.role == "submit":
        require(
            scope.permit is not None
            and all(args.get(k) == scope.permit[k] for k in ("plan", "digest")),
            "PERMISSION_DENIED",
            3,
        )
    plan = reviewed(db, scope, args)
    key, project = plan["id"], plan["project"]
    decision = permits.decision(db, plan)
    if scope.permit is not None:
        require(scope.permit["approval"] == decision, "PERMISSION_DENIED", 3)
    require(store.mode(db) != "DRAINING", "DRAINING", 3)
    pending = db.execute(
        "SELECT count(*) FROM tasks WHERE state IN (?,?,?)", records.PENDING
    ).fetchone()[0]
    require(pending + len(plan["seeds"]) * len(plan["rates"]) <= MAX_QUEUE, "QUEUE_FULL", 3)
    timestamp = codec.now()
    consumed = db.execute(
        "UPDATE plans SET state='CONSUMED' WHERE id=? AND state='APPROVED' AND expires>?",
        (key, timestamp),
    )
    require(consumed.rowcount == 1, "APPROVAL_EXPIRED", 3)
    event(
        db,
        scope.actor,
        "CONSUMED",
        project=project,
        state="CONSUMED",
        subject=key,
        evidence=plan["digest"],
    )
    tasks = []
    for seed, rate in itertools.product(plan["seeds"], plan["rates"]):
        task = new_id()
        db.execute(
            "INSERT INTO tasks(id,project,plan,run,attempt,seed,rate,epochs,priority,dependency,"
            "created,updated,state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'QUEUED')",
            (
                task,
                project,
                key,
                new_id(),
                new_id(),
                seed,
                rate,
                plan["epochs"],
                plan["priority"],
                plan["after"],
                timestamp,
                timestamp,
            ),
        )
        item = task_info(db, scope, task)
        event(
            db,
            scope.actor,
            "TASK",
            project=project,
            task=task,
            state="QUEUED",
            subject=key,
            evidence=digest(item),
        )
        tasks.append(item)
    return dict(tasks=tasks)


def cancel(db: DB, scope: Scope, args: Record) -> Record:
    fields(args, "task")
    task = task_info(db, scope, args["task"])
    state = task["state"]
    require(state in records.PENDING, "TASK_TERMINAL", 3)
    if state != "CANCEL_REQUESTED":
        next_state = "CANCELLED" if state == "QUEUED" else "CANCEL_REQUESTED"
        reason = "CANCELLED_BY_OPERATOR" if state == "QUEUED" else None
        db.execute(
            "UPDATE tasks SET state=?,reason=?,updated=? WHERE id=?",
            (next_state, reason, codec.now(), task["id"]),
        )
        event(db, scope.actor, "TASK", project=task["project"], task=task["id"], state=next_state)
    return dict(task=task_info(db, scope, task["id"]))


def delegate(db: DB, service: Store, args: Record, action: str) -> Record:
    at = None
    if action == "grant":
        role = args.get("role", "")
        require(
            role in ("read", "prepare", "execute", "submit", "report", "watch", "race"),
            "INVALID_REQUEST",
        )
        required = {
            "submit": " plan digest",
            "report": " report digest",
            "watch": " plan digest metric threshold",
            "race": " race digest",
        }
        fields(
            args,
            "project role seconds" + required.get(role, ""),
            "approved_until revision" if role == "submit" else "",
        )
        project = project_info(db, Scope(), args["project"])["id"]
        seconds = number(args["seconds"], 60, 86400)
        require(seconds <= service.limits["grant_seconds"], "GRANT_TIME_LIMIT", 3)
        permits.check_index(db, adding=True)
        if role == "watch":
            from . import plan_watch

            watch = {k: args[k] for k in ("plan", "digest", "metric", "threshold")}
            plan_watch.validate(db, project, watch)
        if role == "race":
            from . import race_observer

            search = dict(race=args["race"], digest=args["digest"])
            race_observer.validate(db, service, project, search)
        if role in ("watch", "race"):
            # One timestamp makes the requested lifetime verifiable from the sealed receipt.
            at = codec.now()
            expires = (datetime.fromisoformat(at) + timedelta(seconds=seconds)).isoformat()
        else:
            expires = expiry(seconds)
        if role == "submit":
            plan = reviewed(
                db, Scope(), {k: args[k] for k in ("plan", "digest", "revision") if k in args}
            )
            require(
                plan["project"] == project and "continuation" not in plan, "PERMISSION_DENIED", 3
            )
            decision = permits.decision(db, plan)
            require(
                args.get("approved_until", plan["expires"]) == plan["expires"],
                "APPROVAL_CHANGED",
                3,
            )
            expires = min(plan["expires"], expires)
        elif role == "report":
            from . import shared_report

            binding = dict(report=identifier(args["report"]), sha256=args["digest"])
            shared_report.validate(db, project, binding)
        key, secret = new_id(), token_bytes(32)
        service.stage_key(db, key, secret)
        db.execute(
            "INSERT INTO grants VALUES(?,?,?,?,NULL,?)",
            (
                key,
                project,
                "read" if role in required else role,
                expires,
                policy.hash_bytes(secret),
            ),
        )
        if role == "submit":
            db.execute(
                "INSERT INTO grant_plans VALUES(?,?,?,?,?)",
                (key, plan["id"], plan["digest"], plan["expires"], decision),
            )
        elif role == "report":
            db.execute(
                "INSERT INTO grant_reports VALUES(?,?,?)",
                (key, binding["report"], binding["sha256"]),
            )
        elif role == "watch":
            db.execute(
                "INSERT INTO grant_watches VALUES(?,?,?,?,?)",
                (key, watch["plan"], watch["digest"], watch["metric"], watch["threshold"]),
            )
        elif role == "race":
            db.execute(
                "INSERT INTO grant_races VALUES(?,?,?)",
                (key, search["race"], search["digest"]),
            )
        raw = db.execute("SELECT * FROM grants WHERE id=?", (key,)).fetchone()
        data = permits.describe(db, dict(raw))
        require(data["role"] == role, "GRANT_DENIED", 3)
        if role == "watch":
            require(encode(data["watch"]) == encode(watch), "GRANT_DENIED", 3)
        if role == "race":
            require(encode(data["search"]) == encode(search), "GRANT_DENIED", 3)
    else:
        fields(args, "grant")
        key = identifier(args["grant"])
        raw = db.execute("SELECT * FROM grants WHERE id=?", (key,)).fetchone()
        require(raw and raw["revoked"] is None, "GRANT_DENIED", 3)
        data = permits.issued(db, dict(raw))
        at = codec.now()
        updated = db.execute(
            "UPDATE grants SET revoked=? WHERE id=? AND revoked IS NULL", (at, key)
        )
        require(updated.rowcount == 1, "GRANT_DENIED", 3)
        data["revoked"] = at
    event(
        db,
        OPERATOR,
        "GRANT" if action == "grant" else "REVOKED",
        project=data["project"],
        subject=key,
        evidence=digest(data),
        at=at,
    )
    return dict(grant=data)


def write(db: DB, service: Store, scope: Scope, action: str, args: Record) -> Record:
    if action in ("race-start", "race-close"):
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        from . import racing

        return racing.write(db, service, action, args)
    if action in series.WRITES:
        return series.write(db, scope.actor, action, args)
    if action in ("review-request", "review-close"):
        return reviews.change(db, scope, action, args)
    if action in ("template-save", "template-apply"):
        from . import grid_templates

        require(scope == Scope(), "PERMISSION_DENIED", 3)
        if action == "template-save":
            return grid_templates.save(db, args)
        settings, reference = grid_templates.prepare(db, args)
        return draft(db, scope, settings, template=reference)
    if action == "schedule":
        from . import scheduling

        return scheduling.change(db, scope, args)
    if action == "continuation":
        require(scope == Scope(), "PERMISSION_DENIED", 3)
        settings, lineage = continuation.prepare(db, args)
        return draft(db, scope, settings, lineage=lineage)
    if action == "report-save":
        from . import reports

        require(scope == Scope(), "PERMISSION_DENIED", 3)
        return reports.save(db, scope, args)
    if action == "register":
        return register(db, args)
    if action == "draft":
        return draft(db, scope, args, draft_limit=service.limits["grant_drafts"])
    if action == "approve":
        return approve(db, scope, args)
    if action == "enqueue":
        return enqueue(db, scope, args)
    if action == "cancel":
        return cancel(db, scope, args)
    if action in ("grant", "revoke"):
        return delegate(db, service, args, action)
    if action in records.MANAGE:
        fields(args, "", "expected_mode")
        if "expected_mode" in args:
            require(store.mode(db) == args["expected_mode"], "REVIEW_REQUIRED", 3)
        mode = {"pause": "PAUSED", "resume": "RUNNING", "drain": "DRAINING", "stop": "STOPPING"}[
            action
        ]
        if action != "stop":
            db.execute("UPDATE controller SET mode=?", (mode,))
        event(db, scope.actor, "SERVICE", state=mode, subject=service.instance)
        return dict(mode=mode)
    raise Problem("UNSUPPORTED_OPERATION")


def handle(service: Store, action: str, args: Record, actor: str = OPERATOR) -> Record:
    require(type(action) is str and type(args) is dict, "INVALID_REQUEST")
    if actor == OPERATOR and action in ("series-cohort", "series-select"):
        from . import cohort_view

        if action == "series-select":
            return cohort_view.select(service, actor, args)
        return cohort_view.read(service, actor, args)
    if actor == OPERATOR and action in ("series-compare", "series-compare-export"):
        from . import alignment_view

        return alignment_view.read(service, actor, action, args)
    mutation = action in WRITES
    with service.lock:
        with service.transaction(write=mutation) as db:
            scope = records.authorize(db, service, actor, action)
            if not mutation:
                return records.visible(scope, records.read(db, service, scope, action, args))
            params = args.copy()
            request = identifier(params.pop("request", None))
            stamp = digest([action, params])
            row = db.execute(
                "SELECT * FROM requests WHERE actor=? AND request=?", (actor, request)
            ).fetchone()
            if row:
                require(stamp == row["args_digest"], "REQUEST_CONFLICT", 3)
                require(action == row["action"], "REQUEST_CHANGED", 5)
                result = decode(row["response"])
                require(
                    row["stamp"] == digest([actor, request, stamp, result]), "REQUEST_CHANGED", 5
                )
                if action in ("grant", "revoke"):
                    permits.verify_receipt(db, actor, action, stamp, result)
                    if action == "grant":
                        require(result["grant"]["role"] == params.get("role"), "REQUEST_CHANGED", 5)
                if action in ("template-save", "template-apply"):
                    from . import grid_templates

                    grid_templates.receipt(db, action, result, {})
                if action in ("review-request", "review-close"):
                    require(set(result) == {"review"}, "REQUEST_CHANGED", 5)
                    reviews.verify_receipt(db, actor, action, stamp, result["review"])
                if action in ("race-start", "race-close"):
                    from . import race_history

                    require(scope == Scope(), "PERMISSION_DENIED", 3)
                    race_history.receipt(db, action, stamp, result)
                return records.visible(scope, result)
            require(not service.stopping.is_set(), "SERVICE_STOPPING", 4)
            result = records.visible(scope, write(db, service, scope, action, params))
            db.execute(
                "INSERT INTO requests VALUES(?,?,?,?,?,?)",
                (
                    actor,
                    request,
                    action,
                    stamp,
                    encode(result),
                    digest([actor, request, stamp, result]),
                ),
            )
        if action == "stop":
            service.shutdown()
        else:
            service.ready.notify_all()
        return result
