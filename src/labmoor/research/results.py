"""Verified chunks and cursors share one SQLite transaction with the receipt replay."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Record, require
from ..snapshot import policy
from . import exports, records, segments, workspace
from . import protocol as wire

SERIES = frozenset({"follow", "collect"})
COLLECT_ROUNDS = 16
# Minutes -> (round cap, minimum interval). The short option retains the original policy.
FOLLOW_WINDOWS = {3: (12, 10), 15: (45, 20), 60: (120, 30), 240: (480, 30)}
MAX_ROUNDS = max(limit for limit, _ in FOLLOW_WINDOWS.values())


def followable(entry: Record) -> bool:
    status = entry["status"]
    return bool(
        status
        and entry["phase"] == "OBSERVED"
        and status["execution"] == "RUNNING"
        and not entry["cancel"]
        and not entry["error"]
        and not status["pending"]
        and not status["reason"]
    )


def window(mode: str, entry: Record, reads: list[Record], *, minutes: int = 3) -> Record:
    """The server, never a client timer, limits each approved read sequence."""
    require(mode in SERIES, "INVALID_READ", 3)
    status = entry["status"]
    names = [r["name"] for r in reads]
    require(type(minutes) is int and minutes in FOLLOW_WINDOWS, "INVALID_WINDOW", 3)
    rounds, interval = FOLLOW_WINDOWS[minutes]
    if mode == "follow":
        require(names == list(wire.LOGS), "INVALID_READ", 3)
        require(followable(entry), "FOLLOW_UNAVAILABLE", 3)
    else:
        require(minutes == 3, "INVALID_WINDOW", 3)
        require(status and entry["phase"] in records.DONE, "NOT_TERMINAL", 3)
        sealed = {
            r["name"]
            for r in status["files"]
            if not r["error"] and r["kind"] in ("artifact", "log")
        }
        require(all(n in sealed for n in names), "ARTIFACT_UNAVAILABLE", 3)
        require(
            all(not entry["copies"].get(n, {}).get("verified") for n in names),
            "ALREADY_VERIFIED",
            3,
        )
    return dict(
        rounds=rounds if mode == "follow" else COLLECT_ROUNDS,
        interval=interval if mode == "follow" else 0,
        seconds=minutes * 60,
        chunk=wire.CHUNK,
    )


def content(db: sqlite3.Connection, entry: Record, name: str) -> bytes:
    return segments.inspect(db, entry, name).data


def requests(db: sqlite3.Connection, entry: Record, names: list[str]) -> list[Record]:
    require(
        type(names) is list and 1 <= len(names) <= 3 and len(set(names)) == len(names),
        "INVALID_READ",
        3,
    )
    inputs = entry["submission"]["contract"]["inputs"]
    items = []
    for name in names:
        require(name in wire.LOGS or name in inputs["outputs"], "NOT_ALLOWED", 3)
        if name not in wire.LOGS:
            status = entry["status"]
            require(
                status
                and any(
                    record["name"] == name
                    and record["kind"] == "artifact"
                    and record["error"] is None
                    for record in status["files"]
                ),
                "ARTIFACT_UNAVAILABLE",
                3,
            )
        verified = segments.inspect(db, entry, name, stop=0, check_prefix=True)
        identity = entry["copies"].get(name, {}).get("identity")
        items.append(
            dict(name=name, offset=verified.size, prior=verified.digest, identity=identity)
        )
    return items


def accept(
    db: sqlite3.Connection, entry: Record, reads: list[Record], chunks: list[Record]
) -> None:
    require(type(chunks) is list and len(chunks) == len(reads), "INVALID_CHUNK", 5)
    status = entry["status"]
    inputs = entry["submission"]["contract"]["inputs"]
    for request, chunk in zip(reads, chunks, strict=True):
        codec.fields(chunk, "name identity offset prior length sha256 data available")
        name = request["name"]
        limit = inputs["log_bytes"] if name in wire.LOGS else inputs["artifact_bytes"]
        codec.sha(chunk["identity"])
        codec.integer(chunk["length"], 0, wire.CHUNK)
        codec.integer(chunk["offset"], 0, limit)
        codec.integer(chunk["available"], chunk["offset"], limit)
        raw = wire.unb64(chunk["data"], wire.CHUNK)
        prior = segments.inspect(db, entry, name, stop=0, append=raw, check_prefix=True)
        require(
            chunk["name"] == name
            and chunk["prior"] == request["prior"] == prior.digest
            and chunk["offset"] == request["offset"] == prior.size
            and (request["identity"] is None or chunk["identity"] == request["identity"])
            and len(raw) == chunk["length"] == min(wire.CHUNK, chunk["available"] - prior.size)
            and policy.hash_bytes(raw) == chunk["sha256"],
            "INVALID_CHUNK",
            5,
        )
        old = entry["copies"].get(name)
        require(
            not old
            or (old["identity"] == chunk["identity"] and old["available"] <= chunk["available"]),
            "GENERATION_CHANGED",
            5,
        )
        total = prior.size + len(raw)
        sha = prior.extended
        sealed = next((row for row in status["files"] if row["name"] == name), None)
        complete = False
        if sealed is not None:
            require(
                not sealed["error"]
                and sealed["identity"] == chunk["identity"]
                and sealed["bytes"] == chunk["available"],
                "OUTPUT_CHANGED",
                5,
            )
            if total == sealed["bytes"]:
                require(sha == sealed["sha256"], "OUTPUT_CHANGED", 5)
                complete = True
        if raw:
            db.execute(
                "INSERT INTO research_segments VALUES(?,?,?,?,?,?)",
                (
                    entry["submission"]["run"],
                    name,
                    prior.size,
                    chunk["identity"],
                    chunk["sha256"],
                    raw,
                ),
            )
        entry["copies"][name] = dict(
            offset=total,
            available=chunk["available"],
            sha256=sha,
            identity=chunk["identity"],
            verified=complete,
            synced_at=codec.now(),
        )


def export(home: Path, run: str, name: str) -> Path:
    """Only a fully verified file, in the controller-owned hierarchy, never a remote checkpoint."""
    with records.transaction(home) as db:
        _, entry = records.load(db, run)
        require(entry["status"] is not None, "NOT_TERMINAL", 3)
        sealed = next((r for r in entry["status"]["files"] if r["name"] == name), None)
        require(
            sealed
            and not sealed["error"]
            and sealed["kind"] in ("log", "artifact")
            and entry["copies"].get(name, {}).get("verified"),
            "NOT_VERIFIED",
            3,
        )
        assert sealed is not None
        checked = segments.inspect(db, entry, name, stop=0)
        require(
            checked.digest == sealed["sha256"] and checked.size == sealed["bytes"],
            "OUTPUT_CHANGED",
            5,
        )
        folder = policy.folder(
            workspace.directory(home, "results"), run, entry["submission"]["attempt"]
        )
        dest = folder / name
        protected = workspace.protected_files(home)
        require(dest not in protected, "PROTECTED_FILE", 3)
        if os.path.lexists(dest):
            workspace.source_stat(dest, protected)
        exports.publish(db, entry, name, dest, checked.size)
        return dest
