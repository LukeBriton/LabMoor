"""Browse, withdraw or replace an unsubmitted plan. Never consume an execution grant."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec, ledger
from ..private import Record, digest, encode, require
from . import access, planning, provenance, records, views
from .exposure import Catalog

PAGE = 12


def listing(home: Path, before: str | None = None) -> Record:
    if before is not None:
        codec.uuid(before)
    cat = Catalog(home)
    with records.browse(home) as db:
        at = codec.now()
        keys = records.pending(db, PAGE + 1, before)
        review = planning.Review(home, db, at)
        items = []
        for key in keys[:PAGE]:
            plan = records.plan(db, key)
            items.append(views.preview(cat, plan, at=at, review_error=review.issue(plan)))
    return dict(
        plans=items,
        before=keys[PAGE - 1] if len(keys) > PAGE else None,
        next_change=views.next_change(at, [], [], items, []),
    )


def pending(db: sqlite3.Connection, key: str, confirm: str) -> Record:
    plan = records.plan(db, key)
    records.open_plan(db, key)
    require(records.plan_digest(plan) == confirm, "REVIEW_REQUIRED", 3)
    require(
        not db.execute("SELECT 1 FROM research_runs WHERE id=?", (plan["run"],)).fetchone(),
        "PLAN_USED",
        3,
    )
    return plan


def change(home: Path, action: str, key: str, confirm: str) -> Record:
    codec.uuid(key)
    codec.sha(confirm)
    require(action in ("replan", "withdraw"), "UNSUPPORTED_OPERATION", 3)
    with access.writer(home):
        with records.transaction(home) as db:
            parent = pending(db, key, confirm)
        cat = Catalog(home)
        settings = parent["settings"]
        source = None
        if action == "replan":
            require(cat.settings(settings) is not None, "PRIVATE_INPUT", 3)
            source, _ = provenance.select(home, settings, provenance.choice(parent))
            require(
                source["snapshot"] == parent["snapshot"]
                and source["origin"] == parent["origin"]
                and source.get("prior") == parent.get("prior"),
                "DRAFT_CHANGED",
                3,
            )
        with records.transaction(home) as db:
            pending(db, key, confirm)
            child = None
            if source is not None:
                ids = planning.identifiers()
                ids["previous_plan"] = key
                if "variant" in parent:
                    ids["variant"] = parent["variant"]
                child = planning.build(home, db, settings, source, ids, codec.now())
                require(child["input_identity"] == parent["input_identity"], "DRAFT_CHANGED", 3)
                records.save_plan(db, child)
            body = dict(
                plan=key,
                confirm=confirm,
                action=action,
                successor=child["id"] if child else None,
                successor_digest=records.plan_digest(child) if child else None,
                at=codec.now(),
                operator=ledger.actor(),
            )
            db.execute(
                "INSERT INTO research_plan_closures VALUES(?,?,?,?)",
                (key, body["successor"], digest(body), encode(body)),
            )
            ledger.audit(db, key, "research-" + action, digest(body))
            return dict(closed=key, plan=views.preview(cat, child) if child else None)
