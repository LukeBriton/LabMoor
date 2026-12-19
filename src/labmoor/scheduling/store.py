"""Additive local tables in the existing ledger. Cross-check queue and execution records."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..execution import codec, ledger
from ..private import Record, decode, digest, encode, local_file, require
from ..snapshot import policy


@contextmanager
def transaction(home: Path) -> Iterator[sqlite3.Connection]:
    home = local_file(home).absolute()
    require(".." not in home.parts, "INVALID_ROOT")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    policy.tree(home)
    with ledger.transaction(home) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS queue_plans (id TEXT PRIMARY KEY, "
            "digest TEXT NOT NULL UNIQUE, body BLOB NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS queue_runs (id TEXT PRIMARY KEY, "
            "plan TEXT NOT NULL UNIQUE, digest TEXT NOT NULL, body BLOB NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS queue_order (plan TEXT PRIMARY KEY, "
            "at TEXT NOT NULL, sample TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS queue_history (id TEXT, attempt TEXT PRIMARY KEY, "
            "plan TEXT UNIQUE, approval BLOB, submission BLOB, state BLOB)"
        )
        yield db


def plan_hash(body: Record) -> str:
    return digest(["queue-plan-v1", body])


def load_plan(db: sqlite3.Connection, key: str) -> Record:
    row = db.execute("SELECT digest,body FROM queue_plans WHERE id=?", (key,)).fetchone()
    require(row, "UNKNOWN_PLAN")
    plan = decode(row[1])
    require(row[0] == plan_hash(plan) and key == plan["plan_id"], "PLAN_CORRUPT", 5)
    require(plan["operator"] == ledger.actor(), "OPERATOR_MISMATCH", 3)
    return plan


def load(db: sqlite3.Connection, key: str) -> tuple[Record, Record]:
    row = db.execute("SELECT plan,digest,body FROM queue_runs WHERE id=?", (key,)).fetchone()
    require(row, "UNKNOWN_QUEUE_RUN")
    item = decode(row[2])
    plan = load_plan(db, item.get("placement_id", row[0]))
    require(
        row[1] == digest(item)
        and item["run_id"] == plan["run_id"] == key
        and item["approval"]["plan_digest"] == plan_hash(plan)
        and item["approval"]["target"] == plan["selected"],
        "QUEUE_CORRUPT",
        5,
    )
    if "placement_id" in item or plan["plan_id"] != row[0] or item.get("placement_history"):
        verify_placements(db, row[0], plan, item)
    verify_attempts(db, plan, item)
    return plan, item


def verify_placements(db: sqlite3.Connection, first: str, plan: Record, item: Record) -> None:
    """Follow approved changes back to the original enqueue, never a second Run."""
    history = item.get("placement_history")
    require(history and item.get("placement_id") == plan["plan_id"], "QUEUE_CORRUPT", 5)
    assert history is not None
    current = plan
    for number, prior in reversed(list(enumerate(history, 1))):
        old = load_plan(db, prior["plan_id"])
        require(
            current["action"] == "revise-placement"
            and current["revision"] == number
            and current["previous"] == digest(prior)
            and current["prior_plan"] == plan_hash(old)
            and current["prior_target"] == old["selected"]
            and prior["approval"]["plan_digest"] == plan_hash(old)
            and prior["approval"]["target"] == old["selected"]
            and all(
                old[k] == current[k]
                for k in (
                    "run_id",
                    "input",
                    "input_digest",
                    "observation_source",
                    "fixture",
                    "declaration",
                )
            ),
            "QUEUE_CORRUPT",
            5,
        )
        current = old
    require(
        current["plan_id"] == first and current["action"] == "freeze-local-queue",
        "QUEUE_CORRUPT",
        5,
    )


def verify_attempts(db: sqlite3.Connection, plan: Record, item: Record) -> None:
    run = item["run_id"]
    linked = [a for a in item["attempts"] if "intent" in a]
    rows = db.execute(
        "SELECT attempt,plan,approval,submission,state FROM queue_history "
        "WHERE id=? ORDER BY rowid",
        (run,),
    ).fetchall()
    active = db.execute(
        "SELECT attempt,plan,approval,submission,state FROM runs WHERE id=?", (run,)
    ).fetchone()
    require(bool(active) == bool(linked), "QUEUE_LEDGER_CONFLICT", 5)
    if active:
        ledger.load_current(db, run)
        rows.append(active)
    require(len(rows) == len(linked), "QUEUE_LEDGER_CONFLICT", 5)
    for attempt, (key, preview, approval, submission, state) in zip(linked, rows, strict=True):
        entry = db.execute("SELECT digest,body FROM plans WHERE id=?", (preview,)).fetchone()
        require(entry, "QUEUE_LEDGER_CONFLICT", 5)
        body = decode(entry[1])
        link = attempt["intent"]
        sub = decode(submission)
        approved = decode(approval)
        if body.get("mode") == "queue-cpu":
            record = decode(state)
            require(
                record.get("queue_cpu") is True
                and body["contract"] == item.get("contract")
                and record["boot_expected"] == body["contract"]["boot"]
                and record["execution"] == link["execution"]
                and any(
                    g["grant_id"] == record["grant"] == body["grant"]
                    and g["contract"] == body["contract"]
                    for g in item.get("grants", [])
                ),
                "QUEUE_LEDGER_CONFLICT",
                5,
            )
        require(
            body.get("mode")
            == ("queue-cpu" if plan["observation_source"] == "p01-cache" else "queue-fixture")
            and body["queue_input"] == plan["input_digest"] == attempt["input_digest"]
            and attempt["plan_digest"] == plan_hash(plan)
            and body["number"] == attempt["number"]
            and entry[0] == codec.fingerprint("plan", body) == link["plan_digest"]
            and preview == body["plan_id"] == link["plan_id"]
            and key == attempt["attempt_id"] == body["attempt_id"] == sub["attempt_id"]
            and run == body["run_id"] == sub["run_id"]
            and body["queue_digest"] == plan_hash(plan)
            and body["reservation"] == attempt["binding"]
            and body["target"] == attempt["target"] == plan["selected"]
            and sub["submission_digest"] == link["submission_digest"]
            and approved["approval_id"] == link["approval_id"] == sub["approval_id"]
            and digest([approved, sub, decode(state)]) == link["record_digest"],
            "QUEUE_LEDGER_CONFLICT",
            5,
        )
    if linked and linked[-1]["state"] in ("PREPARING", "IN_FLIGHT"):
        require(
            linked[-1] == item["attempts"][-1] and item["phase"] == linked[-1]["state"],
            "QUEUE_LEDGER_CONFLICT",
            5,
        )


def save(db: sqlite3.Connection, plan: Record, item: Record, action: str) -> None:
    key = plan["run_id"]
    if action == "enqueue":
        db.execute(
            "INSERT INTO queue_runs VALUES (?,?,?,?)",
            (key, plan["plan_id"], digest(item), encode(item)),
        )
    else:
        db.execute(
            "UPDATE queue_runs SET digest=?,body=? WHERE id=?", (digest(item), encode(item), key)
        )
    ledger.audit(db, key, "queue/" + action, item["phase"] + "/" + item["check"]["status"])


def keys(db: sqlite3.Connection) -> list[str]:
    orphan = db.execute(
        "SELECT 1 FROM runs r JOIN plans p ON r.plan=p.id LEFT JOIN queue_runs q ON r.id=q.id "
        "WHERE p.source IN ('queue-fixture','queue-cpu') AND q.id IS NULL LIMIT 1"
    ).fetchone()
    require(not orphan, "QUEUE_LEDGER_CONFLICT", 5)
    return [row[0] for row in db.execute("SELECT id FROM queue_runs ORDER BY rowid DESC")]


def reservations(db: sqlite3.Connection, source: str, exclude: str | None = None) -> list[Record]:
    result = []
    if source == "p01-cache":
        from ..research import records

        result.extend(records.reservations(db, exclude))
    result.extend(queue_holds(db, source, exclude))
    return result


def queue_holds(db: sqlite3.Connection, source: str, exclude: str | None = None) -> list[Record]:
    result = []
    for key in keys(db):
        if key == exclude:
            continue
        plan, item = load(db, key)
        if plan["observation_source"] != source or item["phase"] not in (
            "RESERVED",
            "AMBIGUOUS",
            "PREPARING",
            "IN_FLIGHT",
        ):
            continue
        target = plan["selected"]
        obs = next(r["observed"] for r in plan["candidates"] if r["host"] == target["host"])
        job = plan["input"]["job"]
        result.append(
            dict(
                host=target["host"],
                capacity_group=obs.get("capacity_group") or target["profile"],
                legacy_address=source == "p01-cache" and "capacity_group" not in obs,
                devices=target["devices"],
                run_id=key,
                cpu=job["cpu"],
                memory_mib=job["memory_mib"],
            )
        )
    return result
