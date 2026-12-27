"""Agent preparation derives local drafts only from explicitly shared, frozen inputs."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Record, digest, require
from ..research import (
    access,
    fences,
    offline,
    planning,
    project_scope,
    provenance,
    records,
    workspace,
)
from ..research.exposure import Catalog
from ..research.protocol import SECONDS_MAX
from . import grants, queries, receipts
from .contracts import slice_page

BUDGET = ("cpu", "memory_mib", "seconds")
TOOLS = {"validate", "preview_placement", "create_draft", "create_variants", "list_drafts"}


def drafts(db: sqlite3.Connection, key: str, scope: Record, *, local: bool = False) -> list[Record]:
    rows = receipts.history(db, key, receipts.DRAFT)
    if not rows:
        return []
    closed = fences.closures(db)
    items = []
    for i, row in enumerate(rows, 1):
        plan = records.plan(db, row["id"])
        parent = queries.item(scope, "runs", row["run"])
        require(
            provenance.local(plan)
            and row["digest"] == records.plan_digest(plan)
            and row["base"] == parent["binding"],
            "AGENT_HISTORY",
            5,
        )
        item = dict(
            draft=i,
            run=row["run"],
            budget=queries.pick(plan["settings"], *BUDGET),
            state="CLOSED" if plan["id"] in closed else "DRAFT",
            created=plan["created"],
        )
        if local:
            item["plan"] = plan["id"]
        items.append(item)
    return items


def source(home: Path, scope: Record, run: int) -> tuple[Record, Record]:
    with offline.view(home) as db:
        plan, entry = queries.experiment(db, scope, run)
        require(provenance.sealed(plan, entry), "SNAPSHOT_UNAVAILABLE", 3)
        binding = project_scope.associated(db, home, plan)
        require(binding is not None, "SHARE_CHANGED", 3)
    settings = plan["settings"]
    require(Catalog(home).settings(settings) is not None, "PREPARATION_UNAVAILABLE", 3)
    frozen, _ = provenance.select(home, settings, provenance.reference(plan, True))
    require(frozen["prior"]["project"] == binding, "SHARE_CHANGED", 3)
    return settings, frozen


def resources(original: Record, change: Record) -> Record:
    def allowed(key: str, value: int) -> bool:
        if type(value) is not int:
            return False
        if key == "seconds" and original[key] == 0:
            return 0 <= value <= SECONDS_MAX
        return bool(0 < value <= original[key])

    require(
        change.keys() <= set(BUDGET) and all(allowed(k, v) for k, v in change.items()),
        "BUDGET_EXCEEDED",
        3,
    )
    return dict(original, **change)


def preview(home: Path, scope: Record, settings: Record, inputs: Record, args: Record) -> Record:
    cat = Catalog(home)
    with offline.view(home) as db:
        for name in settings["hosts"]:
            i = queries.ordinal(scope, "hosts", name)
            require(i is not None, "NOT_SHARED", 3)
            assert i
            require(
                grants.binding(db, cat, "hosts", name)
                == queries.item(scope, "hosts", i)["binding"],
                "SHARE_CHANGED",
                3,
            )
        choice, _ = planning.evaluate(home, db, settings, inputs, codec.now())
        rows = [
            dict(
                host=queries.ordinal(scope, "hosts", r["host"]),
                state=r["status"],
                observed_at=r["observed"].get("observed_at"),
            )
            for r in choice["candidates"]
        ]
    return dict(
        ready=bool(rows and rows[0]["state"] == "ELIGIBLE" and choice["selected"]),
        **slice_page(rows, args),
    )


def create(home: Path, key: str, scope: Record, run: int, changes: list[Record]) -> Record:
    with access.writer(home):
        require(grants.load(home, key) == scope, "SHARE_CHANGED", 3)
        original, frozen = source(home, scope, run)
        specs = [resources(original, c) for c in changes]
        budgets = [queries.pick(s, *BUDGET) for s in specs]
        require(len({digest(b) for b in budgets}) == len(specs), "DUPLICATE_VARIANT", 3)
        with records.transaction(home) as db:
            queries.experiment(db, scope, run)
            prior = drafts(db, key, scope)
            added = []
            for settings, budget in zip(specs, budgets, strict=True):
                found = next((r for r in prior if r["run"] == run and r["budget"] == budget), None)
                if found:
                    added.append(found["draft"])
                    continue
                ids = dict(planning.identifiers(), draft_version=1)
                child = planning.build(home, db, settings, frozen, ids, codec.now())
                require(provenance.local(child), "PREPARATION_UNAVAILABLE", 3)
                checksum = records.save_plan(db, child)
                body = dict(
                    id=child["id"],
                    digest=checksum,
                    run=run,
                    base=queries.item(scope, "runs", run)["binding"],
                )
                added.append(receipts.save(db, key, receipts.DRAFT, body))
            all_rows = drafts(db, key, scope)
            result = dict(
                items=[all_rows[i - 1] for i in added], remaining=receipts.LIMIT - len(all_rows)
            )
            require(grants.load(home, key) == scope, "SHARE_CHANGED", 3)
            return result


def invoke(home: Path, key: str, scope: Record, name: str, args: Record) -> Record:
    require(scope.get("prepare") is True and name in TOOLS, "NOT_SHARED", 3)
    if name == "list_drafts":
        with offline.view(home) as db:
            items = drafts(db, key, scope)
            return dict(items=items, remaining=receipts.LIMIT - len(items))
    run = args["run"]
    if name in ("create_draft", "create_variants"):
        changes = args["budgets"] if name == "create_variants" else [args.get("budget", {})]
        return create(home, key, scope, run, changes)
    original, frozen = source(home, scope, run)
    settings = resources(original, args.get("budget", {}))
    inputs = workspace.job(settings, frozen["manifest"], home=home)
    if name == "preview_placement":
        return preview(home, scope, settings, inputs, args)
    return dict(
        run=run,
        budget=queries.pick(settings, *BUDGET),
        snapshot="VERIFIED",
        files=len(inputs["manifest"]["files"]),
    )
