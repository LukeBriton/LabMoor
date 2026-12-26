"""Replay plan decisions without changing original draft bytes or deriving new authority."""

from __future__ import annotations

import sqlite3

from ..execution import codec
from ..private import Problem, Record, digest, require
from . import permits
from .identity import OPERATOR
from .store import DB

FORMAT = "plan-review-1"
DAMAGED = "REVIEW_DAMAGED"
INTENTS = ("BASELINE", "REPLICATION", "SWEEP", "FOLLOW_UP")
REASONS = ("PARAMETERS", "CAPACITY", "DUPLICATE", "SCOPE", "OTHER")
TERMINAL = ("DECLINED", "WITHDRAWN")
STATES = ("DRAFT", "REQUESTED", "APPROVED", "EXPIRED", "CONSUMED", *TERMINAL)
SPECIAL = {
    "REVIEW_REQUESTED": "REQUESTED",
    "REVIEW_DECLINED": "DECLINED",
    "APPROVAL_WITHDRAWN": "WITHDRAWN",
}
KINDS = ("DRAFT", "APPROVED", "CONSUMED", "APPROVAL_RESET", *SPECIAL)
MAX_REVISION = 2**53 - 1
_SELECTION = ",".join("?" * len(KINDS))


LATEST = (
    f"(SELECT kind FROM events WHERE subject=p.id AND kind IN ({_SELECTION}) "
    "ORDER BY seq DESC LIMIT 1)"
)


def seal(plan: Record, actor: str, kind: str, prior: int, choice: str) -> str:
    return digest([FORMAT, plan["id"], plan["project"], plan["digest"], actor, kind, prior, choice])


def _author(db: DB, plan: Record, entry: sqlite3.Row) -> None:
    actor = entry["actor"]
    if actor == OPERATOR:
        return
    row = db.execute("SELECT * FROM grants WHERE id=?", (actor,)).fetchone()
    require(row and actor == plan["actor"], DAMAGED, 5)
    grant = permits.issued(db, dict(row))
    issued = db.execute(
        "SELECT seq FROM events WHERE kind='GRANT' AND subject=?", (actor,)
    ).fetchone()
    revoked = db.execute(
        "SELECT seq FROM events WHERE kind='REVOKED' AND subject=?", (actor,)
    ).fetchone()
    require(
        grant["project"] == plan["project"]
        and grant["role"] in ("prepare", "execute")
        and issued
        and issued[0] < entry["seq"]
        and (not revoked or entry["seq"] < revoked[0])
        and entry["at"] < grant["expires"],
        DAMAGED,
        5,
    )


def _choice(
    db: DB, plan: Record, event: sqlite3.Row, state: str, prior: int, action: sqlite3.Row | None
) -> str:
    kind = event["kind"]
    if action is None:
        raise Problem(DAMAGED, 5)
    require(
        action["prior"] == prior
        and event["state"] == SPECIAL[kind]
        and event["evidence"] == seal(plan, event["actor"], kind, prior, action["selection"]),
        DAMAGED,
        5,
    )
    value = str(action["selection"])
    if kind == "REVIEW_REQUESTED":
        require(state == "DRAFT" and value in INTENTS, DAMAGED, 5)
        _author(db, plan, event)
    else:
        allowed = ("APPROVED",) if kind == "APPROVAL_WITHDRAWN" else ("DRAFT", "REQUESTED")
        require(event["actor"] == OPERATOR and value in REASONS and state in allowed, DAMAGED, 5)
    return value


def _history(db: DB, plan: Record, now: str) -> Record:
    key = plan["id"]
    actions = {
        row["seq"]: row for row in db.execute("SELECT * FROM review_actions WHERE plan=?", (key,))
    }
    proof = db.execute(
        f"SELECT * FROM events WHERE subject=? AND kind IN ({_SELECTION}) ORDER BY seq",
        (key, *KINDS),
    )
    status = ""
    approval = intent = requested = reason = None
    revision = 0
    at = ""
    for row in proof:
        seq, at, kind = row["seq"], row["at"], row["kind"]
        previous = db.execute("SELECT stamp FROM events WHERE seq=?", (seq - 1,)).fetchone()
        require(
            0 < seq <= MAX_REVISION
            and previous
            and row["stamp"] == digest([previous[0], *row[:-1]])
            and row["project"] == plan["project"]
            and row["task"] is None
            and status not in (*TERMINAL, "CONSUMED"),
            DAMAGED,
            5,
        )
        codec.timestamp(at)
        if revision == 0:
            require(
                kind == "DRAFT"
                and row["actor"] == plan["actor"]
                and row["evidence"] == plan["digest"],
                DAMAGED,
                5,
            )
            status = "DRAFT"
        elif kind in SPECIAL:
            value = _choice(db, plan, row, status, revision, actions.pop(seq, None))
            status = SPECIAL[kind]
            if status == "REQUESTED":
                requested, intent = at, value
            else:
                reason = value
        elif kind == "APPROVED":
            require(row["actor"] == OPERATOR, DAMAGED, 5)
            status, approval = kind, row["evidence"]
        else:
            require(
                status == "APPROVED"
                and row["evidence"] == plan["digest"]
                and kind in ("APPROVAL_RESET", "CONSUMED"),
                DAMAGED,
                5,
            )
            if kind == "APPROVAL_RESET":
                require(row["actor"] == OPERATOR, DAMAGED, 5)
                status, approval = "DRAFT", None
            else:
                status = "CONSUMED"
        require(row["state"] == status, DAMAGED, 5)
        revision = seq
    stored = status if status in ("APPROVED", "CONSUMED") else "DRAFT"
    require(revision and not actions and plan["state"] == stored, DAMAGED, 5)
    expires = plan["expires"]
    if stored == "DRAFT":
        require(expires is None, DAMAGED, 5)
    else:
        codec.timestamp(expires)
        require(approval == digest([plan["digest"], expires]), DAMAGED, 5)
        if status == "APPROVED" and expires <= now:
            status = "EXPIRED"
    return dict(
        plan=key,
        project=plan["project"],
        digest=plan["digest"],
        revision=revision,
        status=status,
        at=at,
        expires=expires,
        requested_at=requested,
        intent=intent,
        reason=reason,
    )


def current(db: DB, plan: Record, now: str | None = None) -> Record:
    try:
        return _history(db, plan, now or codec.now())
    except (Problem, ValueError, IndexError, TypeError, OverflowError, KeyError) as exc:
        raise Problem(DAMAGED, 5) from exc


def check_index(db: DB) -> None:
    count = db.execute("SELECT count(*) FROM review_actions").fetchone()[0]
    events = db.execute(
        "SELECT count(*) FROM events WHERE kind IN (?,?,?)", tuple(SPECIAL)
    ).fetchone()[0]
    require(count == events, DAMAGED, 5)
