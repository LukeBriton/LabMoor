"""Read one consumed grid in the caller's transaction, projecting just one metric."""

from __future__ import annotations

import re
import sqlite3
import statistics
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import product

from ..execution import codec
from ..private import Problem, Record, digest, encode, require
from . import TARGET, analysis, records, reports, review_history, scheduling
from .identity import OPERATOR, fields, identifier, number
from .store import DB

FORMAT = "plan-watch-1"
METRICS = ("accuracy", "f1", "uar", "val_loss")
_CHANGED = "WATCH_CHANGED"
_EVENTS = "SELECT e.*,p.stamp AS previous FROM events e LEFT JOIN events p ON p.seq=e.seq-1 "
_Task = tuple[Record, bool]


@contextmanager
def _checking() -> Iterator[None]:
    try:
        yield
    except (
        KeyError,
        TypeError,
        IndexError,
        ArithmeticError,
        ValueError,
        AttributeError,
        RecursionError,
    ):
        raise Problem(_CHANGED, 5) from None


def selection(binding: Record) -> str:
    """Check every binding, even when several grants share one verified grid."""
    require(type(binding) is dict, "INVALID_REQUEST")
    fields(binding, "plan digest metric threshold")
    stamp, metric = binding["digest"], binding["metric"]
    require(type(stamp) is str and re.fullmatch("[0-9a-f]{64}", stamp), "INVALID_REQUEST")
    require(type(metric) is str and metric in METRICS, "INVALID_REQUEST")
    number(binding["threshold"], 0, 1000000 if metric == "val_loss" else 1000)
    return identifier(binding["plan"])


def _sealed(event: sqlite3.Row) -> None:
    require(
        event["previous"] is not None
        and event["stamp"] == digest([event["previous"], *event[:-2]]),
        _CHANGED,
        5,
    )
    codec.timestamp(event["at"])


def _consumption(db: DB, plan: Record) -> sqlite3.Row:
    # This check also runs during grant verification. Do not re-enter grant authorization.
    key = plan["id"]
    pair: list[sqlite3.Row] = db.execute(
        _EVENTS + "WHERE e.subject=? AND e.kind IN ('DRAFT','CONSUMED') ORDER BY e.seq LIMIT 3",
        (key,),
    ).fetchall()
    kinds = review_history.KINDS
    latest = db.execute(
        _EVENTS + f"WHERE e.subject=? AND e.kind IN ({','.join('?' * len(kinds))}) "
        "ORDER BY e.seq DESC LIMIT 2",
        (key, *kinds),
    ).fetchall()
    require(len(pair) == len(latest) == 2, _CHANGED, 5)
    draft, used = pair
    approved = latest[1]
    for event, kind in ((draft, "DRAFT"), (approved, "APPROVED"), (used, "CONSUMED")):
        _sealed(event)
        require(
            event["project"] == plan["project"]
            and event["task"] is None
            and event["kind"] == event["state"] == kind,
            _CHANGED,
            5,
        )
    require(
        draft["seq"] < approved["seq"] < used["seq"] == latest[0]["seq"]
        and draft["actor"] == plan["actor"]
        and approved["actor"] == OPERATOR
        and approved["evidence"] == digest([plan["digest"], plan["expires"]])
        and draft["evidence"] == used["evidence"] == plan["digest"],
        _CHANGED,
        5,
    )
    return used


