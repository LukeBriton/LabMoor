"""Additive plans, queue records and same-Attempt evidence in the original SQLite ledger."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path

from ..execution import layout, ledger
from ..private import Problem, Record, decode, digest, encode, require
from ..scheduling import spec
from . import access, deployment, evidence, fences, offline, refusals
from . import protocol as wire

DONE = evidence.TERMINAL | {"NOT_SENT"}
HELD = frozenset({"PREPARING", "IN_FLIGHT", "AMBIGUOUS", "OBSERVED"})


@contextmanager
def transaction(home: Path) -> Iterator[sqlite3.Connection]:
    with access.transaction(home) as db:
        deployment.table(db)
        ledger.ensure(
            db, "research_plans", "research_plan_closures", "research_runs", "research_segments"
        )
        yield db


@contextmanager
def browse(home: Path) -> Iterator[sqlite3.Connection]:
    """Only first use needs setup. Never retry an error from the reader as a writer."""
    with ExitStack() as stack:
        try:
            db = stack.enter_context(offline.view(home))
        except Problem as exc:
            if exc.code not in {"LEDGER_MISSING", "RESEARCH_LEDGER_MISSING"}:
                raise
            with transaction(home) as setup:
                require(
                    not setup.execute(
                        "SELECT 1 FROM audit WHERE operation IN "
                        "('research-plan','research-reserve') LIMIT 1"
                    ).fetchone(),
                    "RESEARCH_LEDGER_MISSING",
                    3,
                )
            db = stack.enter_context(offline.view(home))
        yield db


def plan_digest(plan: Record) -> str:
    return wire.h("plan", plan)


def open_plan(db: sqlite3.Connection, key: str) -> None:
    fences.open_plan(db, key)


def _open_condition(db: sqlite3.Connection) -> str:
    fences.reservations(db)
    query = "WHERE NOT EXISTS (SELECT 1 FROM research_runs AS r WHERE r.id=p.run) "
    if fences.closures(db):
        query += "AND NOT EXISTS (SELECT 1 FROM research_plan_closures AS c WHERE c.plan=p.id) "
    return query


def pending(db: sqlite3.Connection, count: int, before: str | None = None) -> list[str]:
    where = "FROM research_plans AS p " + _open_condition(db)
    params: list[int] = []
    if before is not None:
        row = db.execute("SELECT rowid FROM research_plans WHERE id=?", (before,)).fetchone()
        require(row, "UNKNOWN_PLAN")
        where += "AND p.rowid < ? "
        params.append(row[0])
    return [
        r[0]
        for r in db.execute(
            "SELECT p.id " + where + "ORDER BY p.rowid DESC LIMIT ?", [*params, count]
        )
    ]


def save_plan(db: sqlite3.Connection, plan: Record) -> str:
    fences.index(db)
    fingerprint = plan_digest(plan)
    db.execute(
        "INSERT INTO research_plans VALUES(?,?,?,?)",
        (plan["id"], plan["run"], fingerprint, encode(plan)),
    )
    ledger.audit(db, plan["id"], "research-plan", fingerprint)
    return fingerprint


def plan(db: sqlite3.Connection, key: str) -> Record:
    row = db.execute("SELECT run,digest,body FROM research_plans WHERE id=?", (key,)).fetchone()
    require(row, "UNKNOWN_PLAN")
    actor = ledger.actor()
    item = checked_plan(key, row[0], row[1], row[2], actor)
    fences.planned(db, key, row[1], actor)
    return item


def checked_plan(key: str, run: str, checksum: str, body: bytes, actor: str) -> Record:
    data = decode(body)
    require(
        data["run"] == run and data["id"] == key and checksum == plan_digest(data),
        "PLAN_CORRUPT",
        5,
    )
    require(data["operator"] == actor, "OPERATOR_MISMATCH", 3)
    return data


def audited_plans(db: sqlite3.Connection, *, pending_only: bool = False) -> Iterator[Record]:
    """Stream checked plans. Do not keep manifests or audit decisions beyond this read."""
    operator = ledger.actor()
    where = _open_condition(db) + "ORDER BY p.rowid DESC" if pending_only else ""
    query = "SELECT p.id,p.run,p.digest,p.body "
    indexed = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (layout.INDEX,)
    ).fetchone()
    if not indexed:
        # Early ledgers already have a bounded audit cache for one read transaction.
        for key, run, checksum, body in db.execute(query + "FROM research_plans AS p " + where):
            item = checked_plan(key, run, checksum, body, operator)
            fences.planned(db, key, checksum, operator)
            yield item
        return

    # A missing audit must remain visible. Detect even identical duplicate receipts
    # before yielding the first copy, including when a caller reads only one row.
    query += (
        ",a.actor,a.outcome,EXISTS (SELECT 1 FROM audit d WHERE d.subject=p.id "
        "AND d.operation='research-plan' AND d.rowid<>a.rowid) "
        "FROM research_plans AS p LEFT JOIN audit AS a ON a.subject=p.id "
        "AND a.operation='research-plan' "
    )
    for key, run, checksum, body, actor, proof, duplicate in db.execute(query + where):
        item = checked_plan(key, run, checksum, body, operator)
        require(not duplicate and actor == operator and proof == checksum, "PLAN_HISTORY", 5)
        yield item


def open_plans(db: sqlite3.Connection) -> Iterator[Record]:
    """Return checked pending entries from newest to oldest."""
    return audited_plans(db, pending_only=True)


def replay(db: sqlite3.Connection, key: str) -> tuple[Record, Record]:
    """Validate the row alone for diagnostics. Operational readers must also check history."""
    row = db.execute(
        "SELECT plan,attempt,digest,body FROM research_runs WHERE id=?", (key,)
    ).fetchone()
    if row is None:
        fences.missing(db, key)
    require(row, "UNKNOWN_RESEARCH_RUN")
    entry = decode(row[3])
    preview = plan(db, row[0])
    sub = entry["submission"]
    require(
        digest(entry) == row[2]
        and sub["run"] == key == preview["run"]
        and sub["attempt"] == row[1] == preview["attempt"]
        and sub["plan"] == plan_digest(preview)
        and encode(sub["contract"]) == encode(preview["contract"])
        and entry["submission_digest"] == wire.submission(sub)
        and sub["approval"] == wire.h("approval", entry["approval"])
        and entry["approval"]["plan"] == sub["plan"]
        and entry["approval"]["operator"] == ledger.actor(),
        "LEDGER_CONFLICT",
        5,
    )
    status = entry["status"]
    phase = entry["phase"]
    require(phase in HELD | DONE, "LEDGER_CONFLICT", 5)
    if "refusal" in entry:
        refusals.before(entry)
    elif status is not None:
        facts = evidence.replay(sub, status["events"], preview["node"])
        require(
            # Python equality accepts True == 1 == 1.0. Storage and process evidence may not.
            encode(facts) == encode({k: status[k] for k in facts})
            and (
                phase == facts["phase"]
                if facts["phase"] in evidence.TERMINAL
                else phase == "OBSERVED"
            ),
            "LEDGER_CONFLICT",
            5,
        )
    else:
        require(phase in {"PREPARING", "IN_FLIGHT", "NOT_SENT", "AMBIGUOUS"}, "LEDGER_CONFLICT", 5)
    return preview, entry


def history(db: sqlite3.Connection, preview: Record, entry: Record) -> None:
    fences.state(db, preview["run"], entry)
    if "refusal" in entry:
        refusals.history(db, entry, entry["error"], final=True)


def load(db: sqlite3.Connection, key: str) -> tuple[Record, Record]:
    preview, entry = replay(db, key)
    history(db, preview, entry)
    return preview, entry


def keys(db: sqlite3.Connection) -> list[str]:
    return fences.reservations(db)


def save(db: sqlite3.Connection, entry: Record, action: str) -> None:
    fences.index(db)
    run = entry["submission"]["run"]
    db.execute(
        "UPDATE research_runs SET digest=?,body=? WHERE id=?", (digest(entry), encode(entry), run)
    )
    ledger.audit(db, run, "research-" + action, entry["phase"])
    ledger.audit(db, run, "research-state", digest(entry))
    load(db, run)


def vram_budget(preview: Record, entry: Record) -> Record | None:
    """A held UUID is exclusive until both launch evidence and running state are known."""
    contract = preview["contract"]
    cards = wire.cards(contract["gpu"])
    status = entry["status"]
    if (
        not cards
        or contract.get("runner") not in wire.BUDGET_RUNNERS
        or entry["phase"] != "OBSERVED"
        or not status
        or status["phase"] != "STARTED"
        or status["execution"] != "RUNNING"
        or status["pending"]
        or status["reason"]
        or status["error"]
        or entry["error"]
        or entry["cancel"]
    ):
        return None
    require(
        preview["placement"]["devices"] == [c["uuid"] for c in cards]
        and entry["preflight"]
        and entry["preflight"]["contract"] == wire.h("contract", contract),
        "LEDGER_CONFLICT",
        5,
    )
    checked = entry["preflight"]["observed"]
    evidence.admission(contract, checked)
    # replay() already verified the unique spawn event and its capacity receipt.
    spawned = next(e["data"]["capacity"] for e in status["events"] if e["kind"] == "spawn")
    budgets = {
        gpu["uuid"]: _budget(contract, gpu, min(before["free_mib"], after["free_mib"]))
        for gpu, before, after in zip(
            cards, wire.cards(checked["gpu"]), wire.cards(spawned["gpu"]), strict=True
        )
    }
    return budgets


def _budget(contract: Record, gpu: Record, free: int) -> Record:
    prior = gpu.get("shared", {})
    # Count existing budgets only once. Keep the original external footprint even
    # when the first member of a group finishes before a later one.
    capacity = min(prior.get("capacity_mib", gpu["total_mib"]), prior.get("reserved_mib", 0) + free)
    return dict(
        deployment=contract["deployment"],
        uuid=gpu["uuid"],
        driver=gpu["driver"],
        total_mib=gpu["total_mib"],
        requested_mib=gpu["min_free_mib"],
        capacity_mib=capacity,
    )


def reservation(preview: Record, entry: Record) -> Record:
    inputs = preview["contract"]["inputs"]
    target = preview["placement"]
    hold = dict(
        host=target["host"],
        capacity_group=preview["capacity_group"],
        boot=preview["node"]["boot"],
        devices=target["devices"],
        run_id=preview["run"],
        cpu=inputs["cpu"],
        memory_mib=inputs["memory_mib"],
    )
    budget = vram_budget(preview, entry)
    if budget:
        if len(budget) == 1:
            hold["vram"] = next(iter(budget.values()))
        else:
            hold["vram_by_device"] = budget
    return hold


def reservations(db: sqlite3.Connection, exclude: str | None = None) -> list[Record]:
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_runs'"
    ).fetchone():
        return []
    holds = []
    for run in keys(db):
        if run == exclude:
            continue
        preview, entry = load(db, run)
        if entry["phase"] not in HELD:
            continue
        holds.append(reservation(preview, entry))
    return holds


SCRATCH_BYTES = 64 * 1024**2
METADATA_BYTES = 1024**2


def allowance(inputs: Record, scratch: int = SCRATCH_BYTES) -> int:
    # Project caches, workspace output and remote checkpoints remain cooperative.
    return int(
        inputs["manifest"]["bytes"]
        + 2 * inputs["log_bytes"]
        + inputs["artifact_bytes"]
        + scratch
        + METADATA_BYTES
    )


def cost(preview: Record) -> int:
    return allowance(preview["contract"]["inputs"], preview["scratch_bytes"])


def addressable(entry: Record) -> bool:
    return entry["phase"] not in ("PREPARING", "NOT_SENT") and "refusal" not in entry


def storage_charge(preview: Record, entry: Record) -> tuple[int, int]:
    """Return the current charge and its minimum after a verified directory measurement."""
    phase = entry["phase"]
    if phase == "NOT_SENT":
        return 0, 0
    if phase in HELD:
        return cost(preview), cost(preview)
    if "refusal" in entry:
        refusals.before(entry)
        charge = preview["contract"]["inputs"]["manifest"]["bytes"] + METADATA_BYTES
        return charge, charge
    status = entry["status"]
    require(
        phase in evidence.TERMINAL and status and status["phase"] == phase == status["execution"],
        "LEDGER_CONFLICT",
        5,
    )
    inputs = preview["contract"]["inputs"]
    base = inputs["manifest"]["bytes"] + METADATA_BYTES
    if phase == "REJECTED":
        # No child was launched. Publication may already have left source and a receipt.
        return base, base
    # records.load has replayed the terminal file list. A missing file has no retained
    # bytes, but an unreadable or over-limit object must not be treated as empty.
    files = status["files"]
    sealed = sum(f["bytes"] for f in files if not f["error"] and f["kind"] != "checkpoint")
    checkpoints = sum(f["bytes"] for f in files if not f["error"] and f["kind"] == "checkpoint")
    floor = base + sealed + checkpoints
    workspace = max(preview["scratch_bytes"], checkpoints)
    if status["error"] or any(f["error"] not in (None, "MISSING") for f in files):
        # A known large checkpoint must not absorb the allowance for unreadable files.
        return allowance(inputs, workspace), floor
    # The workspace allowance includes checkpoints. Only an independent measurement
    # covers the unindexed caches and temporary files left behind by a child.
    return base + sealed + workspace, floor


STATUS_AGE = 60


def describe(preview: Record, entry: Record, *, as_of: datetime | None = None) -> Record:
    status = entry["status"]
    from .. import state

    observed = status["observed_at"] if status else None
    age = ((as_of or state.now()) - spec.timestamp(observed)).total_seconds() if observed else None
    fresh = age is not None and 0 <= age < STATUS_AGE and not entry["error"]
    return dict(
        run=preview["run"],
        attempt=preview["attempt"],
        placement=preview["placement"],
        project=preview["settings"]["project"],
        group=preview["settings"]["group"],
        phase=entry["phase"],
        created_at=entry["approval"]["at"],
        observed_at=observed,
        execution=status["execution"]
        if status
        else (entry["phase"] if entry["phase"] in DONE else "UNKNOWN"),
        observation="UNREACHABLE"
        if (entry["error"] or "").startswith("SSH_")
        else "FRESH"
        if fresh
        else "STALE"
        if observed
        else "NEVER_OBSERVED",
        control="CANCEL_REQUESTED" if entry["cancel"] else "NONE",
        error=entry["error"] or (status["error"] if status else None),
        code=status["code"] if status else None,
        held=entry["phase"] in HELD,
        snapshot=preview["contract"]["snapshot"],
        submission=entry["submission_digest"],
    )
