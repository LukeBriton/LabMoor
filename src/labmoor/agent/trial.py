"""Single-use reviewed settings, persisted spending and exact original-Attempt supervision."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .. import state
from ..execution import codec, ledger
from ..private import Record, digest, require
from ..research import access, actions, offline, records
from ..research import protocol as wire
from . import study

START = "study-launch-v1"
WATCH = "study-watch-v1"
FETCH = "study-fetch-v1"
FILES = [*wire.LOGS, "metrics.json"]


def subject(key: str, index: int) -> str:
    return digest(["study-trial-v1", key, index])


def current(
    db: sqlite3.Connection, key: str, data: Record, index: int
) -> tuple[Record, Record | None]:
    codec.integer(index, 1, len(data["trials"]))
    slot = data["trials"][index - 1]
    rows = db.execute(
        "SELECT actor,operation,outcome FROM audit WHERE subject=? ORDER BY rowid LIMIT 8",
        (subject(key, index),),
    ).fetchall()
    count = sum(row[1] == WATCH for row in rows)
    fetched = any(row[1] == FETCH for row in rows)
    exists = db.execute("SELECT 1 FROM research_runs WHERE id=?", (slot["run"],)).fetchone()
    phase = "UNUSED"
    entry = None
    observed = None
    execution = "UNKNOWN"
    observation = "NEVER_OBSERVED"
    if rows:
        require(
            count <= study.STATUS_LIMIT
            and all(row[0] == ledger.actor() for row in rows)
            and [row[1] for row in rows] == [START] + [WATCH] * count + [FETCH] * int(fetched),
            "STUDY_HISTORY",
            5,
        )
        phase = "CHECK_REQUIRED"
    if exists:
        plan, entry = records.load(db, slot["run"])
        require(
            rows
            and rows[0][2] == records.plan_digest(plan)
            and study.fingerprint(plan) == slot["seal"]
            and plan["attempt"] == slot["attempt"],
            "STUDY_HISTORY",
            5,
        )
        phase = entry["phase"]
        status = entry["status"] or {}
        observed = status.get("observed_at")
        description = records.describe(plan, entry)
        execution = description["execution"]
        observation = description["observation"]
    copies = (entry or {}).get("copies", {})
    verified = sum(bool(copies.get(name, {}).get("verified")) for name in FILES)
    if phase == "UNUSED":
        step = "CHOOSE" if state.now().isoformat() < data["launch_before"] else "MANUAL"
    elif observation == "UNREACHABLE" and count:
        step = "MANUAL"
    elif (
        phase in ("OBSERVED", "AMBIGUOUS", "IN_FLIGHT")
        and count < study.STATUS_LIMIT
        and not fetched
    ):
        step = "CHECK"
    elif phase in ("FAILED", "CANCELLED", "SUCCEEDED") and not fetched and verified < 3:
        step = "FETCH"
    elif phase == "SUCCEEDED" and verified == 3:
        step = "ANALYZE"
    else:
        step = "MANUAL"
    return dict(
        trial=index,
        value=float(data["values"][index - 1]),
        phase=phase,
        execution=execution,
        observed_at=observed,
        checks_left=study.STATUS_LIMIT - count,
        verified_files=verified,
        observation=observation,
        next=step,
    ), entry


def status(home: Path, key: str, data: Record) -> list[Record]:
    with offline.view(home) as db:
        study.authorize(db, key, data)
        return [current(db, key, data, i + 1)[0] for i in range(len(data["trials"]))]


def approved(home: Path, key: str, data: Record, index: int, op: str, args: Record) -> None:
    slot = data["trials"][index - 1]
    review = actions.preview(home, op, args)
    req = review["request"]
    require(req["host"] == data["settings"]["hosts"][0], "STUDY_SCOPE", 3)
    if op == "launch":
        require(study.fingerprint(req["details"]["plan"]) == slot["seal"], "STUDY_CHANGED", 3)
    else:
        require(
            op in ("status", "sync")
            and req["recovery"] == slot["attempt"]
            and args["run"] == slot["run"],
            "STUDY_SCOPE",
            3,
        )
        if op == "sync":
            require(all(n in FILES for n in args["names"]), "STUDY_SCOPE", 3)
    with offline.view(home) as db:
        study.authorize(db, key, data)
    source = digest([study.subject(key), index, op, req["scope"], digest(review)])
    approval = actions.Decision("private-policy", digest(review), source, data["expires"])
    actions.perform(home, review, approval)


def launch(home: Path, key: str, data: Record, index: int) -> None:
    with access.writer(home), records.transaction(home) as db:
        study.authorize(db, key, data)
        require(state.now().isoformat() < data["launch_before"], "OBSERVATION_EXPIRED", 3)
        require(current(db, key, data, index)[0]["next"] == "CHOOSE", "TRIAL_CONSUMED", 3)
        for i in range(1, len(data["trials"]) + 1):
            row, _ = current(db, key, data, i)
            require(row["next"] in ("CHOOSE", "ANALYZE"), "RECONCILE_FIRST", 3)
        plan = study.create_plan(home, db, data, index)
        require(study.fingerprint(plan) == data["trials"][index - 1]["seal"], "STUDY_CHANGED", 3)
        stamp = records.save_plan(db, plan)
        ledger.audit(db, subject(key, index), START, stamp)
    approved(home, key, data, index, "launch", dict(plan=plan["id"], confirm=stamp))


def supervise(home: Path, key: str, data: Record, index: int) -> None:
    """Check at most once per invocation. Fetch only a sealed terminal response."""
    for step in ("CHECK", "FETCH"):
        with access.writer(home), records.transaction(home) as db:
            study.authorize(db, key, data)
            row, entry = current(db, key, data, index)
            if row["next"] != step:
                continue
            assert entry
            run = data["trials"][index - 1]["run"]
            args = dict(run=run)
            if step == "FETCH":
                available = {f["name"] for f in entry["status"]["files"] if not f["error"]}
                names = [
                    n
                    for n in FILES
                    if n in available and not entry["copies"].get(n, {}).get("verified")
                ]
                if not names:
                    break
                args["names"] = names
            ledger.audit(
                db, subject(key, index), WATCH if step == "CHECK" else FETCH, digest(entry)
            )
        approved(home, key, data, index, "status" if step == "CHECK" else "sync", args)
