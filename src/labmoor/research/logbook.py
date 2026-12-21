"""Read a bounded, redacted page of already synchronized log bytes, always offline."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Record, require
from . import diagnosis, offline, progress, records, segments, telemetry, training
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
    monitor: bool = False,
) -> Record:
    return _window(
        db, entry, stream, blocked, before, anchor, depth=1, diagnose=diagnose, monitor=monitor
    )[0]


def _window(
    db: sqlite3.Connection,
    entry: Record,
    stream: str,
    blocked: set[str],
    before: int | None,
    anchor: str | None,
    *,
    depth: int,
    diagnose: bool = False,
    monitor: bool = False,
) -> list[Record]:
    """One verified chain supplies a bounded number of independently bookmarked pages."""
    require(stream in wire.LOGS, "INVALID_LOG_PAGE", 3)
    codec.integer(depth, 1, 8)
    cursor = entry["copies"].get(stream, {})
    size = cursor.get("offset", 0)
    truncated = any(
        f["name"] == stream and f.get("truncated") for f in (entry["status"] or {}).get("files", [])
    )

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
    floor = max(0, end - (training.WINDOW if monitor else telemetry.MAX_TAIL * depth))
    scan = segments.inspect(db, entry, stream, start=floor, stop=end)
    pages = []
    for i in range(depth):
        start = max(0, end - telemetry.MAX_TAIL)
        data = scan.data[start - floor : end - floor]
        latest = before is None and i == 0
        view = telemetry.tail(
            data,
            bool(cursor.get("verified")) and not truncated,
            blocked,
            offset=start,
            latest=latest,
        )
        if truncated and cursor.get("verified"):
            view["pending"] = False
        if monitor and latest:
            view["training"] = progress.stream(entry, stream, scan.data, floor, blocked)
        next_end = view["before"]
        if diagnose and stream == "stderr" and latest:
            view["diagnosis"] = diagnosis.describe(entry, data, start)
        if depth > 1:
            del view["samples"]
        pages.append(dict(**view, anchor=bookmark(next_end) if next_end else None))
        if not next_end:
            break
        require(start <= next_end < end, "INVALID_LOG_PAGE", 5)
        end = next_end
    return pages


def earlier(home: Path, run: str, stream: str, before: int, anchor: str) -> Record:
    codec.uuid(run)
    codec.integer(before, 1, wire.STREAM)
    codec.sha(anchor)
    cat = Catalog(home)
    with offline.view(home) as db:
        _, entry = records.load(db, run)
        return dict(pages=_window(db, entry, stream, cat.blocked, before, anchor, depth=8))


def browse(home: Path, run: str, stream: str, before: int | None, anchor: str | None) -> Record:
    codec.uuid(run)
    cat = Catalog(home)
    with offline.view(home) as db:
        _, entry = records.load(db, run)
        return page(db, entry, stream, cat.blocked, before, anchor)