def _grid(db: DB, plan: Record) -> list[sqlite3.Row]:
    seeds, rates = plan["seeds"], plan["rates"]
    require(
        plan["target"] == TARGET
        and type(seeds) is list
        and 1 <= len(seeds) <= 8
        and type(rates) is list
        and 1 <= len(rates) <= 4
        and len(seeds) * len(rates) <= 16
        and all(type(seed) is int and 0 <= seed <= 999999 for seed in seeds)
        and all(type(rate) is int and 1 <= rate <= 1000 for rate in rates)
        and len(set(seeds)) == len(seeds)
        and len(set(rates)) == len(rates),
        _CHANGED,
        5,
    )
    number(plan["epochs"], 1, 200)
    number(plan["priority"], 0, 9)
    codec.timestamp(plan["created"])
    codec.timestamp(plan["expires"])
    if "runtime" in plan:
        codec.sha(plan["runtime"])
    if plan["after"] is not None:
        require(
            db.execute(
                "SELECT 1 FROM tasks WHERE id=? AND project=? AND plan!=?",
                (identifier(plan["after"]), plan["project"], plan["id"]),
            ).fetchone(),
            _CHANGED,
            5,
        )
    reports._check_project(db, records.Scope(), plan)
    rows = db.execute(
        "SELECT id,rate,seed FROM tasks WHERE plan=? ORDER BY rate,seed LIMIT 17", (plan["id"],)
    ).fetchall()
    observed = [(row["rate"], row["seed"]) for row in rows]
    require(observed == sorted(product(rates, seeds)), _CHANGED, 5)
    return rows


def _progress(db: DB, task: Record, modern: bool, states: list[sqlite3.Row]) -> None:
    key = task["id"]
    count, first, last, inherited = db.execute(
        "SELECT count(*),min(seq),max(seq),sum(kind='INHERITED') FROM events "
        "WHERE task=? AND kind IN ('PROGRESS','INHERITED')",
        (key,),
    ).fetchone()
    require(count == task["epoch"] and not inherited, _CHANGED, 5)
    if not count:
        return
    require(
        len(states) >= 2
        and states[1]["state"] == "RUNNING"
        and states[1]["seq"] < first
        and (len(states) == 2 or last < states[2]["seq"]),
        _CHANGED,
        5,
    )
    proof = db.execute(_EVENTS + "WHERE e.seq=?", (last,)).fetchone()
    _sealed(proof)
    raw, stamp, body = db.execute(
        "SELECT t.checkpoint,t.stamp,p.body FROM tasks t JOIN points p "
        "ON p.task=t.id AND p.epoch=t.epoch WHERE t.id=?",
        (key,),
    ).fetchone()
    frame = reports._frame(raw)
    require(
        proof["project"] == task["project"]
        and proof["actor"] == "worker"
        and proof["state"] == "RUNNING"
        and proof["subject"] == (stamp if modern else None)
        and body == encode(task["metrics"])
        and all(encode(frame[k]) == encode(task[k]) for k in ("seed", "rate", "epoch")),
        _CHANGED,
        5,
    )


def _trial(db: DB, key: str, plan: Record, used: sqlite3.Row) -> _Task:
    task = records.task_info(db, records.Scope(), key)
    analysis._validate(task)
    codec.timestamp(task["created"])
    codec.timestamp(task["updated"])
    states = db.execute(
        _EVENTS + "WHERE e.task=? AND e.kind='TASK' ORDER BY e.seq LIMIT 5", (key,)
    ).fetchall()
    require(
        1 <= len(states) <= 4
        and states[0]["seq"] > used["seq"]
        and states[0]["actor"] == used["actor"]
        and task["project"] == plan["project"]
        and task["plan"] == plan["id"],
        _CHANGED,
        5,
    )
    for event in states:
        _sealed(event)
    records.check_transitions(db, task)
    _progress(db, task, "runtime" in plan, states)
    choice = scheduling.current(db, task)
    return task, task["state"] == "QUEUED" and choice["held"]


def _bound(db: DB, project: str | None, binding: Record) -> tuple[Record, list[_Task]]:
    key = selection(binding)
    with _checking():
        plan = records.plan_info(db, records.Scope(), key)
        if project is not None:
            require(identifier(project) == plan["project"], "PERMISSION_DENIED", 3)
        require(binding["digest"] == plan["digest"], "INPUT_CHANGED", 3)
        require(plan["state"] == "CONSUMED" and "continuation" not in plan, "WATCH_UNAVAILABLE", 3)
        rows = _grid(db, plan)
        used = _consumption(db, plan)
        return plan, [_trial(db, row["id"], plan, used) for row in rows]


