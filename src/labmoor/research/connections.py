"""Offline SSH timing evidence. A declared path and an old success do not prove reachability."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import ledger
from ..inventory import Host, inventory
from ..private import Problem, Record, decode, digest, require
from ..scheduling import spec
from . import access, offline

WINDOW = 64
FAILURES = frozenset({"SSH_TIMEOUT", "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"})


def point(db: sqlite3.Connection, name: str, row: tuple[object, ...]) -> tuple[str, str, str]:
    key, grant, content, outcome, end = row
    require(isinstance(content, bytes) and len(content) <= 8192, "INVALID_EVIDENCE")
    assert isinstance(content, bytes)
    intent = decode(content)
    op = intent["operation"]
    require(
        intent["id"] == key
        and intent["host"] == name
        and intent["grant"] == grant
        and op in access.OPERATIONS,
        "INVALID_EVIDENCE",
    )
    stamp = spec.timestamp(intent["at"])
    operator = ledger.actor()
    audit = db.execute(
        "SELECT at,actor,operation,outcome FROM audit WHERE subject=? "
        "AND operation IN (?,?) ORDER BY rowid LIMIT 3",
        (key, "research-" + op, "research-transport"),
    ).fetchall()
    entries = [r[1:] for r in audit]
    expected = [(operator, "research-" + op, digest(intent))]
    require(audit and stamp <= spec.timestamp(audit[0][0]), "INVALID_EVIDENCE")
    if outcome is None and end is None:
        require(entries == expected, "INVALID_EVIDENCE")
        return "INCOMPLETE", stamp.isoformat(), ""
    require(isinstance(outcome, str) and isinstance(end, str), "INVALID_EVIDENCE")
    assert isinstance(outcome, str) and isinstance(end, str)
    stop = spec.timestamp(end)
    expected.append((operator, "research-transport", outcome))
    require(
        entries == expected and spec.timestamp(audit[0][0]) <= stop <= spec.timestamp(audit[1][0]),
        "INVALID_EVIDENCE",
    )
    state = "FAILED" if outcome in FAILURES else "OK" if outcome == "TRANSPORT_OK" else "OTHER"
    return state, stamp.isoformat(), stop.isoformat()


def history(db: sqlite3.Connection, name: str) -> Record:
    """Bound the current failure streak by the preceding successful research transport."""
    blank: Record = dict(
        last_ok=None,
        first_requested=None,
        first_failed=None,
        last_failed=None,
        failures=0,
        limited=False,
    )
    rows = db.execute(
        "SELECT id,grant_id,CASE WHEN length(intent)<=8192 THEN intent END,outcome,finished "
        "FROM research_calls WHERE host=? ORDER BY rowid DESC LIMIT ?",
        (name, WINDOW + 1),
    ).fetchall()
    if not rows:
        return dict(blank, state="NO_HISTORY")
    result: Record = dict(blank, state="FAILED")
    newer = None
    try:
        for row in rows[:WINDOW]:
            state, start, end = point(db, name, row)
            if newer is not None and (not end or end > newer):
                return dict(blank, state="UNVERIFIABLE")
            if state == "OK":
                result["last_ok"] = end
                if not result["failures"]:
                    result["state"] = "OK"
                return result
            if state != "FAILED":
                return dict(blank, state=state)
            newer = start
            result["last_failed"] = result["last_failed"] or end
            result["first_requested"] = start
            result["first_failed"] = end
            result["failures"] += 1
    except (
        Problem,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        return dict(blank, state="UNVERIFIABLE")
    result["limited"] = len(rows) > WINDOW
    return result


def summary(db: sqlite3.Connection, hosts: list[Host]) -> Record:
    rows = [dict(number=i, mode=h.mode, **history(db, h.id)) for i, h in enumerate(hosts, 1)]
    external = sum(r["mode"] == "external-overlay" for r in rows)
    return dict(
        native=len(rows) - external,
        external=external,
        external_only=bool(rows) and external == len(rows),
        window=WINDOW,
        nodes=rows,
    )


def inspect(home: Path) -> Record:
    """No host profiles, credentials, transport captures, or active probes."""
    hosts = inventory(home)
    with offline.calls(home) as db:
        return summary(db, hosts)
