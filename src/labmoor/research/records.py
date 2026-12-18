"""Additive plans, queue records and same-Attempt evidence in the original SQLite ledger."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..execution import ledger
from ..private import Record, decode, digest, encode, require
from ..scheduling import spec
from . import access, deployment, evidence
from . import protocol as wire

DONE = evidence.TERMINAL | {"NOT_SENT"}
HELD = frozenset({"PREPARING", "IN_FLIGHT", "AMBIGUOUS", "OBSERVED"})


@contextmanager
def transaction(home: Path) -> Iterator[sqlite3.Connection]:
    with access.transaction(home) as db:
        deployment.table(db)
        db.execute(
            "CREATE TABLE IF NOT EXISTS research_plans "
            "(id TEXT PRIMARY KEY, run TEXT UNIQUE, digest TEXT UNIQUE, body BLOB)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS research_runs "
            "(id TEXT PRIMARY KEY, attempt TEXT UNIQUE, plan TEXT UNIQUE, digest TEXT, body BLOB)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS research_segments "
            "(run TEXT, name TEXT, start INTEGER, identity TEXT, digest TEXT, body BLOB, "
            "PRIMARY KEY(run,name,start))"
        )
        yield db


def plan_digest(plan: Record) -> str:
    return wire.h("plan", plan)


def save_plan(db: sqlite3.Connection, plan: Record) -> str:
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
    data = decode(row[2])
    require(
        data["run"] == row[0] and data["id"] == key and row[1] == plan_digest(data),
        "PLAN_CORRUPT",
        5,
    )
    require(data["operator"] == ledger.actor(), "OPERATOR_MISMATCH", 3)
    return data


def load(db: sqlite3.Connection, key: str) -> tuple[Record, Record]:
    row = db.execute(
        "SELECT plan,attempt,digest,body FROM research_runs WHERE id=?", (key,)
    ).fetchone()
    require(row, "UNKNOWN_RESEARCH_RUN")
    entry = decode(row[3])
    preview = plan(db, row[0])
    sub = entry["submission"]
    require(
        digest(entry) == row[2]
        and sub["run"] == key == preview["run"]
        and sub["attempt"] == row[1] == preview["attempt"]
        and sub["plan"] == plan_digest(preview)
        and sub["contract"] == preview["contract"]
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
    if status is not None:
        facts = evidence.replay(sub, status["events"], preview["node"])
        require(
            all(facts[k] == status[k] for k in facts)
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


def keys(db: sqlite3.Connection) -> list[str]:
    return [r[0] for r in db.execute("SELECT id FROM research_runs ORDER BY rowid DESC")]


def save(db: sqlite3.Connection, entry: Record, action: str) -> None:
    run = entry["submission"]["run"]
    db.execute(
        "UPDATE research_runs SET digest=?,body=? WHERE id=?", (digest(entry), encode(entry), run)
    )
    load(db, run)
    ledger.audit(db, run, "research-" + action, entry["phase"])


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
        inputs = preview["contract"]["inputs"]
        target = preview["placement"]
        holds.append(
            dict(
                host=target["host"],
                capacity_group=preview["capacity_group"],
                devices=target["devices"],
                run_id=run,
                cpu=inputs["cpu"],
                memory_mib=inputs["memory_mib"],
            )
        )
    return holds


def cost(preview: Record) -> int:
    inputs = preview["contract"]["inputs"]
    # Project caches, workspace output and remote checkpoints remain cooperative.
    return int(
        inputs["manifest"]["bytes"]
        + 2 * inputs["log_bytes"]
        + inputs["artifact_bytes"]
        + preview["scratch_bytes"]
        + 1024**2
    )


def budgets(db: sqlite3.Connection, preview: Record, exclude: str | None = None) -> None:
    host = preview["placement"]["host"]
    device = preview["contract"]["gpu"]
    used = 0
    active = long_jobs = 0
    for run in keys(db):
        if run == exclude:
            continue
        plan, entry = load(db, run)
        if entry["phase"] == "NOT_SENT":
            continue
        same = plan["capacity_group"] == preview["capacity_group"]
        if same:
            used += cost(plan)
        if plan["contract"]["inputs"]["seconds"] > 900:
            long_jobs += 1
        if entry["phase"] not in HELD:
            continue
        if device and plan["contract"]["gpu"]:
            require(not same, "HOST_GPU_HELD", 3)
            active += 1
        if entry["phase"] in ("PREPARING", "IN_FLIGHT", "AMBIGUOUS") or (
            entry.get("status") and entry["status"]["execution"] == "UNKNOWN"
        ):
            require(plan["input_identity"] != preview["input_identity"], "RECONCILE_FIRST", 3)
    for row in db.execute("SELECT body FROM research_deployments WHERE host=?", (host,)):
        used += int(decode(row[0])["bytes"]) + 65536
    require(used + cost(preview) <= access.MAX_STORAGE, "STORAGE_BUDGET", 3)
    require(active < 2, "GPU_BUDGET", 3)
    if preview["contract"]["inputs"]["seconds"] > 900:
        require(not long_jobs, "LONG_JOB_BUDGET", 3)


def describe(preview: Record, entry: Record) -> Record:
    status = entry["status"]
    from .. import state

    observed = status["observed_at"] if status else None
    age = (state.now() - spec.timestamp(observed)).total_seconds() if observed else None
    fresh = age is not None and 0 <= age < 60 and not entry["error"]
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
        else ("NOT_SENT" if entry["phase"] == "NOT_SENT" else "UNKNOWN"),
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
