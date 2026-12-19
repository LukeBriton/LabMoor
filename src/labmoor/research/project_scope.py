"""Reconstruct project registration identity from audited plans, independent of file contents."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from ..private import Problem, Record, digest
from ..snapshot import policy
from . import workspace

_REGISTRATION = "SELECT actor,outcome FROM audit WHERE subject=? AND operation='research-projects' "
_LATEST = "ORDER BY rowid DESC LIMIT 1"


def original(db: sqlite3.Connection, plan: Record) -> str | None:
    """The caller has already checked the plan and its unique audit row."""
    # A registration and a plan can share a timestamp. Keep their commit order.
    row = db.execute(
        _REGISTRATION
        + "AND rowid < (SELECT rowid FROM audit WHERE subject=? AND operation='research-plan') "
        + _LATEST,
        (plan["settings"]["project"], plan["id"]),
    ).fetchone()
    if not row or row[0] != plan["operator"] or not isinstance(row[1], str):
        return None
    if not re.fullmatch("[0-9a-f]{64}", row[1]):
        return None
    return row[1]


def current(db: sqlite3.Connection, name: str, operator: str, binding: str) -> bool:
    row = db.execute(_REGISTRATION + _LATEST, (name,)).fetchone()
    return bool(row == (operator, binding))


def associated(db: sqlite3.Connection, home: Path, plan: Record) -> str | None:
    """Never let a new association with the same name inherit a Run's permissions."""
    binding = original(db, plan)
    name = plan["settings"]["project"]
    if not binding or not current(db, name, plan["operator"], binding):
        return None
    try:
        policy.tree(home.absolute() / "research" / "projects")
        project = workspace.stored(home, "projects", name)
        return binding if digest(project) == binding else None
    except (Problem, OSError, KeyError, TypeError, ValueError):
        return None
