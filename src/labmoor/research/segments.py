"""Recheck the complete local byte chain while retaining only the requested window."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from ..private import Record, require
from ..snapshot import policy
from . import protocol as wire


@dataclass(frozen=True)
class Scan:
    data: bytes
    size: int
    digest: str
    extended: str


def inspect(
    db: sqlite3.Connection,
    entry: Record,
    name: str,
    *,
    start: int = 0,
    stop: int | None = None,
    append: bytes = b"",
    consume: Callable[[bytes], None] | None = None,
) -> Scan:
    """A zero-length window still verifies every segment, offset, identity and prefix."""
    submission = entry["submission"]
    inputs = submission["contract"]["inputs"]
    require(name in wire.LOGS or name in inputs["outputs"], "NOT_ALLOWED", 3)
    limit = inputs["log_bytes"] if name in wire.LOGS else inputs["artifact_bytes"]
    cursor = entry["copies"].get(name)
    size = cursor["offset"] if cursor else 0
    require(type(size) is int and 0 <= size <= limit <= wire.STREAM, "CURSOR_CORRUPT", 5)
    if stop is None:
        stop = size
    require(consume is None or (start == stop == 0 and not append), "INVALID_LOCAL_RANGE", 3)
    require(
        type(start) is int and type(stop) is int and 0 <= start <= stop <= size,
        "INVALID_LOCAL_RANGE",
        3,
    )
    data = bytearray()
    hasher = hashlib.sha256()
    offset = 0
    # Also refuse an oversized or type-confused local BLOB before materializing it in Python.
    for position, identity, checksum, blob in db.execute(
        "SELECT start,identity,digest,"
        "CASE WHEN typeof(body)='blob' AND length(body) BETWEEN 1 AND ? THEN body END "
        "FROM research_segments WHERE run=? AND name=? ORDER BY start",
        (wire.CHUNK, submission["run"], name),
    ):
        require(
            cursor
            and type(position) is int
            and position == offset
            and cursor["identity"] == identity
            and type(blob) is bytes
            and offset + len(blob) <= size
            and policy.hash_bytes(blob) == checksum,
            "CURSOR_CORRUPT",
            5,
        )
        hasher.update(blob)
        if consume is not None:
            consume(blob)
        if start < offset + len(blob) and offset < stop:
            data.extend(blob[max(start - offset, 0) : stop - offset])
        offset += len(blob)
    checksum = hasher.hexdigest()
    require(
        offset == size and (cursor is None or cursor["sha256"] == checksum),
        "CURSOR_CORRUPT",
        5,
    )
    if cursor and cursor["verified"]:
        sealed = (entry["status"] or {}).get("files", [])
        require(
            any(
                item["name"] == name
                and item["kind"] == ("log" if name in wire.LOGS else "artifact")
                and not item["error"]
                and item["identity"] == cursor["identity"]
                and item["bytes"] == size == cursor["available"]
                and item["sha256"] == checksum
                for item in sealed
            ),
            "OUTPUT_CHANGED",
            5,
        )
    hasher.update(append)
    return Scan(bytes(data), size, checksum, hasher.hexdigest())
