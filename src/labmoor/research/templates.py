"""Local experiment recipes. Only immutable plan references are retained, never grants."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from pathlib import Path

from ..execution import codec, ledger
from ..private import Record, decode, encode, require
from . import access, offline, provenance, records
from . import protocol as wire
from .exposure import Catalog


def table(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS research_templates "
        "(id TEXT PRIMARY KEY, label TEXT UNIQUE, digest TEXT UNIQUE, body BLOB)"
    )


def load(db: sqlite3.Connection, key: str, stamp: str | None = None) -> tuple[Record, Record]:
    codec.uuid(key)
    require(
        offline.optional(db, "research_templates", "research-save-template"), "UNKNOWN_TEMPLATE", 3
    )
    row = db.execute(
        "SELECT label,digest,body FROM research_templates WHERE id=?", (key,)
    ).fetchone()
    require(row, "UNKNOWN_TEMPLATE", 3)
    data = decode(row[2])
    require(
        row[1] == wire.h("template", data)
        and key == data["id"]
        and row[0] == data["label"].casefold()
        and data["operator"] == ledger.actor(),
        "TEMPLATE_CHANGED",
        3,
    )
    require(stamp is None or row[1] == stamp, "TEMPLATE_CHANGED", 3)
    plan = records.plan(db, data["plan"])
    require(
        records.plan_digest(plan) == data["confirm"]
        and plan["snapshot"] == data["source"]["snapshot"],
        "TEMPLATE_CHANGED",
        3,
    )
    return data, plan


def summary(cat: Catalog, data: Record, plan: Record) -> Record:
    settings = plan["settings"]
    return dict(
        id=data["id"],
        stamp=wire.h("template", data),
        label=cat.title(data["label"]),
        created=data["created"],
        archived=data["archived"],
        source=data["source"],
        project=cat.title(settings["project"]),
        entry=cat.title(settings["entry"]),
        environment=cat.title(settings["environment"]) if settings["environment"] else None,
        group=cat.title(settings["group"]),
        seconds=settings["seconds"],
        gpu_count=settings["gpu_count"],
        files=len(settings["files"]),
        available=cat.settings(settings) is not None and cat.clean(data["label"]),
    )


def listing(db: sqlite3.Connection, cat: Catalog) -> list[Record]:
    if not offline.optional(db, "research_templates", "research-save-template"):
        return []
    keys = [r[0] for r in db.execute("SELECT id FROM research_templates ORDER BY rowid DESC")]
    return [summary(cat, *load(db, key)) for key in keys]


def save(home: Path, label: str, plan_id: str, confirm: str, mode: str) -> Record:
    """Saving a local recipe neither freezes new files nor reads current project contents."""
    cat = Catalog(home)
    require(
        cat.clean(label)
        and unicodedata.normalize("NFKC", label) == label
        and label.strip() == label
        and re.fullmatch(r"[\w][\w \-]{0,47}", label),
        "INVALID_TEMPLATE_LABEL",
        3,
    )
    codec.uuid(plan_id)
    codec.sha(confirm)
    require(mode in ("current", "frozen"), "INVALID_SOURCE", 3)
    with access.writer(home), records.transaction(home) as db:
        table(db)
        plan = records.plan(db, plan_id)
        require(records.plan_digest(plan) == confirm, "TEMPLATE_CHANGED", 3)
        require(cat.settings(plan["settings"]) is not None, "PRIVATE_INPUT", 3)
        source = provenance.reference(plan, mode == "frozen")
        if mode == "frozen":
            parent = provenance.choice(plan)
            if (
                parent
                and parent["mode"] == "frozen"
                and not db.execute(
                    "SELECT 1 FROM research_runs WHERE plan=?", (plan_id,)
                ).fetchone()
            ):
                source = parent
            bound = provenance.base(db, source)
            original, entry = records.load(db, bound["run"])
            require(
                provenance.sealed(original, entry)
                and original["snapshot"] == plan["snapshot"]
                and original["settings"]["project"] == plan["settings"]["project"],
                "SNAPSHOT_UNAVAILABLE",
                3,
            )
        key = codec.identifier()
        data = dict(
            id=key,
            label=label,
            operator=ledger.actor(),
            created=codec.now(),
            archived=False,
            revision=1,
            source=source,
            plan=plan_id,
            confirm=confirm,
        )
        stamp = wire.h("template", data)
        require(
            db.execute(
                "INSERT OR IGNORE INTO research_templates VALUES(?,?,?,?)",
                (data["id"], label.casefold(), stamp, encode(data)),
            ).rowcount
            == 1,
            "TEMPLATE_EXISTS",
            3,
        )
        ledger.audit(db, key, "research-save-template", stamp)
        return summary(cat, data, plan)


def change(home: Path, key: str, stamp: str, archived: bool) -> Record:
    """Archive or restore an exact revision. Retain all source and execution evidence."""
    codec.sha(stamp)
    require(type(archived) is bool, "INVALID_REQUEST")
    cat = Catalog(home)
    with access.writer(home), records.transaction(home) as db:
        item, plan = load(db, key, stamp)
        require(item["archived"] != archived, "TEMPLATE_CHANGED", 3)
        new = dict(item, archived=archived, revision=item["revision"] + 1)
        changed = wire.h("template", new)
        require(
            db.execute(
                "UPDATE research_templates SET digest=?,body=? WHERE id=? AND digest=?",
                (changed, encode(new), key, stamp),
            ).rowcount
            == 1,
            "TEMPLATE_CHANGED",
            3,
        )
        ledger.audit(
            db,
            key,
            "research-archive-template" if archived else "research-restore-template",
            changed,
        )
        return summary(cat, new, plan)


def settings(home: Path, key: str, stamp: str | None = None) -> tuple[Record, Record]:
    with offline.view(home) as db:
        data, plan = load(db, key, stamp)
        require(not data["archived"], "TEMPLATE_ARCHIVED", 3)
        return plan["settings"], data["source"]


def draft(home: Path, key: str, stamp: str) -> Record:
    codec.sha(stamp)
    inputs, source = settings(home, key, stamp)
    cat = Catalog(home)
    visible = cat.settings(inputs)
    require(visible is not None, "PRIVATE_INPUT", 3)
    return dict(settings=visible, source=source)
