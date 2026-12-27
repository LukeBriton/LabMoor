"""Read an existing local research ledger. Never initialize, migrate, dispatch or repair."""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..execution import layout
from ..private import Problem, local_file, require
from ..snapshot import policy
from . import audit_rows


def optional(db: sqlite3.Connection, table: str, operation: str) -> bool:
    """An unused feature can predate its table. Never hide a lost audited table."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return True
    require(
        not db.execute("SELECT 1 FROM audit WHERE operation=? LIMIT 1", (operation,)).fetchone(),
        "RESEARCH_LEDGER_MISSING",
        3,
    )
    return False


@contextmanager
def _reader(home: Path) -> Iterator[sqlite3.Connection]:
    path = local_file(home).absolute() / "execution" / "ledger.sqlite3"
    require(".." not in path.parts, "INVALID_ROOT", 3)
    try:
        policy.tree(path.parent)
        info = policy.plain(path)
    except FileNotFoundError as exc:
        raise Problem("LEDGER_MISSING", 3) from exc
    if sys.platform != "win32":
        for item in (path.parent.stat(), info):
            require(item.st_uid == os.getuid() and item.st_mode & 0o077 == 0, "UNSAFE_LEDGER", 3)
    try:
        db = sqlite3.connect(
            path.as_uri() + "?mode=ro",
            uri=True,
            isolation_level=None,
            timeout=2,
            factory=audit_rows.Reader,
        )
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            require(
                db.execute("PRAGMA user_version").fetchone() == (layout.VERSION,)
                and db.execute("PRAGMA query_only").fetchone() == (1,),
                "LEDGER_VERSION",
                5,
            )
            layout.definitions(db)
            yield db
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise Problem("LEDGER_UNAVAILABLE", 5) from exc


@contextmanager
def calls(home: Path) -> Iterator[sqlite3.Connection]:
    """Approved probes and installations can predate the first experiment or dashboard."""
    with _reader(home) as db:
        require(
            db.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
                "AND name IN ('research_calls','audit')"
            ).fetchone()
            == (2,),
            "RESEARCH_LEDGER_MISSING",
            3,
        )
        yield db


@contextmanager
def view(home: Path) -> Iterator[sqlite3.Connection]:
    with _reader(home) as db:
        require(
            db.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
                "AND name IN ('research_plans','research_runs','research_segments',"
                "'research_grants','research_deployments')"
            ).fetchone()
            == (5,),
            "RESEARCH_LEDGER_MISSING",
            3,
        )
        yield db
