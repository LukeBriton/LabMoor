"""Reopen only a terminal file projection that the original audit can still prove."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from itertools import product
from typing import NamedTuple

from ..execution import codec
from ..private import Problem, Record, digest, require
from . import protocol as wire
from . import segments

UNAVAILABLE = "REPORT_HISTORY_UNAVAILABLE"
MAX_HISTORY = 4096
MAX_CHECKS = 2048
Prefixes = dict[str, list[Record | None]]


class Observation(NamedTuple):
    position: int
    at: str
    operation: str
    phase: str
    stamp: str
    received: str | None

    def times(self) -> tuple[str, ...]:
        # Receipt replay and audit can fall on opposite sides of a UTC second.
        if self.received is not None and self.received != self.at:
            return self.at, self.received
        return (self.at,)


def _observations(db: sqlite3.Connection, entry: Record) -> list[Observation]:
    """records.save appends the decision and its state digest in one transaction."""
    rows = db.execute(
        "SELECT a.rowid,a.at,a.operation,a.outcome,s.outcome,t.at FROM audit a "
        "LEFT JOIN audit s ON s.rowid=a.rowid+1 AND s.subject=a.subject "
        "AND s.actor=a.actor AND s.operation='research-state' "
        "LEFT JOIN audit t ON t.rowid=a.rowid-1 AND t.actor=a.actor "
        "AND t.operation='research-transport' AND t.outcome='TRANSPORT_OK' "
        "WHERE a.subject=? AND a.operation IN "
        "('research-read','research-status','research-submit','research-cancel') "
        "ORDER BY a.rowid LIMIT ?",
        (entry["submission"]["run"], MAX_HISTORY + 1),
    )
    result = [Observation(*row) for row in rows]
    require(0 < len(result) <= MAX_HISTORY, UNAVAILABLE, 3)
    for row in result:
        require(row.stamp is not None, UNAVAILABLE, 3)
        for at in row.times():
            codec.timestamp(at)
        codec.sha(row.stamp)
    return result


def _prefix(db: sqlite3.Connection, entry: Record, sealed: Record, size: int) -> Record:
    """Hash a surviving prefix without loading a potentially large log into memory."""
    offset = last = 0
    hasher = hashlib.sha256()

    def consume(blob: bytes) -> None:
        nonlocal offset, last
        if offset < size:
            last = len(blob)
            offset += last
            hasher.update(blob)

    if size:
        segments.inspect(db, entry, sealed["name"], stop=0, consume=consume, check_prefix=True)
    require(offset == size, UNAVAILABLE, 3)
    # A short live read exhausted the stream at that instant. Terminal transfers
    # see the sealed size. The audit below must corroborate the complete cursor.
    available = size if last < wire.CHUNK else sealed["bytes"]
    return dict(
        offset=size,
        available=available,
        identity=sealed["identity"],
        sha256=hasher.hexdigest(),
        verified=False,
    )


def _project(
    db: sqlite3.Connection, entry: Record, previous: list[Record], current: list[Record]
) -> tuple[Record, Prefixes]:
    require(type(previous) is list and len(previous) == len(current), "REPORT_CHANGED", 3)
    copies = entry["copies"].copy()
    partial: Prefixes = {}
    for old, now, sealed in zip(previous, current, entry["status"]["files"], strict=True):
        offset, verified = old["local_bytes"], old["verified"]
        require(
            type(offset) is int
            and 0 <= offset <= now["local_bytes"]
            and type(verified) is bool
            and old == dict(now, local_bytes=offset, verified=verified),
            "REPORT_CHANGED",
            3,
        )
        if old == now:
            continue
        name = sealed["name"]
        cursor = copies.pop(name, None)
        require(
            not verified
            and cursor
            and not sealed["error"]
            and sealed["kind"] in ("artifact", "log")
            and sealed["identity"] == cursor["identity"]
            and cursor["offset"] <= sealed["bytes"],
            UNAVAILABLE,
            3,
        )
        if offset or sealed["kind"] == "log":
            # Before sealing, a log may have been observed empty, or may have ended
            # exactly on a full chunk. The old JSON only stores offset and verified.
            prefix = _prefix(db, entry, sealed, offset)
            partial[name] = [prefix] if offset else [None, prefix]
            if sealed["kind"] == "log" and prefix["available"] != offset:
                partial[name].append(dict(prefix, available=offset))
    return dict(entry, copies=copies, error=None), partial


def _candidates(rows: list[Observation], entry: Record, partial: Prefixes) -> Iterator[Record]:
    row = rows[-1]
    # Rereading at EOF can change synced_at without changing the report's file row.
    fixed = entry["copies"].copy()
    choices = partial.copy()
    for name, cursor in entry["copies"].items():
        if cursor["synced_at"] > row.at:
            choices[name] = [fixed.pop(name)]
    times = tuple(
        dict.fromkeys(
            at for r in reversed(rows) if r.operation == "research-read" for at in r.times()
        )
    )
    for option in product(*choices.values()):
        present = [(k, v) for k, v in zip(choices, option, strict=True) if v is not None]
        for instants in product(times, repeat=len(present)):
            copies = fixed.copy()
            for (name, cursor), at in zip(present, instants, strict=True):
                copies[name] = dict(cursor, synced_at=at)
            for observed in row.times():
                yield dict(entry, status=dict(entry["status"], observed_at=observed), copies=copies)


def _start(rows: list[Observation], phase: str) -> int:
    """After the first terminal state, only successful reads can change report inputs."""
    terminal = [r for r in rows if r.phase == phase]
    require(terminal, UNAVAILABLE, 3)
    reads = [r.position for r in terminal if r.operation == "research-read"]
    return max(reads, default=terminal[0].position) + 1


def _window(
    observations: list[Observation], entry: Record, partial: Prefixes
) -> tuple[int, int, Record]:
    """Locate one proven state and the following read that could change its bytes."""
    following = 0
    checks = 0
    for i in range(len(observations) - 1, -1, -1):
        row = observations[i]
        if row.phase != entry["phase"]:
            continue
        if following:
            rows = observations[: i + 1]
            for prior in _candidates(rows, entry, partial):
                checks += 1
                require(checks <= MAX_CHECKS, UNAVAILABLE, 3)
                if digest(prior) == row.stamp:
                    return _start(rows, row.phase), following, prior
        if row.operation == "research-read":
            following = row.position
    raise Problem(UNAVAILABLE, 3)


def project(
    db: sqlite3.Connection,
    entries: list[Record],
    saved: list[Record],
    files: list[list[Record]],
) -> list[Record]:
    """All rows must be compatible with one cut in the ledger's append order."""
    previous = [item["files"] for item in saved]
    if previous == files:
        return entries
    lower, upper = 0, 2**63
    result = []
    for entry, old, now in zip(entries, previous, files, strict=True):
        observations = _observations(db, entry)
        if old == now:
            lower = max(lower, _start(observations, entry["phase"]))
            result.append(entry)
        else:
            prior, partial = _project(db, entry, old, now)
            start, end, matched = _window(observations, prior, partial)
            lower = max(lower, start)
            upper = min(upper, end)
            result.append(matched)
    require(lower < upper, UNAVAILABLE, 3)
    return result
