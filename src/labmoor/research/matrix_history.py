"""Reconstruct a complete experiment matrix and the actual v1 plan closure chains."""

from __future__ import annotations

import sqlite3

from ..execution import codec
from ..private import Problem, Record, encode, require
from . import fences, project_scope, provenance, records
from . import matrix_design as design
from .exposure import Catalog

Closed = dict[str, str | None]


def _check(test: object) -> None:
    require(test, "MATRIX_HISTORY", 5)


def present(db: sqlite3.Connection, key: str) -> bool:
    """A missing first member alone must never make the other rows replayable."""
    keys = [design.member(key, index) for index in range(1, 17)]
    slots = ",".join("?" * len(keys))
    known = {k for (k,) in db.execute(f"SELECT id FROM research_plans WHERE id IN ({slots})", keys)}
    if known:
        _check(keys[0] in known)
        return True
    _check(
        not db.execute(
            f"SELECT 1 FROM audit WHERE subject IN ({slots}) AND operation='research-plan' LIMIT 1",
            keys,
        ).fetchone()
    )
    return False


def _plan(db: sqlite3.Connection, key: str) -> Record:
    try:
        return records.plan(db, key)
    except Problem as exc:
        if exc.code == "UNKNOWN_PLAN":
            raise Problem("MATRIX_HISTORY", 5) from exc
        raise


def _current(
    db: sqlite3.Connection,
    closed: Closed,
    used: set[str],
    start: Record,
    row: Record,
    binding: str,
) -> None:
    plan = start
    phase = "DRAFT"
    seen: set[str] = set()
    while plan["id"] in closed:
        here = plan["id"]
        _check(here not in seen and plan["run"] not in used)
        seen.add(here)
        nxt = closed[here]
        if nxt is None:
            phase = "WITHDRAWN"
            break
        successor = _plan(db, nxt)
        _check(
            successor.get("previous_plan") == here
            and "matrix" not in successor
            and successor["input_identity"] == start["input_identity"]
            and successor["snapshot"] == start["snapshot"]
            and successor["origin"] == start["origin"]
            and successor["git"] == start["git"]
            and encode(successor["settings"]) == encode(start["settings"])
            and project_scope.original(db, successor) == binding
        )
        plan = successor
        phase = "REPLANNED"
    if plan["run"] in used:
        linked, entry = records.load(db, plan["run"])
        _check(plan["id"] == linked["id"] and plan["ready"] and plan["id"] != start["id"])
        phase = entry["phase"]
        row.update(run=plan["run"], attempt=plan["attempt"])
    row.update(current=plan["id"], confirm=records.plan_digest(plan), phase=phase)


def inspect(
    db: sqlite3.Connection,
    key: str,
    closed: Closed,
    used: set[str],
    cat: Catalog | None = None,
) -> Record:
    """Verify the whole set before returning any item. Inventory never projects private settings."""
    head = _plan(db, design.member(key, 1))
    _check(design.link(head)["id"] == key)
    request = head["matrix"]["spec"]
    parent = _plan(db, request["plan"])
    design.checked_parent(parent, request)
    binding = project_scope.original(db, parent)
    _check(binding and parent["run"] not in used)
    assert binding is not None
    public = design.visible(cat, parent, request) if cat else {}
    items = design.rows(parent, request)
    prior = dict(
        source=provenance.reference(parent, True),
        project=binding,
        origin=parent["origin"],
        environment=None,
        inputs=parent["input_identity"],
        placement=None,
        files=parent["settings"]["files"],
    )
    runs: set[str] = {parent["run"]}
    attempts: set[str] = {parent["attempt"]}
    for row in items:
        child = head if row["index"] == 1 else _plan(db, row["draft"])
        codec.uuid(child["run"])
        codec.uuid(child["attempt"])
        _check(
            child["run"] not in runs
            and child["attempt"] not in attempts
            and child["run"] not in used
            and design.link(child) == dict(id=key, index=row["index"], count=len(items))
            and encode(child["matrix"]["spec"]) == encode(request)
            and encode(child.get("prior")) == encode(prior)
            and child["snapshot"] == parent["snapshot"]
            and child["origin"] == parent["origin"]
            and child["git"] == parent["git"]
            and child["input_identity"] == row["input"]
            and encode(child["settings"]) == encode(dict(parent["settings"], argv=row["argv"]))
            and encode(child["waiting_manifest"]) == encode(parent["waiting_manifest"])
            and project_scope.original(db, child) == binding
        )
        runs.add(child["run"])
        attempts.add(child["attempt"])
        _current(db, closed, used, child, row, binding)
    return design.result(request, parent, public, items, saved=True)


def view(db: sqlite3.Connection, key: str, cat: Catalog) -> Record:
    try:
        return inspect(db, key, fences.closures(db), set(fences.reservations(db)), cat)
    except (
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise Problem("MATRIX_HISTORY", 5) from exc
