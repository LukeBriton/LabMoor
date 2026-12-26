"""Bind a new local run to a terminal checkpoint without reviving its original attempt."""

from __future__ import annotations

import sys
import sysconfig
from functools import lru_cache

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from . import records, training
from .identity import OPERATOR, fields, identifier, number
from .records import Scope, plan_info, task_info
from .store import DB, event

TERMINAL = ("CANCELLED", "INTERRUPTED", "SUCCEEDED", "FAILED")


@lru_cache(maxsize=1)
def runtime() -> str:
    """Pin the interpreter build and architecture without recording an installation path."""
    return digest([sys.implementation.name, sys.version, sysconfig.get_platform(), sys.byteorder])


def review_blocker(plan: Record, *, current: str | None = None) -> str | None:
    if "runtime" not in plan:
        return "RUNTIME_UNVERIFIED"
    if plan["runtime"] != runtime():
        return "RUNTIME_CHANGED"
    if plan["source"] != (training.source() if current is None else current):
        return "INPUT_CHANGED"
    return None


def reason(db: DB, task: Record) -> str | None:
    if task["state"] not in TERMINAL:
        return "TASK_NOT_TERMINAL"
    if not task["epoch"]:
        return "CHECKPOINT_MISSING"
    if task["epoch"] >= 200:
        return "CHECKPOINT_AT_LIMIT"
    return review_blocker(plan_info(db, Scope(), task["plan"]))


def _capture(db: DB, task: Record, *, live: bool) -> tuple[Record, Record, list[Record]]:
    if live:
        refusal = reason(db, task)
        if refusal:
            raise Problem(refusal, 3)
    require(task["state"] in TERMINAL and 0 < task["epoch"] < 200, "CHECKPOINT_MISSING", 5)
    plan = plan_info(db, Scope(), task["plan"])
    require("runtime" in plan, "RUNTIME_UNVERIFIED", 3)
    series = records.history(db, task)
    raw, stamp = db.execute(
        "SELECT checkpoint,stamp FROM tasks WHERE id=?", (task["id"],)
    ).fetchone()
    frame = decode(raw)
    require(encode(frame) == raw and digest(frame) == stamp, "CHECKPOINT_CHANGED", 5)
    if live:
        require(
            training.verify(frame, task["seed"], task["rate"]) == task["epoch"],
            "CHECKPOINT_CHANGED",
            5,
        )
    lineage = dict(
        task=task["id"],
        run=task["run"],
        attempt=task["attempt"],
        plan=plan["digest"],
        epoch=task["epoch"],
        checkpoint=stamp,
        series=digest(series),
    )
    return lineage, frame, series


def prepare(db: DB, args: Record) -> tuple[Record, Record]:
    fields(args, "task epochs", "priority")
    task = task_info(db, Scope(), identifier(args["task"]))
    lineage, _, _ = _capture(db, task, live=True)
    settings = dict(
        project=task["project"],
        seeds=[task["seed"]],
        rates=[task["rate"]],
        epochs=number(args["epochs"], task["epoch"] + 1, 200),
        priority=number(args.get("priority", task["priority"]), 0, 9),
    )
    return settings, lineage


def check(db: DB, plan: Record, *, live: bool = True) -> tuple[Record, list[Record]]:
    """Verify the original sealed parent again at approval, consumption, claim and audit."""
    source = plan["continuation"]
    parent = task_info(db, Scope(), identifier(source["task"]))
    require(
        plan["actor"] == OPERATOR
        and plan["project"] == parent["project"]
        and plan["source"] == parent["source"]
        and plan["after"] is None
        and plan["seeds"] == [parent["seed"]]
        and plan["rates"] == [parent["rate"]]
        and plan["runtime"] == plan_info(db, Scope(), parent["plan"])["runtime"]
        and parent["epoch"] < plan["epochs"] <= 200,
        "CONTINUATION_CHANGED",
        5,
    )
    expected, frame, series = _capture(db, parent, live=live)
    require(encode(source) == encode(expected), "CONTINUATION_CHANGED", 5)
    return frame, series


def progress(db: DB, item: Record, point: Record, checkpoint_stamp: str) -> None:
    key = item["id"]
    stamp = digest([key, point])
    db.execute("INSERT INTO points VALUES(?,?,?,?)", (key, point["epoch"], encode(point), stamp))
    event(
        db,
        "worker",
        "PROGRESS",
        project=item["project"],
        task=key,
        state="RUNNING",
        subject=checkpoint_stamp,
        evidence=digest([stamp, checkpoint_stamp]),
    )


def inherit(db: DB, item: Record, frame: Record, series: list[Record]) -> None:
    """Copy the validated prefix once, atomically with the new claim."""
    lineage = item["continuation"]
    proofs = db.execute(
        "SELECT subject FROM events WHERE task=? AND kind='PROGRESS' ORDER BY seq",
        (lineage["task"],),
    ).fetchall()
    for point, (stamp,) in zip(series, proofs, strict=True):
        progress(db, item, point, stamp)
    db.execute(
        "UPDATE tasks SET epoch=?,updated=?,checkpoint=?,stamp=? WHERE id=?",
        (len(series), codec.now(), encode(frame), digest(frame), item["id"]),
    )
    event(
        db,
        "worker",
        "INHERITED",
        project=item["project"],
        task=item["id"],
        subject=lineage["task"],
        evidence=digest(lineage),
    )


def frame_for(db: DB, item: Record) -> Record:
    live = task_info(db, Scope(), item["id"])
    lineage = item["continuation"]
    require(
        live["epoch"] == lineage["epoch"]
        and live["continuation"] == lineage
        and live["state"] in ("RUNNING", "CANCEL_REQUESTED")
        and digest(records.history(db, live)) == lineage["series"],
        "CONTINUATION_CHANGED",
        5,
    )
    frame = decode(
        db.execute("SELECT checkpoint FROM tasks WHERE id=?", (item["id"],)).fetchone()[0]
    )
    require(digest(frame) == lineage["checkpoint"], "CHECKPOINT_CHANGED", 5)
    return frame
