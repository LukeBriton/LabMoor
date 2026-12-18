"""Controller-side pilot constraints applied before ranking and again at both send gates."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..private import Record, require
from ..scheduling import spec
from . import access, deployment, records
from . import protocol as wire


@dataclass(frozen=True)
class Allocation:
    host: str
    boot: str
    group: str | None
    storage: int
    active_gpu: bool = False
    extended: bool = False


def invocation(inputs: Record) -> str:
    # Resource, placement and result-policy edits do not resolve an unknown launch.
    return wire.h(
        "invocation", [wire.manifest(inputs["manifest"]), inputs["entry"], inputs["argv"]]
    )


def uncertain(entry: Record, now: str) -> bool:
    if entry["phase"] not in records.HELD:
        return False
    status = entry["status"]
    if not status or entry["error"] or entry["cancel"]:
        return True
    age = (spec.timestamp(now) - spec.timestamp(status["observed_at"])).total_seconds()
    return bool(
        status["execution"] == "UNKNOWN"
        or status["pending"]
        or status["reason"]
        or not 0 <= age < 60
    )


def allocations(
    db: sqlite3.Connection, inputs: Record, now: str, exclude: str | None
) -> list[Allocation]:
    current = invocation(inputs)
    past = []
    for run in records.keys(db):
        if run == exclude:
            continue
        plan, entry = records.load(db, run)
        if entry["phase"] == "NOT_SENT":
            continue
        contract = plan["contract"]
        if uncertain(entry, now):
            require(invocation(contract["inputs"]) != current, "RECONCILE_FIRST", 3)
        past.append(
            Allocation(
                plan["placement"]["host"],
                plan["node"]["boot"],
                plan["capacity_group"],
                records.cost(plan),
                active_gpu=contract["gpu"] is not None and entry["phase"] in records.HELD,
                extended=contract["inputs"]["seconds"] > 900,
            )
        )
    for (key,) in db.execute("SELECT id FROM research_deployments"):
        item = deployment.load(db, key)
        past.append(Allocation(item["host"], item["node"]["boot"], None, item["bytes"] + 65536))
    return past


def apply(row: Record, install: Record, inputs: Record, gpu: bool, past: list[Allocation]) -> None:
    """Add explicit per-node reasons without promoting a blocked or stale candidate."""
    nearby = [
        item
        for item in past
        if item.host == row["host"]
        or item.boot == install["node"]["boot"]
        or (item.group is not None and item.group == row["observed"]["capacity_group"])
    ]
    if sum(item.storage for item in nearby) + records.allowance(inputs) > access.MAX_STORAGE:
        row["blocked"].append("STORAGE_BUDGET")
    if inputs["seconds"] > 900 and any(item.extended for item in past):
        row["blocked"].append("LONG_JOB_BUDGET")
    if gpu:
        if any(item.active_gpu for item in nearby):
            row["waiting"].append("HOST_GPU_HELD")
        if sum(item.active_gpu for item in past) >= 2:
            row["waiting"].append("GPU_BUDGET")
    if row["blocked"]:
        row["status"] = "BLOCKED"
    elif row["waiting"]:
        row["status"] = "WAITING"
