"""Cross-check stored decisions, input identity and results without dispatch or secrets."""

from __future__ import annotations

import itertools
import re

from ..execution import codec
from ..private import Record, decode, digest, encode, require
from ..snapshot import policy
from . import (
    GRANT_SCHEMA,
    OBSERVER_SCHEMA,
    RACE_SCHEMA,
    REPORT_SCHEMA,
    REVIEW_SCHEMA,
    SCHEDULE_SCHEMA,
    SERIES_SCHEMA,
    TARGET,
    TEMPLATE_SCHEMA,
    WATCH_SCHEMA,
    grid_history,
    grid_templates,
    permits,
    records,
    review_history,
    reviews,
    series,
    training,
)
from .identity import OPERATOR, identifier, number
from .records import Scope, plan_info, task_info
from .store import DB


def _hash(value: object) -> None:
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "LEDGER_DAMAGED", 5)


def _service(db: DB) -> None:
    """Recover the scheduler mode from durable events, including stopped or restored roots."""
    row = db.execute("SELECT mode,instance,started,stopped FROM controller").fetchone()
    last = db.execute(
        "SELECT subject,state FROM events WHERE kind='SERVICE' ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    decision = db.execute(
        "SELECT state FROM events WHERE kind='SERVICE' "
        "AND state IN ('RUNNING','PAUSED','DRAINING','INITIALIZED','RESTORED') "
        "ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    require(row and last and decision, "SERVICE_CHANGED", 5)
    mode = {"INITIALIZED": "RUNNING", "RESTORED": "PAUSED"}.get(decision[0], decision[0])
    require(mode == row["mode"], "SERVICE_CHANGED", 5)
    if row["started"] is None:
        require(
            last["state"] in ("INITIALIZED", "RESTORED")
            and row["instance"] is None
            and row["stopped"] is None,
            "SERVICE_CHANGED",
            5,
        )
    else:
        codec.timestamp(row["started"])
        if row["instance"] is None:
            codec.timestamp(row["stopped"])
            require(last["state"] == "STOPPED", "SERVICE_CHANGED", 5)
        else:
            require(
                row["stopped"] is None
                and last["state"] in (mode, "STOPPING")
                and last["subject"] == identifier(row["instance"]),
                "SERVICE_CHANGED",
                5,
            )


def _projects(db: DB) -> None:
    for source, content in db.execute("SELECT id,content FROM sources"):
        require(
            isinstance(content, bytes)
            and 0 < len(content) <= 128 * 1024
            and source == policy.hash_bytes(content),
            "INPUT_CHANGED",
            5,
        )
    for row in db.execute("SELECT * FROM projects"):
        identifier(row["id"])
        codec.timestamp(row["created"])
        events = db.execute(
            "SELECT actor,evidence FROM events WHERE kind='PROJECT' AND project=?",
            (row["id"],),
        ).fetchall()
        require(
            len(events) == 1
            and events[0]["actor"] == OPERATOR
            and events[0]["evidence"] == digest(dict(row)),
            "INPUT_CHANGED",
            5,
        )


def _grants(db: DB, version: int, watches: permits.WatchCache) -> set[str]:
    permits.check_index(db)
    watch_requests: set[str] = set()
    for row in db.execute("SELECT * FROM grants"):
        data = dict(row)
        _hash(data.pop("fingerprint"))
        if version >= GRANT_SCHEMA:
            data = permits.issued(db, data, version=version, watch_cache=watches)
            if "watch" in data or "search" in data:
                watch_requests.add(permits.watch_request(db, data))
        key = identifier(data["id"])
        codec.timestamp(data["expires"])
        events = db.execute(
            "SELECT actor,kind,project,evidence FROM events WHERE kind IN ('GRANT','REVOKED') "
            "AND subject=? ORDER BY seq",
            (key,),
        ).fetchall()
        expected = [("GRANT", digest(dict(data, revoked=None)))]
        if data["revoked"] is not None:
            codec.timestamp(data["revoked"])
            expected.append(("REVOKED", digest(data)))
        require(
            all(e["actor"] == OPERATOR and e["project"] == data["project"] for e in events)
            and [(e["kind"], e["evidence"]) for e in events] == expected,
            "GRANT_DENIED",
            5,
        )
    if watch_requests:
        # Read-only observation can never have generated a durable event.
        require(
            not db.execute(
                "SELECT 1 FROM events e JOIN grant_watches w ON w.grant_id=e.actor LIMIT 1"
            ).fetchone(),
            "GRANT_DENIED",
            5,
        )
    if version >= OBSERVER_SCHEMA:
        require(
            not db.execute(
                "SELECT 1 FROM events e JOIN grant_races r ON r.grant_id=e.actor LIMIT 1"
            ).fetchone(),
            "GRANT_DENIED",
            5,
        )
    return watch_requests


def _requests(
    db: DB,
    version: int,
    templates: grid_history.Cache,
    watches: permits.WatchCache,
    watch_requests: set[str],
) -> None:
    # Dev7 did not store input documents. Match the authenticated reply to its operation.
    actions = {
        "register": "project",
        "draft": "plan",
        "continuation": "plan",
        "approve": "plan",
        "schedule": "task",
        "enqueue": "tasks",
        "cancel": "task",
        "grant": "grant",
        "revoke": "grant",
        "report-save": "report",
        **dict.fromkeys(records.MANAGE, "mode"),
        **dict.fromkeys(series.WRITES, "series"),
    }
    if version >= REVIEW_SCHEMA:
        actions.update({"review-request": "review", "review-close": "review"})
    if version >= TEMPLATE_SCHEMA:
        actions.update({"template-save": "template", "template-apply": "plan"})
    if version >= RACE_SCHEMA:
        actions.update({"race-start": "race", "race-close": "race"})
    reviewed: set[int] = set()
    delegated: set[tuple[str, str]] = set()
    race_requests: set[tuple[str, str]] = set()
    for row in db.execute("SELECT * FROM requests"):
        actor = row["actor"]
        if actor != OPERATOR:
            identifier(actor)
            require(
                db.execute("SELECT 1 FROM grants WHERE id=?", (actor,)).fetchone(),
                "REQUEST_CHANGED",
                5,
            )
        key = identifier(row["request"])
        _hash(row["args_digest"])
        response = decode(row["response"])
        require(
            set(response) == {actions.get(row["action"])}
            and encode(response) == row["response"]
            and row["stamp"] == digest([actor, key, row["args_digest"], response]),
            "REQUEST_CHANGED",
            5,
        )
        if version >= WATCH_SCHEMA:
            if actor != OPERATOR:
                require(
                    not db.execute(
                        "SELECT 1 FROM grant_watches WHERE grant_id=?", (actor,)
                    ).fetchone(),
                    "REQUEST_CHANGED",
                    5,
                )
                if version >= OBSERVER_SCHEMA:
                    require(
                        not db.execute(
                            "SELECT 1 FROM grant_races WHERE grant_id=?", (actor,)
                        ).fetchone(),
                        "REQUEST_CHANGED",
                        5,
                    )
            if row["args_digest"] in watch_requests:
                # A different, genuine receipt cannot replace a watch issuance.
                require(
                    row["action"] == "grant"
                    and type(response["grant"]) is dict
                    and response["grant"].get("role") in ("watch", "race"),
                    "REQUEST_CHANGED",
                    5,
                )
            if row["action"] in ("grant", "revoke"):
                permits.verify_receipt(
                    db, actor, row["action"], row["args_digest"], response, watch_cache=watches
                )
                reference = (row["action"], response["grant"]["id"])
                require(reference not in delegated, "REQUEST_CHANGED", 5)
                delegated.add(reference)
        if row["action"] in ("template-save", "template-apply"):
            require(actor == OPERATOR, "REQUEST_CHANGED", 5)
            grid_templates.receipt(db, row["action"], response, templates)
        if "race" in response:
            from . import race_history

            require(actor == OPERATOR, "REQUEST_CHANGED", 5)
            race_history.receipt(db, row["action"], row["args_digest"], response)
            reference = (row["action"], response["race"]["id"])
            require(reference not in race_requests, "REQUEST_CHANGED", 5)
            race_requests.add(reference)
        if "review" in response:
            revision = reviews.verify_receipt(
                db, actor, row["action"], row["args_digest"], response["review"]
            )
            require(revision not in reviewed, "REQUEST_CHANGED", 5)
            reviewed.add(revision)


def _plan(db: DB, key: str, version: int, templates: grid_history.Cache) -> None:
    plan = plan_info(db, Scope(), key)
    project = records.project_info(db, Scope(), plan["project"])
    codec.timestamp(plan["created"])
    require(plan["target"] == TARGET and plan["source"] == project["source"], "INPUT_CHANGED", 5)
    number(plan["priority"], 0, 9)
    if plan["after"] is not None:
        dependency = db.execute(
            "SELECT project FROM tasks WHERE id=?", (identifier(plan["after"]),)
        ).fetchone()
        require(dependency and dependency[0] == project["id"], "DEPENDENCY_MISMATCH", 5)
    if "template" in plan:
        require(version >= TEMPLATE_SCHEMA, "INCOMPATIBLE", 5)
        grid_history.origin(db, plan, templates)
    if "runtime" in plan:
        require(version >= REPORT_SCHEMA, "INCOMPATIBLE", 5)
        _hash(plan["runtime"])
    if "continuation" in plan:
        from . import continuation

        continuation.check(db, plan, live=False)
    seeds, rates = plan["seeds"], plan["rates"]
    require(
        type(seeds) is list
        and type(rates) is list
        and 1 <= len(seeds) <= 8
        and 1 <= len(rates) <= 4
        and len(seeds) * len(rates) <= 16
        and len(set(seeds)) == len(seeds)
        and len(set(rates)) == len(rates),
        "INVALID_GRID",
        5,
    )
    grid = set(itertools.product(seeds, rates))
    for seed, rate in grid:
        training.parameters(seed, rate, plan["epochs"])
    if version >= REVIEW_SCHEMA:
        review_history.current(db, plan)
    else:
        _previous_decisions(db, plan)
    actual = {tuple(r) for r in db.execute("SELECT seed,rate FROM tasks WHERE plan=?", (key,))}
    require(actual == (grid if plan["state"] == "CONSUMED" else set()), "TASK_CHANGED", 5)


def _previous_decisions(db: DB, plan: Record) -> None:
    key = plan["id"]
    proof = db.execute(
        "SELECT * FROM events WHERE kind IN ('DRAFT','APPROVED','CONSUMED','APPROVAL_RESET') "
        "AND subject=? ORDER BY seq",
        (key,),
    ).fetchall()
    require(
        proof
        and proof[0]["kind"] == "DRAFT"
        and proof[0]["actor"] == plan["actor"]
        and proof[0]["evidence"] == plan["digest"]
        and all(row["project"] == plan["project"] for row in proof),
        "INPUT_CHANGED",
        5,
    )
    state = "DRAFT"
    approval = None
    for row in proof[1:]:
        kind = row["kind"]
        require(state != "CONSUMED" and kind != "DRAFT", "APPROVAL_CHANGED", 5)
        if kind == "APPROVED":
            require(row["actor"] == OPERATOR, "APPROVAL_CHANGED", 5)
            state = kind
            approval = row["evidence"]
        else:
            require(
                state == "APPROVED" and row["evidence"] == plan["digest"], "APPROVAL_CHANGED", 5
            )
            if kind == "APPROVAL_RESET":
                require(row["actor"] == OPERATOR, "APPROVAL_CHANGED", 5)
                state, approval = "DRAFT", None
            else:
                state = "CONSUMED"
        require(row["state"] == state, "APPROVAL_CHANGED", 5)
    require(plan["state"] == state, "APPROVAL_CHANGED", 5)
    if state == "DRAFT":
        require(plan["expires"] is None, "APPROVAL_CHANGED", 5)
    else:
        codec.timestamp(plan["expires"])
        require(approval == digest([plan["digest"], plan["expires"]]), "APPROVAL_CHANGED", 5)


def check_task(db: DB, task: Record) -> list[Record]:
    identifier(task["run"])
    identifier(task["attempt"])
    codec.timestamp(task["created"])
    codec.timestamp(task["updated"])
    points = records.history(db, task)
    source = task.get("continuation")
    inherited = db.execute(
        "SELECT subject,evidence FROM events WHERE task=? AND kind='INHERITED'",
        (task["id"],),
    ).fetchall()
    if source and points:
        require(
            len(inherited) == 1
            and tuple(inherited[0]) == (source["task"], digest(source))
            and len(points) >= source["epoch"]
            and digest(points[: source["epoch"]]) == source["series"],
            "METRICS_CHANGED",
            5,
        )
    else:
        require(not inherited, "CONTINUATION_CHANGED", 5)
    if points:
        raw = db.execute("SELECT checkpoint FROM tasks WHERE id=?", (task["id"],)).fetchone()[0]
        frame = decode(raw)
        require(
            encode(frame) == raw and frame.pop("digest") == digest(frame), "CHECKPOINT_CHANGED", 5
        )
    return points


def check(db: DB, version: int) -> None:
    _service(db)
    for table, kind in (("projects", "PROJECT"), ("plans", "DRAFT"), ("grants", "GRANT")):
        total = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        count = db.execute("SELECT count(*) FROM events WHERE kind=?", (kind,)).fetchone()[0]
        require(total == count, "LEDGER_DAMAGED", 5)
    _projects(db)
    watches: permits.WatchCache = {}
    watch_requests = _grants(db, version, watches)
    if version >= REVIEW_SCHEMA:
        review_history.check_index(db)
    templates = grid_history.verify(db) if version >= TEMPLATE_SCHEMA else {}
    for (key,) in db.execute("SELECT id FROM plans"):
        _plan(db, key, version, templates)
    _requests(db, version, templates, watches, watch_requests)
    for (key,) in db.execute("SELECT id FROM tasks"):
        check_task(db, task_info(db, Scope(), key))
    if version >= RACE_SCHEMA:
        from . import race_history

        race_history.verify(db)
    if version >= SERIES_SCHEMA:
        from . import series_store

        series_store.verify(db)
    if version >= SCHEDULE_SCHEMA:
        from . import scheduling

        scheduling.verify(db)
    if version >= REPORT_SCHEMA and (
        db.execute("SELECT 1 FROM reports LIMIT 1").fetchone()
        or db.execute("SELECT 1 FROM events WHERE kind='REPORT' LIMIT 1").fetchone()
    ):
        from . import reports

        reports.verify(db)
