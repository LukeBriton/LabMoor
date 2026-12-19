"""Identify the original private controller without opening a writable transaction."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from ..execution import ledger
from ..private import Record, digest, local_file, require
from ..snapshot import policy
from . import access, offline

# Baseline shared by the original pilot and fresh research init. Optional feature
# tables have their own validators and are not created as part of preflight.
CORE = {
    "plans": "id digest source body",
    "runs": "id attempt plan approval submission state",
    "queue_plans": "id digest body",
    "queue_runs": "id plan digest body",
    "queue_order": "plan at sample",
    "queue_history": "id attempt plan approval submission state",
    "research_observations": "host kind id at binding digest body error",
    "research_plan_closures": "plan successor digest body",
    "audit": "at actor subject operation outcome",
    "research_grants": "id digest body revoked",
    "research_calls": "id host grant_id intent outcome received finished",
    "research_deployments": "id host state digest body",
    "research_plans": "id run digest body",
    "research_runs": "id attempt plan digest body",
    "research_segments": "run name start identity digest body",
}


def identity(home: Path) -> str:
    root = local_file(home).absolute()
    require(".." not in root.parts and root.parent != root, "INVALID_ROOT", 3)
    folder = root / "execution"
    policy.tree(folder)
    info = (root.lstat(), folder.lstat(), policy.plain(folder / "ledger.sqlite3"))
    require(all(item.st_ino for item in info), "CONTROLLER_IDENTITY_UNKNOWN", 3)
    return digest(
        dict(
            version=1,
            actor=ledger.actor(),
            location=os.path.normcase(str(root)),
            objects=[(item.st_dev, item.st_ino) for item in info],
        )
    )


def standalone(home: Path) -> Path:
    """Reject WAL before SQLite can create a shared-memory file on a read-only open."""
    path = local_file(home).absolute() / "execution" / "ledger.sqlite3"
    policy.tree(path.parent)
    info = policy.plain(path)
    for suffix in ("-journal", "-shm", "-wal"):
        require(not os.path.lexists(str(path) + suffix), "LEDGER_SIDECAR", 3)
    with path.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "INPUT_CHANGED", 5)
        header = stream.read(20)
    require(header[:16] == b"SQLite format 3\0" and header[18:] == b"\1\1", "LEDGER_FORMAT", 3)
    return path


def inspect(db: sqlite3.Connection) -> Record:
    require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",), "LEDGER_FORMAT", 3)
    require(db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",), "UNSAFE_LEDGER", 3)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    require(CORE.keys() <= tables, "LEDGER_SCHEMA", 3)
    for table, columns in CORE.items():
        actual = [r[1] for r in db.execute("SELECT * FROM pragma_table_info(?)", (table,))]
        require(actual == columns.split(), "LEDGER_SCHEMA", 3)
    require(
        not db.execute(
            "SELECT 1 FROM audit WHERE actor IS NOT ? LIMIT 1", (ledger.actor(),)
        ).fetchone(),
        "CONTROLLER_OWNER_CHANGED",
        3,
    )
    return dict(
        schema=1,
        runs=db.execute("SELECT count(*) FROM research_runs").fetchone()[0],
        deployments=db.execute("SELECT count(*) FROM research_deployments").fetchone()[0],
    )


def summary(home: Path) -> Record:
    facts = review(home)
    return dict(
        controller_tag=facts.pop("controller")[:16], **facts, migration=False, network=False
    )


@contextmanager
def closed(root: Path, *, reserve: bool) -> Iterator[None]:
    # Preflight never creates a lock file on an unopened controller. Writers and
    # server startup independently acquire their own exclusive locks.
    policy.tree(local_file(root))
    with ExitStack() as stack:
        folder = root / "research"
        if os.path.lexists(folder):
            policy.plain(folder, directory=True)
        for kind in ("workbench", "writer"):
            if reserve or os.path.lexists(folder / (kind + ".lock")):
                stack.enter_context(access.local_lock(root, kind))
        standalone(root)
        yield


def review(home: Path) -> Record:
    root = local_file(home).absolute()
    key = identity(root)
    with closed(root, reserve=False):
        with offline.view(root) as db:
            facts = inspect(db)
            require(identity(root) == key, "CONTROLLER_CHANGED", 3)
            return dict(controller=key, **facts)
