"""Operator-only offline measurements. No server-side file paths or executable content."""

from __future__ import annotations

import base64
import binascii
import re

from ..execution import codec
from ..private import Problem, Record, digest, require
from ..snapshot import policy
from . import series_codec, store
from .identity import OPERATOR, fields, identifier, label, new_id, number
from .store import DB

MAX_COUNT = 128
MAX_SIZE = series_codec.MAX_BYTES
MAX_TOTAL = 8 * MAX_SIZE
MAX_ROWS = series_codec.MAX_ROWS
CHUNK = 48 * 1024
MIN_CHUNK = CHUNK - series_codec.MAX_LINE + 1
MAX_PAUSE_REVISION = 100
WRITES = {"series-create", "series-append", "series-pause", "series-resume", "series-cancel"}
READS = {"series-list", "series-info", "series-data", "series-curve", "series-source"}
CHANGED = "SERIES_CHANGED"
CONFLICT = "SERIES_CONFLICT"
LIMIT = "SERIES_LIMIT"
FORMAT = "local-measurements-1"
OPEN = ("RECEIVING", "PAUSED")


def file_info(fmt: object, size: object, sha256: object) -> None:
    require(fmt in ("csv", "jsonl"), "SERIES_FORMAT")
    require(type(size) is int and 1 <= size <= MAX_SIZE, LIMIT)
    require(isinstance(sha256, str) and re.fullmatch("[0-9a-f]{64}", sha256), "SERIES_DIGEST")


def budget(db: DB) -> Record:
    count, used, reserved = db.execute(
        "SELECT count(*), coalesce(sum(received),0),"
        "coalesce(sum(CASE WHEN state IN ('RECEIVING','PAUSED') THEN size-received ELSE 0 END),0)"
        " FROM measurements"
    ).fetchone()
    require(
        0 <= count <= MAX_COUNT and min(used, reserved) >= 0 and used + reserved <= MAX_TOTAL,
        CHANGED,
        5,
    )
    return dict(
        count=count,
        max_count=MAX_COUNT,
        used=used,
        reserved=reserved,
        limit=MAX_TOTAL,
        available=MAX_TOTAL - used - reserved,
        max_size=MAX_SIZE,
        chunk=CHUNK,
        max_rows=MAX_ROWS,
    )


def receipt(item: Record, summary: Record) -> str:
    return digest(
        [FORMAT, {k: item[k] for k in ("id", "label", "format", "size", "sha256")}, summary]
    )


def boundary(payload: bytes, remaining: int) -> None:
    require(type(payload) is bytes and 0 < len(payload) <= min(remaining, CHUNK), "SERIES_CHUNK")
    if len(payload) < remaining:
        require(len(payload) >= MIN_CHUNK and payload.endswith(b"\n"), "SERIES_CHUNK")


def _unpack(data: object) -> bytes:
    if isinstance(data, str) and 0 < len(data) <= 4 * CHUNK // 3 and data.isascii():
        try:
            raw = base64.b64decode(data, validate=True)
        except (ValueError, binascii.Error):
            pass
        else:
            if base64.b64encode(raw).decode("ascii") == data:
                return raw
    raise Problem("SERIES_CHUNK")


def _create(db: DB, args: Record) -> Record:
    from . import series_store

    fields(args, "label format size sha256")
    name = label(args["label"])
    fmt, size, sha256 = args["format"], args["size"], args["sha256"]
    file_info(fmt, size, sha256)
    require(store.mode(db) != "DRAINING", "DRAINING", 3)
    require(
        not db.execute(
            "SELECT 1 FROM measurements WHERE sha256=? AND state!='CANCELLED'", (sha256,)
        ).fetchone(),
        "SERIES_EXISTS",
        3,
    )
    room = budget(db)
    require(room["count"] < MAX_COUNT and room["available"] >= size, LIMIT, 3)
    now = codec.now()
    item = dict(
        id=new_id(),
        label=name,
        format=fmt,
        size=size,
        sha256=sha256,
        received=0,
        revision=0,
        state="RECEIVING",
        created=now,
        updated=now,
        rows=0,
        receipt=None,
    )
    return series_store.change(db, item, "CREATE")


