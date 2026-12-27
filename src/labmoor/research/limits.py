"""Capacity accounting before ranking and again at both send gates."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, digest, require
from ..scheduling import planner, spec
from . import access, deployment, offline, records, storage_budget, usage
from . import protocol as wire

INSTALL_OVERHEAD = 65536


@dataclass(frozen=True)
class Allocation:
    host: str
    boot: str
    group: str | None
    storage: int
    active_gpu: bool = False
    declared: int | None = None
    held: bool = False
    receipt: str | None = None
    floor: int = 0
    measurement: usage.Measurement | None = None
    reconciled: bool = False
    deployment: str | None = None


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
    held = entry["phase"] in records.HELD
    storage, floor = records.storage_charge(plan, entry)
    receipt = None
    if not held and records.addressable(entry):
        receipt = usage.reference(contract["deployment"], plan["attempt"], usage.receipt(entry))
    return Allocation(
        plan["placement"]["host"],
        plan["node"]["boot"],
        plan["capacity_group"],
        storage,
        active_gpu=contract["gpu"] is not None and held,
        declared=records.cost(plan) if entry["phase"] != "NOT_SENT" else 0,
        held=held,
        receipt=receipt,
        floor=floor,
        reconciled="refusal" in entry,
        deployment=plan["deployment"],
    )


def installed(
    db: sqlite3.Connection, include: set[str] | None = None, *, home: Path | None = None
) -> list[Allocation]:
    past = []
    measured = usage.measurements(db)
    for key, item, group in storage_budget.sites(db, home):
        if include is not None and key not in include:
            continue
        past.append(
            Allocation(
                item["host"],
                item["node"]["boot"],
                group,
                item["bytes"] + INSTALL_OVERHEAD,
                measurement=measured.get(digest(item["target"])),
                deployment=key,
            )
        )
    return past


def allocations(
    db: sqlite3.Connection,
    inputs: Record | None = None,
    now: str | None = None,
    exclude: str | None = None,
    *,
    home: Path | None = None,
    holds: list[Record] | None = None,
) -> list[Allocation]:
    """Replay each attempt once for charges and, when planning, its compute reservation."""
    current = invocation(inputs) if inputs is not None else None
    past = installed(db, home=home)
    if not offline.optional(db, "research_runs", "research-reserve"):
        return past
    pending = []
    for run in records.keys(db):
        if run == exclude:
            continue
        plan, entry = records.load(db, run)
        if entry["phase"] == "NOT_SENT":
            continue
        contract = plan["contract"]
        if current is not None:
            assert now is not None
            if uncertain(entry, now):
                require(invocation(contract["inputs"]) != current, "RECONCILE_FIRST", 3)
        item = charge(plan, entry)
        past.append(item)
        if holds is not None and item.held:
            pending.append(records.reservation(plan, entry))
    if holds is not None:
        holds.extend(pending)
    return past


def storage_totals(nearby: list[Allocation]) -> Record:
    """Replace only a measured deployment and its exact set of immutable receipts."""
    parts = {
        name: dict(bytes=0, deployments=0, attempts=0)
        for name in ("pending", "reconciled", "estimated", "installations", "measured", "fallback")
    }
    declared = sum(item.storage if item.declared is None else item.declared for item in nearby)
    receipts: dict[str, Allocation] = {}
    for item in nearby:
        if item.receipt:
            require(item.receipt not in receipts, "MEASUREMENT_CONFLICT", 5)
            receipts[item.receipt] = item
            continue
        if item.measurement is not None:
            continue
        if item.held:
            group = "pending"
        elif item.reconciled:
            group = "reconciled"
        elif item.declared is None:
            group = "installations"
        else:
            group = "estimated"
        parts[group]["bytes"] += item.storage
        parts[group]["deployments" if group == "installations" else "attempts"] += 1
    for install in nearby:
        meter = install.measurement
        if meter is None:
            continue
        require(meter.receipts <= receipts.keys(), "MEASUREMENT_CONFLICT", 5)
        covered = [receipts.pop(key) for key in meter.receipts]
        estimate = install.storage + sum(item.storage for item in covered)
        minimum = install.storage + sum(item.floor for item in covered)
        # A failed recheck cannot prove a saving or erase a larger known footprint.
        part = parts["measured" if meter.allow_credit else "fallback"]
        part["bytes"] += max(minimum if meter.allow_credit else estimate, meter.size)
        part["attempts"] += len(covered)
        part["deployments"] += 1
    parts["estimated"]["bytes"] += sum(item.storage for item in receipts.values())
    parts["estimated"]["attempts"] += len(receipts)
    return dict(
        storage=sum(part["bytes"] for part in parts.values()),
        declared=declared,
        pending_bytes=parts["pending"]["bytes"],
        measured_attempts=parts["measured"]["attempts"],
        breakdown=parts,
    )


def headroom(storage: int, limit: int) -> Record:
    """The minimum covers one source byte, two one-byte logs and one artifact byte."""
    minimum = records.SCRATCH_BYTES + records.METADATA_BYTES + 4
    return dict(
        remaining=max(0, limit - storage),
        over_limit_bytes=max(0, storage - limit),
        minimum_job_bytes=minimum,
        base_shortfall_bytes=max(0, storage + minimum - limit),
    )


def budget(
    host: str, group: str, boot: str, past: list[Allocation], *, limit: int | None = None
) -> Record:
    """Return only admission counters, never the private grouping keys."""
    # Installation rows have no job declaration. Each allocation is counted once even
    # when multiple names, boots or capacity groups connect it to the same storage.
    sites = storage_budget.Locations(
        (item.host, item.group, item.boot) for item in past if item.declared is None
    )
    related = sites.related(host, group, {boot})
    nearby = [a for a in past if storage_budget.matches(related, a.host, a.group, a.boot)]
    totals = storage_totals(nearby)
    if limit is None:
        limit = access.MAX_STORAGE
    return dict(
        **totals,
        **headroom(totals["storage"], limit),
        limit=limit,
        gpu_held=any(
            item.active_gpu
            and (item.host.lower() == host.lower() or item.boot == boot or item.group == group)
            for item in nearby
        ),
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
    host: str,
    group: str,
    boot: str,
    past: list[Allocation],
    holds: list[Record],
    *,
    limit: int | None = None,
) -> Record:
    local = planner.local_holds(holds, host, group, boot)
    return dict(
        **budget(host, group, boot, past, limit=limit),
        held=len(local),
        cpu=sum(row["cpu"] for row in local),
        memory_mib=sum(row["memory_mib"] for row in local),
        legacy=sum("boot" not in row for row in local),
        reservations=[_reservation(host, group, boot, row) for row in local],
    )


def admit_install(
    db: sqlite3.Connection,
    plan: Record,
    authority: Record | None = None,
    *,
    home: Path | None = None,
) -> None:
    """Account for prior attempts and even unconfirmed installs before the install fence."""
    past = allocations(db, home=home)
    limit = storage_budget.effective(db, plan, home=home)
    room = budget(plan["host"], plan["capacity_group"], plan["node"]["boot"], past, limit=limit)
    require(plan["bytes"] + INSTALL_OVERHEAD <= room["remaining"], "STORAGE_BUDGET", 3)
    if authority is not None:
        require(limit == authority["max_storage"], "REVIEW_REQUIRED", 3)


def check_cpu(plan: Record, observed: Record) -> None:
    """Worker affinity can be smaller than os.cpu_count() in the hardware probe."""
    selected = plan["choice"]["candidates"][0]
    held = selected["observed"]["cpu"] - selected["available"]["cpu"]
    require(held + plan["contract"]["inputs"]["cpu"] <= observed["cpu"], "CPU_RESERVED", 3)


def apply(
    row: Record,
    install: Record,
    inputs: Record,
    past: list[Allocation],
    *,
    limit: int | None = None,
) -> None:
    """Add explicit per-node reasons without promoting a blocked or stale candidate."""
    room = budget(
        row["host"], row["observed"]["capacity_group"], install["node"]["boot"], past, limit=limit
    )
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
    if inputs["memory_mib"] > deployment.MEMORY_LIMITS[install["version"]]:
        row["blocked"].append("RUNNER_MEMORY_LIMIT")
    if install["version"] in deployment.FROZEN:
        if inputs["log_bytes"] > wire.LEGACY_STREAM:
            row["blocked"].append("RUNNER_LOG_LIMIT")
        if inputs["artifact_bytes"] > wire.LEGACY_ARTIFACT:
            row["blocked"].append("RUNNER_ARTIFACT_LIMIT")
    maximum = deployment.TIME_LIMITS[install["version"]]
    if maximum is not None and not 1 <= inputs["seconds"] <= maximum:
        row["blocked"].append("RUNNER_TIME_LIMIT")
    if row["budget"]["requested"] > room["remaining"]:
        row["blocked"].append("STORAGE_BUDGET")
    if row["blocked"]:
        row["status"] = "BLOCKED"
    elif row["waiting"]:
        row["status"] = "WAITING"
