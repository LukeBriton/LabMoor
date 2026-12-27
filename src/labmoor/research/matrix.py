"""Operator-only review and atomic creation of a bounded set of non-dispatchable drafts."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Record, require
from . import (
    access,
    drafts,
    matrix_history,
    offline,
    planning,
    project_scope,
    provenance,
    records,
)
from . import matrix_design as design
from .exposure import Catalog


def _pending(db: sqlite3.Connection, home: Path, request: Record) -> Record:
    parent = drafts.pending(db, request["plan"], request["confirm"])
    design.checked_parent(parent, request)
    require(project_scope.associated(db, home, parent), "REVIEW_REQUIRED", 3)
    return parent


def _frozen(home: Path, parent: Record) -> Record:
    source, _ = provenance.select(home, parent["settings"], provenance.reference(parent, True))
    require(
        source["snapshot"] == parent["snapshot"] and source["origin"] == parent["origin"],
        "REVIEW_REQUIRED",
        3,
    )
    return source


def preview(home: Path, spec: Record) -> Record:
    request = design.spec(spec)
    cat = Catalog(home)
    with offline.view(home) as db:
        parent = _pending(db, home, request)
        public = design.visible(cat, parent, request)
        _frozen(home, parent)
        return design.result(request, parent, public, design.rows(parent, request), saved=False)


def save(home: Path, spec: Record, review: str) -> Record:
    request = design.spec(spec)
    codec.sha(review)
    require(review == design.identity(request), "REVIEW_REQUIRED", 3)
    with access.writer(home):
        cat = Catalog(home)
        with offline.view(home) as db:
            if matrix_history.present(db, review):
                return matrix_history.view(db, review, cat)
            parent = _pending(db, home, request)
            design.visible(cat, parent, request)
        source = _frozen(home, parent)
        with records.transaction(home) as db:
            parent = _pending(db, home, request)
            require(not matrix_history.present(db, review), "REVIEW_REQUIRED", 3)
            items = design.rows(parent, request)
            for row in items:
                extra = dict(id=review, index=row["index"], count=len(items), spec=request)
                ids = dict(planning.identifiers(), id=row["draft"], draft_version=1, matrix=extra)
                settings = dict(parent["settings"], argv=row["argv"])
                plan = planning.build(home, db, settings, source, ids, codec.now())
                require(
                    provenance.local(plan) and plan["input_identity"] == row["input"],
                    "INVALID_DRAFT",
                    5,
                )
                records.save_plan(db, plan)
            return matrix_history.view(db, review, cat)


def view(home: Path, matrix: str) -> Record:
    codec.sha(matrix)
    with offline.view(home) as db:
        require(matrix_history.present(db, matrix), "UNKNOWN_MATRIX", 3)
        return matrix_history.view(db, matrix, Catalog(home))
