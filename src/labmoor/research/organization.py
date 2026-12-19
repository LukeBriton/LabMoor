"""Reversible local annotations and manual ordering. Independent of immutable execution facts."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, decode, encode, require
from ..scheduling import spec
from . import access, offline, records
from . import protocol as wire
from .exposure import Catalog

TABLE = "research_organization_v1"
ACTION = "research-organize-v1"
Index = dict[tuple[str, str], Record]


def initial() -> Record:
    return dict(priority=0, tags=[], note="", archived=False, stamp=None, at=None, available=True)


def validate(kind: str, values: Record) -> None:
    if kind == "plan":
        codec.fields(values, "priority")
        codec.integer(values["priority"], -1, 1)
        return
    require(kind == "run", "INVALID_SUBJECT")
    codec.fields(values, "tags note archived")
    tags, note = values["tags"], values["note"]
    require(
        type(values["archived"]) is bool
        and type(tags) is list
        and len(tags) <= 8
        and all(
            type(tag) is str
            and re.fullmatch(r"[\w][\w.-]{0,23}", tag)
            and tag == unicodedata.normalize("NFKC", tag)
            for tag in tags
        )
        and len({tag.casefold() for tag in tags}) == len(tags)
        and type(note) is str
        and note == note.strip()
        and len(note) <= 320
        and note.isprintable()
        and not any(v in note for v in ("<", ">", "/", "\\")),
        "INVALID_ANNOTATION",
    )


def visible(cat: Catalog, values: Record) -> bool:
    return all(cat.clean(v) for v in [*values.get("tags", []), values.get("note", "")])


def history(db: sqlite3.Connection, cat: Catalog | None) -> Index:
    """A removed or reordered entry must not silently undo an archive or priority."""
    if not offline.optional(db, TABLE, ACTION):
        return {}
    origin = ledger.actor()
    changes = db.execute(
        "SELECT subject,actor,outcome FROM audit WHERE operation=? ORDER BY rowid", (ACTION,)
    )
    result: Index = {}
    for kind, key, stamp, body in db.execute(
        "SELECT kind,item,stamp,body FROM research_organization_v1 ORDER BY rowid"
    ):
        row = decode(body)
        codec.fields(row, "version kind item actor at previous values")
        codec.uuid(key)
        spec.timestamp(row["at"])
        item = result.get((kind, key), initial())
        require(
            row["version"] == 1
            and row["kind"] == kind
            and row["item"] == key
            and row["actor"] == origin
            and row["previous"] == item["stamp"]
            and stamp == wire.h("organization", row)
            and changes.fetchone() == (key, origin, stamp),
            "ANNOTATION_HISTORY",
            5,
        )
        values = row["values"]
        validate(kind, values)
        item = dict(initial(), **values, at=row["at"], stamp=stamp)
        if cat is None or not visible(cat, values):
            item.update(tags=[], note="", available=False)
        result[kind, key] = item
    require(changes.fetchone() is None, "ANNOTATION_HISTORY", 5)
    return result


def read(db: sqlite3.Connection, cat: Catalog | None) -> Index | None:
    try:
        return history(db, cat)
    except (Problem, ValueError, TypeError, KeyError, sqlite3.DatabaseError):
        # Access to original records must survive damage to optional annotations.
        return None


def lookup(index: Index | None, kind: str, key: str) -> Record:
    if index is None:
        return dict(initial(), available=False)
    return index.get((kind, key), initial())


def append(
    db: sqlite3.Connection, kind: str, key: str, previous: str | None, values: Record
) -> Record:
    db.execute(
        "CREATE TABLE IF NOT EXISTS research_organization_v1 "
        "(kind TEXT, item TEXT, stamp TEXT PRIMARY KEY, body BLOB NOT NULL)"
    )
    row = dict(
        version=1,
        kind=kind,
        item=key,
        actor=ledger.actor(),
        at=codec.now(),
        previous=previous,
        values=values,
    )
    stamp = wire.h("organization", row)
    db.execute(
        "INSERT INTO research_organization_v1 VALUES(?,?,?,?)", (kind, key, stamp, encode(row))
    )
    ledger.audit(db, key, ACTION, stamp)
    return dict(initial(), **values, at=row["at"], stamp=stamp)


def inherit(db: sqlite3.Connection, cat: Catalog, parent: str, child: str) -> Record:
    item = lookup(history(db, cat), "plan", parent)
    if not item["priority"]:
        return initial()
    return append(db, "plan", child, None, dict(priority=item["priority"]))


def update(home: Path, args: Record) -> Record:
    """Optimistic concurrency includes the exact Run/Attempt or still-open plan."""
    codec.fields(args, "kind item confirm stamp values")
    kind, key, values = args["kind"], args["item"], args["values"]
    codec.uuid(key)
    codec.sha(args["confirm"])
    if args["stamp"] is not None:
        codec.sha(args["stamp"])
    validate(kind, values)
    cat = Catalog(home)
    require(visible(cat, values), "PRIVATE_INPUT", 3)
    with access.writer(home), records.transaction(home) as db:
        item = lookup(history(db, cat), kind, key)
        require(item["available"] and args["stamp"] == item["stamp"], "ANNOTATION_CHANGED", 3)
        if kind == "run":
            plan, entry = records.load(db, key)
            confirm = entry["submission_digest"]
            require(
                not values["archived"] or entry["phase"] in records.DONE, "ACTIVE_EXPERIMENT", 3
            )
        else:
            plan = records.plan(db, key)
            records.open_plan(db, key)
            require(
                not db.execute("SELECT 1 FROM research_runs WHERE plan=?", (key,)).fetchone(),
                "PLAN_USED",
                3,
            )
            confirm = records.plan_digest(plan)
        require(args["confirm"] == confirm, "ANNOTATION_CHANGED", 3)
        if all(item[k] == v for k, v in values.items()):
            return item
        return append(db, kind, key, args["stamp"], values)
