"""Audited queue controls. Never rewrite the reviewed plan or the original claim identity."""

from __future__ import annotations

from ..execution import codec
from ..private import Record, digest, require
from . import records, store
from .identity import OPERATOR, fields, identifier, number
from .store import DB, event

MAX_CHANGES = 128
FAIR_INTERVAL = 8
ACTIVE = ("RUNNING", "CANCEL_REQUESTED")
HELD_QUERY = (
    "state='QUEUED' AND (SELECT held FROM schedules WHERE task=tasks.id "
    "ORDER BY revision DESC LIMIT 1)=1"
)


def _value(key: str, revision: int, priority: int, held: bool, changed: str) -> str:
    return digest(["local-schedule-1", key, revision, priority, held, changed])


def current(db: DB, task: Record) -> Record:
    """Reconcile the small per-task history with independent decisions before using it."""
    key = task["id"]
    priority = task["priority"]
    held = False
    changed = None
    revision = 0
    entries = db.execute(
        "SELECT * FROM schedules WHERE task=? ORDER BY revision",
        (key,),
    ).fetchall()
    proofs = db.execute(
        "SELECT e.*,p.stamp AS previous FROM events e LEFT JOIN events p ON p.seq=e.seq-1 "
        "WHERE e.task=? AND e.kind='SCHEDULE' ORDER BY e.seq LIMIT ?",
        (key, MAX_CHANGES + 1),
    ).fetchall()
    require(len(proofs) == len(entries) <= MAX_CHANGES, "SCHEDULE_CHANGED", 5)
    if proofs:
        first, closed = db.execute(
            "SELECT min(seq),min(CASE WHEN state!='QUEUED' THEN seq END) "
            "FROM events WHERE task=? AND kind='TASK'",
            (key,),
        ).fetchone()
        require(
            first is not None
            and first < proofs[0]["seq"]
            and (closed is None or proofs[-1]["seq"] < closed),
            "SCHEDULE_CHANGED",
            5,
        )
    for revision, (entry, proof) in enumerate(zip(entries, proofs, strict=True), 1):
        changed = entry["changed"]
        codec.timestamp(changed)
        following = number(entry["priority"], 0, 9)
        flag = bool(number(entry["held"], 0, 1))
        seal = _value(key, revision, following, flag, changed)
        require(
            entry["revision"] == revision
            and (revision < MAX_CHANGES or not flag)
            and entry["stamp"] == seal
            and proof["previous"] is not None
            and proof["stamp"] == digest([proof["previous"], *proof[:-2]])
            and (following != priority or flag != held)
            and proof["actor"] == OPERATOR
            and proof["project"] == task["project"]
            and proof["subject"] == str(revision)
            and proof["evidence"] == seal
            and proof["state"] == ("HELD" if flag else "RELEASED"),
            "SCHEDULE_CHANGED",
            5,
        )
        priority, held = following, flag
    return dict(priority=priority, held=held, revision=revision, changed=changed)


def verify(db: DB) -> None:
    changed = db.execute(
        "SELECT id,project,priority FROM tasks WHERE id IN "
        "(SELECT task FROM schedules UNION SELECT task FROM events WHERE kind='SCHEDULE')"
    )
    for task in changed:
        current(db, dict(task))
    require(
        db.execute("SELECT count(*) FROM schedules").fetchone()[0]
        == db.execute("SELECT count(*) FROM events WHERE kind='SCHEDULE'").fetchone()[0],
        "SCHEDULE_CHANGED",
        5,
    )


def project(db: DB, task: Record) -> Record:
    """Overlay operator controls after checking the original immutable task."""
    choice = current(db, task)
    if task["state"] != "QUEUED":
        choice["held"] = False
        status = "ACTIVE" if task["state"] in ACTIVE else "TERMINAL"
    elif choice["held"]:
        status = "HELD"
    elif (
        task["after"]
        and db.execute(
            "SELECT state FROM tasks WHERE id=?",
            (task["after"],),
        ).fetchone()[0]
        != "SUCCEEDED"
    ):
        status = "DEPENDENCY"
    else:
        status = "PAUSED" if store.mode(db) == "PAUSED" else "READY"
    return dict(task, dispatch=dict(choice, status=status))


def counts(db: DB, states: Record, limit: int) -> Record:
    pending = sum(states[state] for state in records.PENDING)
    running = sum(states[state] for state in ACTIVE)
    rows = db.execute(
        "SELECT (SELECT held FROM schedules WHERE task=t.id ORDER BY revision DESC LIMIT 1),"
        "p.state FROM tasks t LEFT JOIN tasks p ON t.dependency=p.id WHERE t.state='QUEUED'"
    )
    held = waiting = 0
    for paused, dependency in rows:
        if paused:
            held += 1
        elif dependency not in (None, "SUCCEEDED"):
            waiting += 1
    return dict(
        pending=pending,
        running=running,
        held=held,
        waiting=waiting,
        limit=limit,
        ready=pending - running - held - waiting,
    )


def change(db: DB, scope: records.Scope, args: Record) -> Record:
    require(scope == records.Scope(), "PERMISSION_DENIED", 3)
    fields(args, "task revision priority held")
    key = identifier(args["task"])
    priority = number(args["priority"], 0, 9)
    revision = number(args["revision"], 0, MAX_CHANGES)
    held = args["held"]
    require(type(held) is bool, "INVALID_REQUEST")
    task = records.task_info(db, scope, key)
    records.check_transitions(db, task)
    prior = current(db, task)
    require(task["state"] == "QUEUED" and prior["revision"] == revision, "SCHEDULE_CONFLICT", 3)
    require(prior["held"] != held or prior["priority"] != priority, "SCHEDULE_UNCHANGED", 3)
    # Reserve the last decision for a runnable result, so a held job always has a way out.
    require(revision < MAX_CHANGES - int(held), "SCHEDULE_LIMIT", 3)
    revision += 1
    changed = codec.now()
    stamp = _value(key, revision, priority, held, changed)
    db.execute(
        "INSERT INTO schedules VALUES(?,?,?,?,?,?)",
        (key, revision, priority, int(held), changed, stamp),
    )
    event(
        db,
        OPERATOR,
        "SCHEDULE",
        project=task["project"],
        task=key,
        state="HELD" if held else "RELEASED",
        subject=str(revision),
        evidence=stamp,
    )
    return dict(task=project(db, task))


def order(db: DB, eligible: list[Record]) -> list[Record]:
    """Insertion order breaks ties and supplies one oldest-first turn every eight claims."""
    if len(eligible) < 2:
        return eligible
    claims = db.execute(
        "SELECT count(*) FROM events WHERE kind='TASK' AND state='RUNNING'"
    ).fetchone()[0]
    if (claims + 1) % FAIR_INTERVAL == 0:
        return eligible
    return sorted(eligible, key=lambda row: -row["priority"])
