"""Append-only cursors for independently authorized, immutable object downloads."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, decode, digest, encode, require
from . import object_audit, object_files, object_reader, offline, physical
from . import protocol as wire

ACTION = "research-object-v1"
TABLE = "research_objects_v1"


@dataclass
class Trace:
    key: str
    run: str
    prior: str | None = None
    at: str | None = None
    action: str | None = None
    error: str | None = None
    source: str | None = None
    checksum: str | None = None
    sealed: Record | None = None
    offset: int = 0
    parts: list[Record] = field(default_factory=list)

    def record(self, event: Record, stamp: str) -> None:
        kind, data = event["action"], event["data"]
        require(
            not self.checksum
            and event["key"] == self.key
            and event["run"] == self.run
            and event["prior"] == self.prior
            and event["version"] == 1
            and stamp == wire.h("object-change", event),
            "OBJECT_HISTORY",
            5,
        )
        codec.timestamp(event["at"])
        self.error = None
        if kind == "RANGE":
            self.advance(data)
        elif kind == "SEALED":
            codec.fields(data, "sha256 identity name")
            codec.sha(data["identity"])
            codec.sha(data["sha256"])
            require(re.fullmatch(r"[0-9a-f]{16}", data["name"]), "OBJECT_HISTORY", 5)
            require(
                self.sealed is None
                and self.parts
                and self.offset == self.item["bytes"]
                and self.item["sha256"] in (None, data["sha256"]),
                "OBJECT_HISTORY",
                5,
            )
            self.sealed = data
        elif kind == "VERIFIED":
            require(self.sealed and data == dict(sha256=self.sealed["sha256"]), "OBJECT_HISTORY", 5)
            self.checksum = data["sha256"]
        elif kind == "FAILED":
            codec.fields(data, "error")
            wire.text(data["error"], wire.CODE)
            self.error = data["error"]
        else:
            require(kind in ("PAUSED", "LIMIT", "EXPIRED") and data == {}, "OBJECT_HISTORY", 5)
        self.prior, self.at, self.action = stamp, event["at"], kind

    @property
    def item(self) -> Record:
        return dict(self.parts[0]["request"]["object"])

    def advance(self, part: Record) -> None:
        codec.fields(part, "id call request response")
        require(re.fullmatch("[a-f0-9]{32}", part["id"]), "OBJECT_HISTORY", 5)
        codec.sha(part["call"])
        req, reply = part["request"], part["response"]
        try:
            object_reader.validate(req)
        except physical.Refused as exc:
            raise Problem("OBJECT_HISTORY", 5) from exc
        codec.fields(reply, "version source request sha256")
        codec.sha(reply["source"])
        codec.sha(reply["sha256"])
        item = req["object"]
        require(
            wire.h("object", [req["ref"]["submission"], item["kind"], item["name"]]) == self.key
            and req["ref"]["run"] == self.run
            and req["offset"] == self.offset
            and req["length"] == min(object_reader.RANGE, item["bytes"] - self.offset)
            and req["source"] == self.source
            and self.source in (None, reply["source"])
            and reply["request"] == digest(req)
            and reply["version"] == object_reader.VERSION,
            "OBJECT_HISTORY",
            5,
        )
        if self.parts:
            first = self.parts[0]["request"]
            require(
                all(
                    encode(req[k]) == encode(first[k])
                    for k in ("ref", "target", "proof", "events", "object")
                ),
                "OBJECT_HISTORY",
                5,
            )
        self.parts.append(part)
        self.source = reply["source"]
        self.offset += req["length"]

    def view(self) -> Record:
        return dict(
            run=self.run,
            offset=self.offset,
            at=self.at,
            action=self.action,
            error=self.error,
            checksum=self.checksum,
            ranges=len(self.parts),
            stamp=self.prior,
        )

    def verify(self, home: Path) -> None:
        if not self.parts:
            return
        with offline.view(home) as db:
            for part in self.parts:
                object_audit.authorized(db, part)
        for part in self.parts:
            object_files.block(home, part)
        if self.checksum:
            path = object_files.destination(home, self.key)
            object_files.verify(path, self.offset, self.checksum)
            require(
                self.sealed and object_files.mark(path.lstat()) == self.sealed["identity"],
                "LOCAL_OBJECT_CHANGED",
                5,
            )


def traces(db: sqlite3.Connection, key: str | None = None) -> dict[str, Trace]:
    if not offline.optional(db, TABLE, ACTION):
        return {}
    audit_query = "SELECT subject,actor,outcome FROM audit WHERE operation=?"
    event_query = "SELECT id,stamp,body FROM research_objects_v1"
    keys = (key,) if key else ()
    if key:
        codec.sha(key)
        audit_query += " AND subject=?"
        event_query += " WHERE id=?"
    audit = db.execute(audit_query + " ORDER BY rowid", (ACTION, *keys))
    actor = ledger.actor()
    found: dict[str, Trace] = {}
    for obj, stamp, body in db.execute(event_query + " ORDER BY rowid", keys):
        value = decode(body)
        codec.fields(value, "version key run prior at actor action data")
        codec.sha(obj)
        codec.uuid(value["run"])
        require(
            value["actor"] == actor and audit.fetchone() == (obj, actor, stamp), "OBJECT_HISTORY", 5
        )
        trace = found.setdefault(obj, Trace(obj, value["run"]))
        trace.record(value, stamp)
    require(audit.fetchone() is None, "OBJECT_HISTORY", 5)
    return found


def load(db: sqlite3.Connection, run: str, key: str) -> Trace:
    codec.uuid(run)
    codec.sha(key)
    trace = traces(db, key).get(key, Trace(key, run))
    require(trace.run == run, "OBJECT_HISTORY", 5)
    return trace


def save(db: sqlite3.Connection, trace: Trace, action: str, data: Record) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS research_objects_v1 "
        "(id TEXT, stamp TEXT PRIMARY KEY, body BLOB NOT NULL)"
    )
    head = db.execute(
        "SELECT stamp FROM research_objects_v1 WHERE id=? ORDER BY rowid DESC LIMIT 1", (trace.key,)
    ).fetchone()
    require((head[0] if head else None) == trace.prior, "OBJECT_CHANGED", 3)
    event = dict(
        version=1,
        key=trace.key,
        run=trace.run,
        prior=trace.prior,
        at=codec.now(),
        actor=ledger.actor(),
        action=action,
        data=data,
    )
    stamp = wire.h("object-change", event)
    trace.record(event, stamp)
    db.execute("INSERT INTO research_objects_v1 VALUES(?,?,?)", (trace.key, stamp, encode(event)))
    ledger.audit(db, trace.key, ACTION, stamp)
