"""Controller-side pilot constraints applied before ranking and again at both send gates."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..private import Record, require
from ..scheduling import planner, spec
from . import access, deployment, records
from . import protocol as wire

MAX_GPU = 2
SHORT_SECONDS = 900
INSTALL_OVERHEAD = 65536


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
        or not 0 <= age < records.STATUS_AGE
    )


def charge(plan: Record, entry: Record) -> Allocation:
    contract = plan["contract"]
    return Allocation(
        plan["placement"]["host"],
        plan["node"]["boot"],
        plan["capacity_group"],
        records.cost(plan),
        active_gpu=contract["gpu"] is not None and entry["phase"] in records.HELD,
        extended=contract["inputs"]["seconds"] > SHORT_SECONDS,
    )


def installed(db: sqlite3.Connection) -> list[Allocation]:
    past = []
    for (key,) in db.execute("SELECT id FROM research_deployments"):
        item = deployment.load(db, key)
        past.append(
            Allocation(
                item["host"],
                item["node"]["boot"],
                item.get("capacity_group"),
                item["bytes"] + INSTALL_OVERHEAD,
            )
        )
    return past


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
        past.append(charge(plan, entry))
    return past + installed(db)


def budget(host: str, group: str, boot: str, past: list[Allocation]) -> Record:
    """Return only admission counters, never the private grouping keys."""
    nearby = [
        item
        for item in past
        if item.host.lower() == host.lower() or item.boot == boot or item.group == group
    ]
    storage = sum(item.storage for item in nearby)
    return dict(
        storage=storage,
        remaining=max(0, access.MAX_STORAGE - storage),
        limit=access.MAX_STORAGE,
        gpu_held=any(item.active_gpu for item in nearby),
        gpu_total=sum(item.active_gpu for item in past),
        gpu_limit=MAX_GPU,
        extended=any(item.extended for item in past),
        short_seconds=SHORT_SECONDS,
    )


def overview(
    host: str, group: str, boot: str, past: list[Allocation], holds: list[Record]
) -> Record:
    local = planner.local_holds(holds, host, group, boot)
    return dict(
        **budget(host, group, boot, past),
        held=len(local),
        cpu=sum(row["cpu"] for row in local),
        memory_mib=sum(row["memory_mib"] for row in local),
        legacy=sum("boot" not in row for row in local),
    )


def admit_install(db: sqlite3.Connection, plan: Record) -> None:
    """Account for prior attempts and even unconfirmed installs before the install fence."""
    past = installed(db)
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_runs'"
    ).fetchone():
        for run in records.keys(db):
            prior, entry = records.load(db, run)
            if entry["phase"] != "NOT_SENT":
                past.append(charge(prior, entry))
    room = budget(plan["host"], plan["capacity_group"], plan["node"]["boot"], past)
    require(plan["bytes"] + INSTALL_OVERHEAD <= room["remaining"], "STORAGE_BUDGET", 3)


def apply(row: Record, install: Record, inputs: Record, gpu: bool, past: list[Allocation]) -> None:
    """Add explicit per-node reasons without promoting a blocked or stale candidate."""
    room = budget(row["host"], row["observed"]["capacity_group"], install["node"]["boot"], past)
    row["budget"] = dict(room, requested=records.allowance(inputs))
    if row["budget"]["requested"] > room["remaining"]:
        row["blocked"].append("STORAGE_BUDGET")
    if inputs["seconds"] > room["short_seconds"] and room["extended"]:
        row["blocked"].append("LONG_JOB_BUDGET")
    if gpu:
        if room["gpu_held"]:
            row["waiting"].append("HOST_GPU_HELD")
        if room["gpu_total"] >= room["gpu_limit"]:
            row["waiting"].append("GPU_BUDGET")
    if row["blocked"]:
        row["status"] = "BLOCKED"
    elif row["waiting"]:
        row["status"] = "WAITING"
