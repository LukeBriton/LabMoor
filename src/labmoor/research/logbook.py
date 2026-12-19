"""Read a bounded, redacted page of already synchronized log bytes, always offline."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Record, require
from . import diagnosis, offline, records, segments, telemetry
from . import protocol as wire
from .exposure import Catalog


def page(
    db: sqlite3.Connection,
    entry: Record,
    stream: str,
    blocked: set[str],
    before: int | None = None,
    anchor: str | None = None,
    *,
    diagnose: bool = False,
) -> Record:
    require(stream in wire.LOGS, "INVALID_LOG_PAGE", 3)
    cursor = entry["copies"].get(stream, {})
    size = cursor.get("offset", 0)

    def bookmark(end: int) -> str:
        return wire.h("local-page", [entry["submission"]["run"], stream, cursor, end])

    if before is None:
        require(anchor is None, "INVALID_LOG_PAGE", 3)
        end = size
    else:
        require(
            type(before) is int and 0 < before < size and bookmark(before) == anchor,
            "LOG_PAGE_CHANGED",
            3,
        )
        end = before
    start = max(0, end - telemetry.MAX_TAIL)
    scan = segments.inspect(db, entry, stream, start=start, stop=end)
    view = telemetry.tail(
        scan.data, bool(cursor.get("verified")), blocked, offset=start, latest=before is None
    )
    next_end = view["before"]
    if diagnose and stream == "stderr" and before is None:
        view["diagnosis"] = diagnosis.describe(entry, scan.data, start)
    return dict(**view, anchor=bookmark(next_end) if next_end else None)


def browse(home: Path, run: str, stream: str, before: int | None, anchor: str | None) -> Record:
    codec.uuid(run)
    cat = Catalog(home)
    with offline.view(home) as db:
        _, entry = records.load(db, run)
        return page(db, entry, stream, cat.blocked, before, anchor)
