"""Bounded operator consent for deterministic local CPU grids, one write transaction per round."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..execution import codec
from ..private import Problem, Record, digest, encode, require
from . import continuation, operations, race_history, race_rules, records, store
from .identity import OPERATOR, fields, identifier, new_id, number
from .records import Scope
from .store import DB, Store

READS = ("race-preview", "races", "race")
WRITES = ("race-start", "race-close")
MAX_ACTIVE = 4
_ACTIVE = " FROM races r WHERE NOT EXISTS (SELECT 1 FROM race_ends e WHERE e.race=r.id)"
_LAST = "SELECT seq,plan FROM race_rounds WHERE race=? ORDER BY stage DESC LIMIT 1"
_DAMAGED = "RACE_DAMAGED"


def _preview(db: DB, service: Store, args: Record) -> Record:
    fields(args, "project seeds rates epochs metric target")
    project = records.project_info(db, Scope(), args["project"])
    operations.check_source(db, project["source"])
    preview = race_rules.preview(
        args, controller=service.root.id, source=project["source"], runtime=continuation.runtime()
    )
    require(preview["max_trials"] <= service.limits["race_trials"], "SEARCH_TRIAL_LIMIT", 3)
    require(preview["max_work"] <= service.limits["race_work"], "SEARCH_WORK_LIMIT", 3)
    return preview


def _detail(db: DB, service: Store, key: str) -> Record:
    data = race_history.detail(db, identifier(key))
    if data["state"] == "ACTIVE":
        require(data["preview"]["controller"] == service.root.id, _DAMAGED, 5)
    return data


def read(db: DB, service: Store, action: str, args: Record) -> Record:
    if action == "race-preview":
        return dict(preview=_preview(db, service, args))
    if action == "race":
        fields(args, "race")
        return dict(race=_detail(db, service, args["race"]))
    require(action == "races", "UNSUPPORTED_OPERATION")
    fields(args, "project", "limit before")
    key = records.project_info(db, Scope(), args["project"])["id"]
    limit = number(args.get("limit", 10), 1, 25)
    before = number(args.get("before", 2**53 - 1), 1, 2**53 - 1)
    rows = db.execute(
        "SELECT id,seq FROM races WHERE project=? AND seq<? ORDER BY seq DESC LIMIT ?",
        (key, before, limit + 1),
    ).fetchall()
    items = [
        race_history.summary(db, row["id"], controller=service.root.id) for row in rows[:limit]
    ]
    return dict(items=items, next=rows[limit - 1]["seq"] if len(rows) > limit else None)


def _round(db: DB, key: str, preview: Record, expires: str, previous: Record | None = None) -> None:
    """Issue just the selected grid. Its approval is consumed before the lock is released."""
    spec = preview["input"]
    if previous is None:
        index, rates, prior = 1, spec["rates"], preview["digest"]
    else:
        decision = previous["decision"]
        require(decision["outcome"] == "PROMOTE", _DAMAGED, 5)
        index = previous["index"] + 1
        rates, prior = decision["selected"], digest(previous)
    stage = preview["stages"][index - 1]
    require(len(rates) * len(spec["seeds"]) == stage["trials"], _DAMAGED, 5)
    grid = dict(
        project=spec["project"],
        seeds=spec["seeds"],
        rates=rates,
        epochs=stage["epochs"],
        priority=preview["priority"],
    )
    plan = operations.draft(db, Scope(), grid)["plan"]
    require(
        plan["source"] == preview["source"] and plan["runtime"] == preview["runtime"],
        "INPUT_CHANGED",
        3,
    )
    reference = dict(plan=plan["id"], digest=plan["digest"])
    operations.approve(db, Scope(), reference)
    operations.enqueue(db, Scope(), reference)
    at = codec.now()
    require(plan["created"] <= at < expires, "RACE_EXPIRED", 3)
    seq = store.event(
        db,
        OPERATOR if index == 1 else "worker",
        "RACE_ROUND",
        project=spec["project"],
        subject=key,
        state="ACTIVE",
        evidence=digest([key, index, plan["id"], plan["digest"], prior]),
        at=at,
    )
    db.execute("INSERT INTO race_rounds VALUES(?,?,?,?,?)", (key, index, plan["id"], seq, prior))


def _end(
    db: DB, key: str, project: str, revision: int, reason: str, *, proof: str | None = None
) -> None:
    seq = store.event(
        db,
        OPERATOR if reason in ("CLOSED", "RETIRED") else "worker",
        "RACE_ENDED",
        project=project,
        subject=key,
        state=reason,
        evidence=digest([key, revision, reason, proof]),
    )
    db.execute("INSERT INTO race_ends VALUES(?,?,?)", (key, seq, reason))


def _start(db: DB, service: Store, args: Record) -> str:
    fields(args, "project seeds rates epochs metric target reviewed")
    preview = _preview(db, service, {k: v for k, v in args.items() if k != "reviewed"})
    require(args["reviewed"] == preview["digest"], "RACE_REVIEW_REQUIRED", 3)
    require(store.mode(db) != "DRAINING", "DRAINING", 3)
    require(
        db.execute("SELECT count(*)" + _ACTIVE).fetchone()[0] < service.limits["race_active"],
        "RACE_LIMIT",
        3,
    )
    key, project = new_id(), args["project"]
    now = codec.now()
    expires = (datetime.fromisoformat(now) + timedelta(seconds=preview["seconds"])).isoformat(
        timespec="seconds"
    )
    seq = store.event(
        db,
        OPERATOR,
        "RACE_STARTED",
        project=project,
        subject=key,
        state="ACTIVE",
        evidence=digest([key, preview, expires]),
        at=now,
    )
    db.execute("INSERT INTO races VALUES(?,?,?,?,?)", (key, project, seq, encode(preview), expires))
    _round(db, key, preview, expires)
    return key


def write(db: DB, service: Store, action: str, args: Record) -> Record:
    if action == "race-start":
        key = _start(db, service, args)
    else:
        require(action == "race-close", "UNSUPPORTED_OPERATION")
        fields(args, "race revision")
        key = identifier(args["race"])
        revision = number(args["revision"], 1, 2**53 - 1)
        prior = _detail(db, service, key)
        require(prior["state"] == "ACTIVE", "RACE_CLOSED", 3)
        require(prior["revision"] == revision, "RACE_REVIEW_REQUIRED", 3)
        _end(db, key, prior["project"], revision, "CLOSED")
    item = _detail(db, service, key)
    fields_out = "id project digest state revision plans expires"
    return dict(race={name: item[name] for name in fields_out.split()})


def retire(db: DB) -> None:
    """Only called on a verified staging copy before its RESTORED service event."""
    for row in db.execute("SELECT r.id,r.project" + _ACTIVE + " ORDER BY r.seq").fetchall():
        last = db.execute(_LAST, (row["id"],)).fetchone()
        require(last, _DAMAGED, 5)
        _end(db, row["id"], row["project"], last["seq"], "RETIRED")


def _promote(db: DB, data: Record, current: Record) -> None:
    # Never retain a draft or approval on queue pressure or a deadline crossing mid-round.
    db.execute("SAVEPOINT promotion")
    try:
        _round(db, data["id"], data["preview"], data["expires"], current)
    except Problem as exc:
        db.execute("ROLLBACK TO promotion")
        if exc.code == "QUEUE_FULL":
            return
        if exc.code not in ("RACE_EXPIRED", "INPUT_CHANGED", "RUNTIME_CHANGED"):
            raise
        reason = "EXPIRED" if exc.code == "RACE_EXPIRED" else "INPUT_CHANGED"
        _end(db, data["id"], data["project"], data["revision"], reason)
    finally:
        db.execute("RELEASE promotion")


def advance(db: DB, service: Store, mode: str) -> None:
    """Called by the existing worker under BEGIN IMMEDIATE before choosing its next task."""
    rows = db.execute("SELECT r.id,r.expires" + _ACTIVE + " ORDER BY r.seq").fetchall()
    require(len(rows) <= MAX_ACTIVE, _DAMAGED, 5)
    for key, expires in rows:
        if service.stopping.is_set():
            return
        latest = db.execute(_LAST, (key,)).fetchone()
        require(latest, _DAMAGED, 5)
        # The normal hot path checks only the current round. Never derive a new decision
        # from this hint. Replay the complete search immediately before any mutation.
        pending = db.execute(
            "SELECT 1 FROM tasks WHERE plan=? AND state IN (?,?,?) LIMIT 1",
            (latest["plan"], *records.PENDING),
        ).fetchone()
        if pending and codec.now() < expires:
            continue
        data = _detail(db, service, key)
        require(data["state"] == "ACTIVE" and data["revision"] == latest["seq"], _DAMAGED, 5)
        last = data["rounds"][-1]
        outcome = last["decision"]["outcome"]
        if last["finished"] == last["total"] and outcome in (
            "COMPLETE",
            "TARGET_MET",
            "INCOMPLETE",
            "TIED",
        ):
            _end(db, key, data["project"], latest["seq"], outcome, proof=digest(last))
        elif codec.now() >= data["expires"]:
            _end(db, key, data["project"], latest["seq"], "EXPIRED")
        elif outcome == "PROMOTE" and mode == "RUNNING":
            require(last["finished"] == last["total"], _DAMAGED, 5)
            _promote(db, data, last)


def next_expiry(service: Store) -> float | None:
    """One timed wake-up when the next search expires, no polling on idle controllers."""
    with service.transaction() as db:
        at = db.execute("SELECT min(r.expires)" + _ACTIVE).fetchone()[0]
    if at is None:
        return None
    return max(0.05, (datetime.fromisoformat(at) - datetime.now(UTC)).total_seconds())
