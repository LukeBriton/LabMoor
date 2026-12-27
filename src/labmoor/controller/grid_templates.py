"""Operator-managed immutable parameter templates. Application only creates a fresh draft."""

from __future__ import annotations

from ..execution import codec
from ..private import Record, digest, encode, require
from . import grid_history as history
from . import records, review_history, store
from .identity import OPERATOR, fields, identifier, label, new_id, number
from .store import DB


def _head(db: DB, args: Record) -> history.Chain:
    versions = history.chain(db, identifier(args["template"]), {})
    require(versions, "TEMPLATE_UNKNOWN", 3)
    require(versions[-1][1]["digest"] == args["head"], "TEMPLATE_CHANGED", 3)
    return versions


def page(db: DB, args: Record) -> Record:
    fields(args, "", "project template before limit")
    before = number(args.get("before", review_history.MAX_REVISION), 1, review_history.MAX_REVISION)
    limit = number(args.get("limit", 20), 1, 50)
    history.check_index(db)
    params: list[object] = [before]
    query = "SELECT g.seq,g.id,g.version FROM grid_templates g WHERE g.seq<?"
    if "project" in args:
        query += " AND g.project=?"
        params.append(identifier(args["project"]))
    if "template" in args:
        query += " AND g.id=?"
        params.append(identifier(args["template"]))
    else:
        query += (
            " AND NOT EXISTS (SELECT 1 FROM grid_templates t "
            "WHERE t.id=g.id AND t.version>g.version)"
        )
    rows = db.execute(query + " ORDER BY g.seq DESC LIMIT ?", (*params, limit + 1)).fetchall()
    items = []
    cache: history.Cache = {}
    for seq, key, version in rows[:limit]:
        versions = history.chain(db, key, cache)
        require(versions[version - 1][0] == seq, history.DAMAGED, 5)
        items.append(history.describe(versions[version - 1][1], versions[-1][1]))
    return dict(items=items, next=rows[limit - 1][0] if len(rows) > limit else None)


def save(db: DB, args: Record) -> Record:
    updating = "template" in args
    fields(args, "plan digest revision " + ("template head" if updating else "name"))
    plan = records.plan_info(db, records.Scope(), args["plan"])
    require(plan["digest"] == args["digest"], "INPUT_CHANGED", 3)
    revision = number(args["revision"], 1, review_history.MAX_REVISION)
    require(review_history.current(db, plan)["revision"] == revision, "REVIEW_CHANGED", 3)
    require("continuation" not in plan, "TEMPLATE_SOURCE", 3)
    history.origin(db, plan, {})
    counts = history.check_index(db)
    require(counts["template_versions"] < history.TOTAL, "TEMPLATE_LIMIT", 3)
    previous = None
    if updating:
        current = _head(db, args)[-1][1]
        require(current["project"] == plan["project"], "TEMPLATE_SOURCE", 3)
        require(current["version"] < history.VERSIONS, "TEMPLATE_LIMIT", 3)
        require(history.changes(current, plan), "TEMPLATE_UNCHANGED", 3)
        key, name = current["id"], current["name"]
        version = current["version"] + 1
        previous = current["digest"]
    else:
        key, name, version = new_id(), label(args["name"]), 1
        exists = db.execute(
            "SELECT 1 FROM grid_templates WHERE project=? AND name=?", (plan["project"], name)
        ).fetchone()
        require(not exists, "TEMPLATE_EXISTS", 3)
        require(counts["templates"] < history.LIMIT, "TEMPLATE_LIMIT", 3)
    created = codec.now()
    body = history.body(key, name, version, previous, plan, revision, created)
    stamp = digest(body)
    seq = store.event(
        db,
        OPERATOR,
        history.EVENT,
        subject=key,
        evidence=stamp,
        state="UPDATED" if updating else "CREATED",
        at=created,
    )
    db.execute(
        "INSERT INTO grid_templates VALUES(?,?,?,?,?,?,?,?)",
        (key, version, plan["project"], name, plan["id"], seq, encode(body), stamp),
    )
    row = history.chain(db, key, {})[-1][1]
    return dict(template=history.describe(row, row))


def prepare(db: DB, args: Record) -> tuple[Record, Record]:
    fields(args, "template version digest head", " ".join(history.FIELDS))
    history.check_index(db)
    versions = _head(db, args)
    version = number(args["version"], 1, history.VERSIONS)
    require(version <= len(versions), "TEMPLATE_UNKNOWN", 3)
    row = versions[version - 1][1]
    require(row["digest"] == args["digest"], "TEMPLATE_CHANGED", 3)
    settings = dict(project=row["project"], **{k: args.get(k, row[k]) for k in history.FIELDS})
    reference = dict(
        id=row["id"],
        version=version,
        digest=row["digest"],
        head=args["head"],
        changed=history.changes(row, settings),
    )
    return settings, reference


def receipt(db: DB, action: str, result: Record, cache: history.Cache) -> None:
    """The saved response always describes the object as it was at creation."""
    with history.checking():
        if action == "template-save":
            saved = result["template"]
            versions = history.chain(db, identifier(saved["id"]), cache)
            row = versions[number(saved["version"], 1, len(versions)) - 1][1]
            expected = dict(template=history.describe(row, row))
        else:
            plan = records.plan_info(db, records.Scope(), result["plan"]["id"])
            require("template" in plan, history.DAMAGED, 5)
            history.origin(db, plan, cache)
            expected = dict(plan=dict(plan, state="DRAFT", expires=None))
        require(encode(expected) == encode(result), history.DAMAGED, 5)
