"""Capacity accounting before ranking and again at both send gates."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..execution import codec
from ..private import Problem, Record, require
from ..scheduling import planner, spec
from . import access, deployment, records
from . import protocol as wire

INSTALL_OVERHEAD = 65536


@dataclass(frozen=True)
class Allocation:
    host: str
    boot: str
    group: str | None
    storage: int
    active_gpu: bool = False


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
        gpu_limit=None,
    )


def _reservation(host: str, group: str, boot: str, row: Record) -> Record:
    """Explain the first matching condition for a hold already selected by local_holds."""
    if row["host"].lower() == host.lower():
        match = "host"
    elif group and row.get("capacity_group") == group:
        match = "group"
    elif boot and row.get("boot") == boot:
        match = "boot"
    else:
        match = "legacy"

    # Queue IDs can also be UUIDs. Only v3 holds carry a boot identity.
    run = row.get("run_id") if row.get("boot") and "legacy_address" not in row else None
    if run is not None:
        try:
            codec.uuid(run)
        except Problem:
            run = None
    return dict(
        run=run,
        match=match,
        cpu=row["cpu"],
        memory_mib=row["memory_mib"],
        gpu_count=len(row["devices"]),
    )


def overview(
    host: str, group: str, boot: str, past: list[Allocation], holds: list[Record]
) -> Record:
    local = planner.local_holds(holds, host, group, boot)
    return dict(
        **budget(host, group, boot, past),
        # Two logs and the result budget are each at least one byte, before adding source.
        minimum_job_bytes=records.SCRATCH_BYTES + 1024**2 + 3,
        held=len(local),
        cpu=sum(row["cpu"] for row in local),
        memory_mib=sum(row["memory_mib"] for row in local),
        legacy=sum("boot" not in row for row in local),
        reservations=[_reservation(host, group, boot, row) for row in local],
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


def check_cpu(plan: Record, observed: Record) -> None:
    """Worker affinity can be smaller than os.cpu_count() in the hardware probe."""
    selected = plan["choice"]["candidates"][0]
    held = selected["observed"]["cpu"] - selected["available"]["cpu"]
    require(held + plan["contract"]["inputs"]["cpu"] <= observed["cpu"], "CPU_RESERVED", 3)


def apply(row: Record, install: Record, inputs: Record, past: list[Allocation]) -> None:
    """Add explicit per-node reasons without promoting a blocked or stale candidate."""
    room = budget(row["host"], row["observed"]["capacity_group"], install["node"]["boot"], past)
    # UUID holds and remaining CPU/memory are checked by planner.candidate. A GPU
    # count on an unrelated host must not invalidate another reviewed decision.
    row["budget"] = dict(
        storage=room["storage"],
        remaining=room["remaining"],
        limit=room["limit"],
        requested=records.allowance(inputs),
        # 3.1-era detail readers index these keys. The obsolete policy fields
        # and the controller-wide count are deliberately absent from admission.
        gpu_held=room["gpu_held"],
        gpu_total=None,
        gpu_limit=None,
        extended=None,
        short_seconds=None,
    )
    if inputs["cpu"] > deployment.CPU_LIMITS[install["version"]]:
        row["blocked"].append("RUNNER_CPU_LIMIT")
    maximum = deployment.TIME_LIMITS[install["version"]]
    if maximum is not None and not 1 <= inputs["seconds"] <= maximum:
        row["blocked"].append("RUNNER_TIME_LIMIT")
    if row["budget"]["requested"] > room["remaining"]:
        row["blocked"].append("STORAGE_BUDGET")
    if row["blocked"]:
        row["status"] = "BLOCKED"
    elif row["waiting"]:
        row["status"] = "WAITING"
