"""Offline, reviewed replacement of an untransmitted queue placement."""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, digest, encode, require
from . import planner, queue, spec, store


def history(plan: Record, item: Record) -> Record:
    return dict(
        plan_id=plan["plan_id"],
        approval=item["approval"],
        check=item["check"],
        grants=item.get("grants", []),
        preview=item.get("preview"),
        attempts_used=len(item["attempts"]),
        spent=item.get("spent", 0),
    )


def proposed(
    db: sqlite3.Connection, home: Path, run: str, host: str, key: str, created: str
) -> Record:
    plan, item = store.load(db, run)
    job = plan["input"]["job"]
    require(host in job["hosts"], "HOST_NOT_DECLARED", 3)
    # A fenced submit, even a stopped upload, can have effects on the original host.
    require(
        item["phase"] == "QUEUED"
        and not item.get("spent")
        and all(a["state"] == "RELEASED" and "intent" not in a for a in item["attempts"]),
        "PLACEMENT_LOCKED",
        3,
    )
    require(len(item["attempts"]) < job["max_attempts"], "ATTEMPT_LIMIT", 3)
    queue.snapshot(home, plan)
    nodes = spec.observations(
        home, job["hosts"], queue.fixture_of(plan), gpu=bool(job["gpu_count"])
    )
    held = store.reservations(db, plan["observation_source"], run)
    now = codec.now()
    rows = planner.evaluate(job, nodes, now, held)["candidates"]
    chosen = next(r for r in rows if r["host"] == host)
    for row in rows:
        previous = item["check"] if row["target"] == plan["selected"] else None
        queue.ordered(db, plan, row, now, row["target"], previous)
    # Return instead of rolling back observation ordering on an ineligible preview.
    if chosen["status"] != "ELIGIBLE":
        reason = (chosen["blocked"] or chosen["waiting"])[0]
        return dict(refusal=reason.split("/")[0])
    if chosen["target"] == plan["selected"]:
        return dict(refusal="NO_ELIGIBLE_CHANGE")
    until = datetime.fromisoformat(created) + timedelta(seconds=300)
    return dict(
        plan,
        action="revise-placement",
        plan_id=key,
        created_at=created,
        expires_at=min(until.isoformat(), chosen["fresh_until"]),
        candidates=rows,
        selected=chosen["target"],
        selection_reason="EXPLICIT_PLACEMENT",
        revision=1 + len(item.get("placement_history", [])),
        previous=digest(history(plan, item)),
        prior_target=plan["selected"],
        prior_plan=store.plan_hash(plan),
        queue_state=digest(item),
        attempts_used=len(item["attempts"]),
        connections_charged=item.get("spent", 0),
        dispatch_eligible=False,
    )


def preview(home: Path, run: str, host: str) -> Record:
    with store.transaction(home) as db:
        plan = proposed(db, home, run, host, codec.identifier(), codec.now())
        if "refusal" not in plan:
            key = store.plan_hash(plan)
            db.execute(
                "INSERT INTO queue_plans VALUES(?,?,?)", (plan["plan_id"], key, encode(plan))
            )
            ledger.audit(db, run, "queue/replan", key)
            return dict(plan=plan, plan_digest=key)
    raise Problem(plan["refusal"], 3)


def review(db: sqlite3.Connection, home: Path, run: str, expected: str) -> Record:
    row = db.execute("SELECT id FROM queue_plans WHERE digest=?", (expected,)).fetchone()
    require(row, "APPROVAL_MISMATCH", 3)
    plan = store.load_plan(db, row[0])
    require(plan["run_id"] == run and plan["action"] == "revise-placement", "APPROVAL_MISMATCH", 3)
    queue.unexpired(plan, codec.now())
    actual = proposed(db, home, run, plan["selected"]["host"], plan["plan_id"], plan["created_at"])
    if "refusal" in actual or store.plan_hash(actual) != expected:
        return {}
    return actual


def approve(home: Path, run: str, expected: str) -> Record:
    with store.transaction(home) as db:
        plan = review(db, home, run, expected)
    require(plan, "PREVIEW_CHANGED", 3)
    queue.confirm(dict(plan=plan, plan_digest=expected), "REVISE " + run)
    with store.transaction(home) as db:
        if review(db, home, run, expected):
            old, item = store.load(db, run)
            item.setdefault("placement_history", []).append(history(old, item))
            if "contract" in item:
                item["connection_limit"] = item.pop("contract")["connections"]
            item.pop("grants", None)
            item.pop("preview", None)
            at = codec.now()
            queue.unexpired(plan, at)
            item.update(
                placement_id=plan["plan_id"],
                approval=dict(
                    approval_id=codec.identifier(),
                    plan_digest=expected,
                    operator=ledger.actor(),
                    generation=1,
                    action=plan["action"],
                    consumed_at=at,
                    expires_at=plan["expires_at"],
                    target=plan["selected"],
                ),
            )
            chosen = next(r for r in plan["candidates"] if r["host"] == plan["selected"]["host"])
            item["check"] = dict(
                chosen,
                checked_at=at,
                latest_observation=chosen["observed_at"],
                latest_digest=digest(chosen["observed"]),
            )
            store.save(db, plan, item, "revise")
            return queue.view(*store.load(db, run))
    raise Problem("PREVIEW_CHANGED", 3)
