"""Cross-check v3 decisions against the local audit. No repair, transfer or new authority."""

from __future__ import annotations

import sqlite3

from ..execution import ledger
from ..private import Record, decode, digest, require


def index(db: sqlite3.Connection) -> None:
    """Only v3 writers create this optional lookup index."""
    db.execute("CREATE INDEX IF NOT EXISTS research_audit_subject ON audit(subject,operation)")


def missing(db: sqlite3.Connection, run: str) -> None:
    require(
        not db.execute(
            "SELECT 1 FROM audit WHERE subject=? AND operation IN "
            "('research-reserve','research-send-fence','research-state')",
            (run,),
        ).fetchone(),
        "RESERVATION_HISTORY",
        5,
    )


def reservations(db: sqlite3.Connection) -> list[str]:
    keys = [r[0] for r in db.execute("SELECT id FROM research_runs ORDER BY rowid DESC")]
    seen: set[str] = set()
    actor = ledger.actor()
    for subject, owner, action, phase in db.execute(
        "SELECT subject,actor,operation,outcome FROM audit WHERE operation IN "
        "('research-reserve','research-send-fence','research-cancel-intent','research-state') "
        "ORDER BY rowid"
    ):
        if action == "research-reserve":
            require(subject not in seen and phase == "PREPARING", "RESERVATION_HISTORY", 5)
            seen.add(subject)
        require(subject in seen and owner == actor, "RESERVATION_HISTORY", 5)
    require(set(keys) == seen, "RESERVATION_HISTORY", 5)
    return keys


def state(db: sqlite3.Connection, run: str, entry: Record) -> None:
    actor = ledger.actor()
    phase = None
    counts = {"research-reserve": 0, "research-send-fence": 0, "research-cancel-intent": 0}
    latest = None
    resolved = 0
    for owner, action, outcome in db.execute(
        "SELECT actor,operation,outcome FROM audit WHERE subject=? AND operation IN ("
        "'research-reserve','research-send-fence','research-cancel-intent','research-state',"
        "'research-submit','research-submit-uncertain','research-status','research-status-uncertain',"
        "'research-read','research-read-uncertain','research-cancel','research-cancel-uncertain',"
        "'research-abandon-preparation','research-reconcile-refusal') "
        "ORDER BY rowid",
        (run,),
    ):
        require(owner == actor, "STATE_HISTORY", 5)
        if action == "research-state":
            latest = outcome
            continue
        phase = outcome
        if action == "research-reconcile-refusal":
            resolved += 1
        if action in counts:
            counts[action] += 1
        if action == "research-reserve":
            require(phase == "PREPARING", "STATE_HISTORY", 5)
        elif action == "research-send-fence":
            require(phase == "IN_FLIGHT" and counts["research-reserve"], "STATE_HISTORY", 5)
    sent = entry["phase"] not in ("NOT_SENT", "PREPARING")
    require(
        phase == entry["phase"]
        and resolved == int("refusal" in entry)
        and counts["research-reserve"] == 1
        and counts["research-send-fence"] == int(sent)
        and counts["research-cancel-intent"] == int(entry["cancel"] is not None)
        and sent == ("release_at" in entry)
        and sent == (entry["preflight"] is not None)
        and (latest is None or latest == digest(entry)),
        "STATE_HISTORY",
        5,
    )


def planned(db: sqlite3.Connection, key: str, checksum: str, actor: str) -> None:
    require(
        db.execute(
            "SELECT actor,outcome FROM audit WHERE subject=? AND operation='research-plan'", (key,)
        ).fetchall()
        == [(actor, checksum)],
        "PLAN_HISTORY",
        5,
    )


def closures(db: sqlite3.Connection) -> dict[str, str | None]:
    """A lost withdrawal must not make a previously closed plan eligible again."""
    actor = ledger.actor()
    evidence: dict[str, tuple[str, str]] = {}
    for key, owner, operation, checksum in db.execute(
        "SELECT subject,actor,operation,outcome FROM audit "
        "WHERE operation IN ('research-replan','research-withdraw')"
    ):
        require(owner == actor and key not in evidence, "CLOSURE_HISTORY", 5)
        evidence[key] = (operation, checksum)
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_plan_closures'"
    ).fetchone():
        # Early v3 ledgers have no concept of draft withdrawal.
        require(not evidence, "CLOSURE_HISTORY", 5)
        return {}
    result: dict[str, str | None] = {}
    for key, nxt, checksum, body, source, successor, reserved in db.execute(
        "SELECT c.plan,c.successor,c.digest,c.body,p.digest,n.digest,r.id "
        "FROM research_plan_closures c "
        "LEFT JOIN research_plans p ON p.id=c.plan "
        "LEFT JOIN research_plans n ON n.id=c.successor "
        "LEFT JOIN research_runs r ON r.plan=c.plan"
    ):
        record = decode(body, "CLOSURE_HISTORY")
        action = "withdraw" if nxt is None else "replan"
        require(
            source
            and reserved is None
            and (nxt is None or (successor and key != nxt))
            and evidence.get(key) == ("research-" + action, checksum)
            and checksum == digest(record)
            and record.get("plan") == key
            and record.get("confirm") == source
            and record.get("successor") == nxt
            and record.get("successor_digest") == successor
            and record.get("operator") == actor
            and record.get("action") == action,
            "CLOSURE_HISTORY",
            5,
        )
        result[key] = nxt
    require(len(result) == len(evidence), "CLOSURE_HISTORY", 5)
    return result


def open_plan(db: sqlite3.Connection, key: str) -> None:
    require(key not in closures(db), "PLAN_CLOSED", 3)
    reservations(db)
