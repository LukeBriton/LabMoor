"""Browse, withdraw or replace an unsubmitted plan. Never consume an execution grant."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec, ledger
from ..private import Record, digest, encode, require
from . import access, input_review, organization, planning, provenance, records, views, workspace
from .exposure import Catalog

PAGE = 12


def save(home: Path, data: Record, baseline: Record | None = None) -> Record:
    """Freeze a local draft without consulting device observations or issuing a contract."""
    cat = Catalog(home)
    require(type(data) is dict and data.get("gpu_uuid") is None, "OFFLINE_DEVICE", 3)
    with access.writer(home):
        with records.transaction(home) as db:
            settings = cat.private_settings(data, db)
            declarations = [
                input_review.audited(db, cat, host)[0]["target"] for host in settings["hosts"]
            ]
        source, raw = provenance.select(home, settings, baseline)
        inputs = workspace.job(settings, source["manifest"])
        env = settings["environment"]
        refs = {r["name"] for r in settings["references"]}
        require(
            any(
                (env is None or env in target["environments"])
                and refs <= target["resources"].keys()
                for target in declarations
            ),
            "NO_REGISTERED_INPUTS",
            3,
        )
        ids = dict(planning.identifiers(), draft_version=1)
        with records.transaction(home) as db:
            plan = planning.build(home, db, settings, source, ids, codec.now())
            require(provenance.local(plan), "INVALID_DRAFT", 5)
            workspace.freeze(home, inputs, raw)
            records.save_plan(db, plan)
    return views.preview(cat, plan)


def retry(home: Path, run: str, attempt: str, confirm: str) -> Record:
    """Prepare a new Run from terminal evidence. No automatic retries or permission reuse."""
    codec.uuid(run)
    codec.uuid(attempt)
    codec.sha(confirm)
    cat = Catalog(home)
    with access.writer(home):
        with records.transaction(home) as db:
            plan, entry = records.load(db, run)
            require(
                plan["attempt"] == attempt
                and entry["submission_digest"] == confirm
                and entry["phase"] in ("FAILED", "CANCELLED", "REJECTED")
                and provenance.sealed(plan, entry),
                "RETRY_UNSAFE",
                3,
            )
        settings = plan["settings"]
        require(cat.settings(settings) is not None, "PRIVATE_INPUT", 3)
        source, _ = provenance.select(home, settings, provenance.reference(plan, True))
        with records.transaction(home) as db:
            ids = dict(planning.identifiers(), draft_version=1, retry_of=run)
            child = planning.build(home, db, settings, source, ids, codec.now())
            require(
                provenance.local(child) and child["input_identity"] == plan["input_identity"],
                "RETRY_UNSAFE",
                3,
            )
            records.save_plan(db, child)
    return views.preview(cat, child)


def listing(home: Path, before: str | None = None) -> Record:
    if before is not None:
        codec.uuid(before)
    cat = Catalog(home)
    with records.browse(home) as db:
        at = codec.now()
        keys = records.pending(db, PAGE + 1, before)
        review = planning.Review(home, db, at)
        items = []
        notes = organization.read(db, cat)
        for key in keys[:PAGE]:
            plan = records.plan(db, key)
            items.append(views.preview(cat, plan, at=at, review_error=review.issue(plan)))
            items[-1]["organization"] = organization.lookup(notes, "plan", key)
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
            local = provenance.local(parent)
            origin = provenance.reference(parent, True) if local else provenance.choice(parent)
            source, _ = provenance.select(home, settings, origin)
            require(
                source["snapshot"] == parent["snapshot"]
                and source["origin"] == parent["origin"]
                and (local or source.get("prior") == parent.get("prior")),
                "DRAFT_CHANGED",
                3,
            )
        with records.transaction(home) as db:
            pending(db, key, confirm)
            child = None
            if source is not None:
                ids = planning.identifiers()
                ids["previous_plan"] = key
                for field in ("variant", "retry_of"):
                    if field in parent:
                        ids[field] = parent[field]
                child = planning.build(home, db, settings, source, ids, codec.now())
                require(child["input_identity"] == parent["input_identity"], "DRAFT_CHANGED", 3)
                records.save_plan(db, child)
                inherited = organization.inherit(db, cat, key, child["id"])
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
            preview = dict(views.preview(cat, child), organization=inherited) if child else None
            return dict(closed=key, plan=preview)