def write(db: DB, actor: str, action: str, args: Record) -> Record:
    from . import series_store

    require(actor == OPERATOR, "PERMISSION_DENIED", 3)
    require(action in WRITES, "UNSUPPORTED_OPERATION")
    if action == "series-create":
        return dict(series=_create(db, args))
    fields(args, "series revision" + (" offset data" if action == "series-append" else ""))
    current, data, _ = series_store.snapshot(db, identifier(args["series"]))
    require(number(args["revision"], 0, 2**53 - 1) == current["revision"], CONFLICT, 3)
    state = current["state"]
    item = dict(current, revision=current["revision"] + 1, updated=codec.now())
    operation = action.removeprefix("series-").upper()
    payload = b""
    if action == "series-append":
        require(store.mode(db) != "DRAINING", "DRAINING", 3)
        offset = number(args["offset"], 0, MAX_SIZE)
        require(state == "RECEIVING" and offset == len(data), CONFLICT, 3)
        payload = _unpack(args["data"])
        boundary(payload, item["size"] - offset)
        data += payload
        if len(data) == item["size"]:
            require(policy.hash_bytes(data) == item["sha256"], "SERIES_DIGEST", 3)
            item["state"] = "QUEUED"
        points = series_codec.parse(data, item["format"])
        item.update(received=len(data), rows=len(points))
    elif action == "series-pause":
        require(state == "RECEIVING", CONFLICT, 3)
        require(current["revision"] < MAX_PAUSE_REVISION, LIMIT, 3)
        item["state"] = "PAUSED"
    elif action == "series-resume":
        require(state == "PAUSED", CONFLICT, 3)
        require(store.mode(db) != "DRAINING", "DRAINING", 3)
        item["state"] = "RECEIVING"
    else:
        require(state in OPEN, CONFLICT, 3)
        item["state"] = "CANCELLED"
    return dict(series=series_store.change(db, item, operation, payload=payload))


def _listing(db: DB, args: Record) -> Record:
    from . import series_store

    fields(args, "", "before limit")
    limit = number(args.get("limit", 20), 1, 50)
    before = number(args.get("before", 2**53 - 1), 1, 2**53 - 1)
    rows = db.execute(
        "SELECT rowid,id FROM measurements WHERE rowid<? ORDER BY rowid DESC LIMIT ?",
        (before, limit + 1),
    ).fetchall()
    items = [series_store.head(db, row["id"])[0] for row in rows[:limit]]
    return dict(
        items=items, next=rows[limit - 1]["rowid"] if len(rows) > limit else None, budget=budget(db)
    )


def read(db: DB, actor: str, action: str, args: Record) -> Record:
    from . import series_store

    require(actor == OPERATOR, "PERMISSION_DENIED", 3)
    require(action in READS, "UNSUPPORTED_OPERATION")
    if action == "series-list":
        return _listing(db, args)
    if action == "series-info":
        fields(args, "series")
        item, _, summary = series_store.snapshot(db, identifier(args["series"]))
        return dict(series=item, summary=summary)
    if action == "series-source":
        fields(args, "series offset")
    elif action == "series-curve":
        fields(args, "series segment split metric")
    else:
        fields(args, "series", "after limit")
    item, data, summary = series_store.snapshot(db, identifier(args["series"]))
    require(item["state"] == "READY" and summary is not None, "SERIES_NOT_READY", 3)
    if action == "series-source":
        offset = number(args["offset"], 0, len(data) - 1)
        raw = data[offset : offset + CHUNK]
        end = offset + len(raw)
        return dict(
            offset=offset,
            data=base64.b64encode(raw).decode("ascii"),
            next=end if end < len(data) else None,
            sha256=policy.hash_bytes(raw),
        )
    points = series_codec.parse(data, item["format"])
    require(
        len(points) == item["rows"] and digest(series_codec.summarize(points)) == digest(summary),
        CHANGED,
        5,
    )
    if action == "series-curve":
        return dict(
            curve=series_codec.curve(points, args["segment"], args["split"], args["metric"])
        )
    after = number(args.get("after", 0), 0, MAX_ROWS)
    limit = number(args.get("limit", 20), 1, 100)
    end = after + limit
    return dict(items=points[after:end], next=end if end < len(points) else None)