def validate(db: DB, project: str, binding: Record) -> None:
    """Check a complete, already consumed direct grid before granting observation."""
    _bound(db, identifier(project), binding)


def _decision(plan: Record, watch: Record) -> tuple[str, str]:
    if watch["finished"] < watch["total"]:
        return "IN_PROGRESS", "REVIEW_HOLDS" if watch["held"] else "WAIT"
    if watch["succeeded"] < watch["total"]:
        return "INCOMPLETE", "CHECK_TRIALS"
    if "runtime" not in plan:
        return "UNVERIFIED", "CHECK_RUNTIME"
    if len(plan["seeds"]) < 2:
        return "INSUFFICIENT_SEEDS", "ADD_SEEDS"

    # Use the unrounded final-epoch mean on every seed in each complete rate group.
    target = watch["threshold"] / 1000
    for group in watch["groups"]:
        values = [t["value"] for t in watch["trials"] if t["rate"] == group["rate"]]
        mean = statistics.fmean(values)
        group.update(
            mean=mean,
            stdev=statistics.stdev(values),
            reached=mean <= target if watch["direction"] == "minimize" else mean >= target,
        )
    if any(group["reached"] for group in watch["groups"]):
        return "MET", "REVIEW_RESULTS"
    return "MISSED", "REVISIT_GRID"


def status(db: DB, project: str | None, binding: Record) -> Record:
    """No task IDs, reasons, timestamps, or secondary measures cross this boundary."""
    plan, tasks = _bound(db, project, binding)
    metric = binding["metric"]
    trials = [
        dict(
            rate=task["rate"],
            seed=task["seed"],
            state=task["state"],
            epoch=task["epoch"],
            held=held,
            value=task["metrics"][metric] if task["epoch"] else None,
        )
        for task, held in tasks
    ]
    groups = [
        dict(
            rate=rate,
            n=sum(t["state"] == "SUCCEEDED" and t["rate"] == rate for t in trials),
            mean=None,
            stdev=None,
            reached=None,
        )
        for rate in sorted(plan["rates"])
    ]
    watch: Record = dict(
        format=FORMAT,
        plan_digest=plan["digest"],
        metric=metric,
        threshold=binding["threshold"],
        direction="minimize" if metric == "val_loss" else "maximize",
        epochs=plan["epochs"],
        total=len(tasks),
        finished=sum(t["state"] not in records.PENDING for t in trials),
        succeeded=sum(group["n"] for group in groups),
        held=sum(t["held"] for t in trials),
        completed_epochs=sum(t["epoch"] for t in trials),
        total_epochs=plan["epochs"] * len(tasks),
        groups=groups,
        trials=trials,
    )
    watch["verdict"], watch["next_step"] = _decision(plan, watch)
    return dict(watch=dict(watch, evidence=digest(watch)))


def curve(db: DB, project: str, binding: Record, args: Record) -> Record:
    """Recheck the selected combination's entire history before returning any page."""
    require(type(args) is dict, "INVALID_REQUEST")
    fields(args, "seed rate", "after limit")
    seed = number(args["seed"], 0, 999999)
    rate = number(args["rate"], 1, 1000)
    after = number(args.get("after", 0), 0, 200)
    limit = number(args.get("limit", 20), 1, 50)
    plan, tasks = _bound(db, identifier(project), binding)
    task = next((t for t, _ in tasks if t["seed"] == seed and t["rate"] == rate), None)
    if task is None or after > task["epoch"]:
        raise Problem("INVALID_REQUEST")
    with _checking():
        points = records.history(db, task)
        reports._check_points(task, points)
        for proof in db.execute(
            _EVENTS + "WHERE e.task=? AND e.kind='PROGRESS' ORDER BY e.seq", (task["id"],)
        ):
            _sealed(proof)
    end = after + limit
    metric = binding["metric"]
    return dict(
        curve=dict(
            plan_digest=plan["digest"],
            metric=metric,
            seed=seed,
            rate=rate,
            points=[dict(epoch=p["epoch"], value=p[metric]) for p in points[after:end]],
            next=end if end < len(points) else None,
        )
    )
