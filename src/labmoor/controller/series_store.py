"""Append-only local file decisions, their immutable byte ranges and verified summaries."""

from __future__ import annotations

import sqlite3

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import series, series_codec, store
from .identity import OPERATOR, identifier, label
from .series import CHANGED
from .store import DB

_HISTORY = "local-series-history-1"


def _actor(operation: str) -> str:
    return "worker" if operation == "VERIFY" else OPERATOR


def _stamp(operation: str, item: Record, content: bytes) -> str:
    return digest([_HISTORY, operation, item, policy.hash_bytes(content)])


def change(
    db: DB, item: Record, operation: str, *, payload: bytes = b"", summary: Record | None = None
) -> Record:
    require(db.in_transaction, "TRANSACTION_REQUIRED", 5)
    params = dict(item, overview=None if summary is None else encode(summary))
    if operation == "CREATE":
        db.execute(
            "INSERT INTO measurements VALUES(:id,:label,:format,:size,:sha256,:received,"
            ":revision,:state,:created,:updated,:rows,:receipt,:overview)",
            params,
        )
    else:
        changed = db.execute(
            "UPDATE measurements SET received=:received,revision=:revision,state=:state,"
            "updated=:updated,rows=:rows,receipt=:receipt,overview=:overview "
            "WHERE id=:id AND revision=:revision-1",
            params,
        )
        require(changed.rowcount == 1, series.CONFLICT, 3)
    stamp = _stamp(operation, item, payload)
    db.execute(
        "INSERT INTO measurement_steps VALUES(?,?,?,?,?,?)",
        (item["id"], item["revision"], operation, encode(item), payload, stamp),
    )
    store.event(
        db, _actor(operation), "SERIES", subject=item["id"], state=item["state"], evidence=stamp
    )
    return item


def _row(db: DB, key: str) -> tuple[Record, Record | None]:
    row = db.execute("SELECT * FROM measurements WHERE id=?", (key,)).fetchone()
    require(row, "UNKNOWN_SERIES", 3)
    item = dict(row)
    raw = item.pop("overview")
    if item["state"] != "READY":
        require(raw is None and item["receipt"] is None, CHANGED, 5)
        return item, None
    require(isinstance(raw, bytes), CHANGED, 5)
    summary = decode(raw, CHANGED)
    require(raw == encode(summary) and item["receipt"] == series.receipt(item, summary), CHANGED, 5)
    return item, summary


def _proof(step: sqlite3.Row, event: sqlite3.Row) -> Record:
    raw, content, operation = step["item"], step["content"], step["operation"]
    require(type(raw) is bytes and type(content) is bytes, CHANGED, 5)
    item = decode(raw, CHANGED)
    require(
        raw == encode(item)
        and item.get("id") == step["series"]
        and item.get("revision") == step["revision"]
        and step["stamp"] == _stamp(operation, item, content)
        and event["evidence"] == step["stamp"]
        and event["state"] == item.get("state")
        and event["actor"] == _actor(operation)
        and event["project"] is event["task"] is None
        and event["stamp"] == digest([event["previous"], *event[:-2]]),
        CHANGED,
        5,
    )
    return item


_EVENTS = (
    "SELECT e.*,p.stamp AS previous FROM events e JOIN events p ON p.seq=e.seq-1 "
    "WHERE e.kind='SERIES' AND e.subject=? ORDER BY e.seq"
)


def head(db: DB, key: str) -> tuple[Record, Record | None]:
    """Check the latest visible decision without loading files for the rest of a page."""
    item, summary = _row(db, key)
    step = db.execute(
        "SELECT * FROM measurement_steps WHERE series=? ORDER BY revision DESC LIMIT 1", (key,)
    ).fetchone()
    event = db.execute(_EVENTS + " DESC LIMIT 1", (key,)).fetchone()
    require(step and event and encode(_proof(step, event)) == encode(item), CHANGED, 5)
    return item, summary


