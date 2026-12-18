"""Verified chunks and cursors share one SQLite transaction with the receipt replay."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Record, require
from ..snapshot import policy
from . import protocol as wire
from . import records, workspace

SERIES = frozenset({"follow", "collect"})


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


def window(mode: str, entry: Record, reads: list[Record]) -> Record:
    """The server, never a client timer, limits each approved read sequence."""
    require(mode in SERIES, "INVALID_READ", 3)
    status = entry["status"]
    names = [r["name"] for r in reads]
    if mode == "follow":
        require(names == list(wire.LOGS), "INVALID_READ", 3)
        require(followable(entry), "FOLLOW_UNAVAILABLE", 3)
    else:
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
        rounds=12 if mode == "follow" else 16,
        interval=10 if mode == "follow" else 0,
        seconds=180,
        chunk=wire.CHUNK,
    )


def content(db: sqlite3.Connection, entry: Record, name: str) -> bytes:
    run = entry["submission"]["run"]
    cursor = entry["copies"].get(name)
    raw = bytearray()
    for start, identity, checksum, blob in db.execute(
        "SELECT start,identity,digest,body FROM research_segments WHERE run=? AND name=? "
        "ORDER BY start",
        (run, name),
    ):
        require(
            cursor
            and start == len(raw)
            and 0 < len(blob) <= wire.CHUNK
            and policy.hash_bytes(blob) == checksum
            and cursor["identity"] == identity
            and len(raw) + len(blob) <= wire.STREAM,
            "CURSOR_CORRUPT",
            5,
        )
        raw.extend(blob)
    if cursor:
        require(
            cursor["offset"] == len(raw) and cursor["sha256"] == policy.hash_bytes(raw),
            "CURSOR_CORRUPT",
            5,
        )
    return bytes(raw)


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
        raw = content(db, entry, name)
        identity = entry["copies"].get(name, {}).get("identity")
        items.append(
            dict(name=name, offset=len(raw), prior=policy.hash_bytes(raw), identity=identity)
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
        prior = content(db, entry, name)
        require(
            chunk["name"] == name
            and chunk["prior"] == request["prior"] == policy.hash_bytes(prior)
            and chunk["offset"] == request["offset"] == len(prior)
            and (request["identity"] is None or chunk["identity"] == request["identity"])
            and len(raw) == chunk["length"] == min(wire.CHUNK, chunk["available"] - len(prior))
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
        total = len(prior) + len(raw)
        sha = policy.hash_bytes(prior + raw)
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
                    len(prior),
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
        raw = content(db, entry, name)
        require(
            policy.hash_bytes(raw) == sealed["sha256"] and len(raw) == sealed["bytes"],
            "OUTPUT_CHANGED",
            5,
        )
    folder = policy.folder(
        workspace.directory(home, "results"), run, entry["submission"]["attempt"]
    )
    dest = folder / name
    policy.publish(dest, raw)
    require(policy.stable(dest, len(raw)) == raw, "OUTPUT_CHANGED", 5)
    return dest