def _advance(
    prior: Record, op: str, content: bytes, data: bytearray, summary: Record | None, at: str
) -> Record:
    result = dict(prior, revision=prior["revision"] + 1, updated=at)
    state = prior["state"]
    require(bool(content) == (op == "APPEND"), CHANGED, 5)
    if op == "APPEND" and state == "RECEIVING":
        series.boundary(content, prior["size"] - len(data))
        lines = content.count(b"\n") + int(not content.endswith(b"\n"))
        if not data and prior["format"] == "csv":
            lines -= 1
        data.extend(content)
        result.update(received=len(data), rows=prior["rows"] + lines)
        require(lines >= 1 and result["rows"] <= series.MAX_ROWS, CHANGED, 5)
        if len(data) == prior["size"]:
            require(policy.hash_bytes(bytes(data)) == prior["sha256"], CHANGED, 5)
            result["state"] = "QUEUED"
    elif op in ("PAUSE", "RESTORE") and state == "RECEIVING":
        require(op == "RESTORE" or prior["revision"] < series.MAX_PAUSE_REVISION, CHANGED, 5)
        result["state"] = "PAUSED"
    elif op == "RESUME" and state == "PAUSED":
        result["state"] = "RECEIVING"
    elif op == "CANCEL" and state in series.OPEN:
        result["state"] = "CANCELLED"
    elif op == "VERIFY" and state == "QUEUED" and summary is not None:
        result.update(state="READY", receipt=series.receipt(prior, summary))
    else:
        raise Problem(CHANGED, 5)
    return result


def snapshot(db: DB, key: str) -> tuple[Record, bytes, Record | None]:
    item, summary = _row(db, key)
    data = bytearray()
    steps = db.execute("SELECT * FROM measurement_steps WHERE series=? ORDER BY revision", (key,))
    events = db.execute(_EVENTS, (key,))
    expected = dict(
        item,
        revision=0,
        state="RECEIVING",
        received=0,
        rows=0,
        updated=item["created"],
        receipt=None,
    )
    identifier(key)
    label(item["label"])
    series.file_info(item["format"], item["size"], item["sha256"])
    codec.timestamp(item["created"])
    count = 0
    for revision, step in enumerate(steps):
        count += 1
        event = events.fetchone()
        require(event and step["revision"] == revision, CHANGED, 5)
        actual = _proof(step, event)
        op = step["operation"]
        if revision == 0:
            require(op == "CREATE" and not step["content"], CHANGED, 5)
        else:
            codec.timestamp(actual.get("updated"))
            expected = _advance(expected, op, step["content"], data, summary, actual["updated"])
        require(encode(actual) == encode(expected), CHANGED, 5)
    require(
        events.fetchone() is None
        and count == item["revision"] + 1
        and encode(item) == encode(expected),
        CHANGED,
        5,
    )
    return item, bytes(data), summary


def verify(db: DB) -> None:
    series.budget(db)
    total = db.execute("SELECT count(*) FROM measurement_steps").fetchone()[0]
    proofs = db.execute("SELECT count(*) FROM events WHERE kind='SERIES'").fetchone()[0]
    require(proofs == total, CHANGED, 5)
    active: set[str] = set()
    for (key,) in db.execute("SELECT id FROM measurements"):
        item, data, summary = snapshot(db, key)
        if item["state"] != "CANCELLED":
            require(item["sha256"] not in active, CHANGED, 5)
            active.add(item["sha256"])
        if data:
            points = series_codec.parse(data, item["format"])
            require(len(points) == item["rows"], CHANGED, 5)
            if summary is not None:
                require(encode(series_codec.summarize(points)) == encode(summary), CHANGED, 5)


def retire(db: DB) -> None:
    rows = db.execute("SELECT id FROM measurements WHERE state='RECEIVING' ORDER BY rowid")
    for (key,) in rows.fetchall():
        item, _ = head(db, key)
        item.update(state="PAUSED", revision=item["revision"] + 1, updated=codec.now())
        change(db, item, "RESTORE")
