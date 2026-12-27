"""Private SQLite root, exclusive service generation, durable decisions and event history."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from secrets import token_bytes
from time import sleep
from typing import cast

from ..execution import codec, ledger
from ..private import Problem, Record, digest, encode, require
from ..research import access
from ..snapshot import policy
from . import SCHEMA, grant_file, identity, schema
from .identity import OPERATOR, Root, new_id

DB = sqlite3.Connection


def connect(path: Path, *, readonly: bool = False) -> DB:
    mode = "ro" if readonly else "rw"
    db = sqlite3.connect(
        path.as_uri() + "?mode=" + mode,
        uri=True,
        timeout=3,
        isolation_level=None,
        check_same_thread=False,
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA synchronous=FULL")
    return db


def _staged_identity(stage: Path) -> tuple[tuple[int, ...], ...]:
    """Pin the new root and its files while a Windows reader may hold a handle."""
    policy.tree(stage.parent)
    directories = (stage.parent, stage, stage / "credentials", stage / "execution")
    files = (
        stage / "controller.json",
        stage / "credentials/operator.key",
        stage / "execution/ledger.sqlite3",
    )
    return (
        policy.identity(policy.plain(stage.parent.parent, directory=True))[:2],
        *(policy.identity(policy.plain(path, directory=True)) for path in directories),
        *(policy.identity(policy.plain(path)) for path in files),
    )


def _publish_initialized(stage: Path, home: Path) -> None:
    """Retry only the non-replacing Windows rename, never initialization itself."""
    require(not os.path.lexists(home), "ROOT_EXISTS", 3)
    if os.name == "nt":
        expected = _staged_identity(stage)

        def unchanged() -> None:
            require(not os.path.lexists(home), "ROOT_EXISTS", 3)
            require(_staged_identity(stage) == expected, "CONTROLLER_CHANGED", 5)

        for delay in (0.01, 0.02, 0.04, 0.08):
            try:
                stage.rename(home)
                return
            except OSError as exc:
                # ERROR_ACCESS_DENIED or ERROR_SHARING_VIOLATION on an open child.
                if getattr(exc, "winerror", None) not in (5, 32):
                    raise
            unchanged()
            sleep(delay)
            unchanged()
    stage.rename(home)


def initialize(home: Path, capacity: int = 1) -> Root:
    """Only publish a fully initialized root. Existing directories are never adopted."""
    home = identity.location(home)
    require(not os.path.lexists(home), "ROOT_EXISTS", 3)
    root = Root(home, new_id(), identity.number(capacity, 1, 4), ledger.actor())
    key = token_bytes(32)
    with tempfile.TemporaryDirectory(dir=home.parent, prefix=".lm-init-") as temp:
        stage = Path(temp) / "controller"
        stage.mkdir(mode=0o700)
        policy.publish(stage / "controller.json", encode(root.config()))
        policy.publish(policy.folder(stage, "credentials") / "operator.key", key)
        path = policy.folder(stage, "execution") / "ledger.sqlite3"
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        with closing(connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for sql in schema.DDL.values():
                db.execute(sql)
            db.execute(f"PRAGMA user_version={SCHEMA}")
            db.execute(
                "INSERT INTO controller VALUES(1,?,?,'RUNNING',NULL,NULL,NULL)",
                (digest(root.config()), policy.hash_bytes(key)),
            )
            event(db, OPERATOR, "SERVICE", state="INITIALIZED", subject=root.id)
        policy.durable(path.parent)
        policy.durable(stage)
        _publish_initialized(stage, home)
        policy.durable(home.parent)
    return root


def event(
    db: DB,
    actor: str,
    kind: str,
    *,
    project: str | None = None,
    task: str | None = None,
    state: str | None = None,
    subject: str | None = None,
    evidence: str | None = None,
    at: str | None = None,
) -> int:
    last = db.execute("SELECT seq,stamp FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    seq, previous = (last[0] + 1, last[1]) if last else (1, "")
    values = (seq, at or codec.now(), actor, kind, project, task, state, subject, evidence)
    db.execute(
        "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?)",
        (*values, digest([previous, *values])),
    )
    return int(seq)


def check(db: DB, root: Root) -> sqlite3.Row:
    schema.check(db, root.schema)
    row = db.execute("SELECT * FROM controller").fetchone()
    require(
        row is not None
        and row["identity"] == digest(root.config())
        and row["owner_key"] == policy.hash_bytes(root.key(OPERATOR)),
        "CONTROLLER_CHANGED",
        3,
    )
    return cast(sqlite3.Row, row)


def mode(db: DB) -> str:
    return str(db.execute("SELECT mode FROM controller").fetchone()[0])


def verify_events(db: DB) -> int:
    previous = ""
    seq = 0
    for row in db.execute("SELECT * FROM events ORDER BY seq"):
        seq += 1
        require(row[0] == seq and row[-1] == digest([previous, *row[:-1]]), "EVENT_CHANGED", 5)
        previous = row[-1]
    require(seq, "EVENT_CHANGED", 5)
    return seq


def integrity(db: DB) -> int:
    require(
        db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        and db.execute("PRAGMA foreign_key_check").fetchone() is None,
        "LEDGER_DAMAGED",
        5,
    )
    return verify_events(db)


def verify(db: DB, version: int = SCHEMA) -> int:
    """Run on one consistent snapshot before writing, exporting or trusting a restore."""
    from . import audit

    try:
        schema.check(db, version)
        count = integrity(db)
        audit.check(db, version)
        return count
    except (
        KeyError,
        TypeError,
        IndexError,
        ValueError,
        RecursionError,
        OverflowError,
        AttributeError,
    ):
        raise Problem("LEDGER_DAMAGED", 5) from None


class Store:
    """One connection per service process, serialized for CLI, workbench and workers."""

    def __init__(self, root: Root, db: DB, instance: str) -> None:
        from .. import operator_limits

        self.root = root
        self.limits = operator_limits.current(root.home, cpu=True)
        self.workers = self.limits["workers"] or root.capacity
        self.db = db
        self.instance = instance
        self.lock = threading.RLock()
        # Serialize full-file analysis without retaining the ledger lock during numeric work.
        self.analysis_lock = threading.Lock()
        self.stopping = threading.Event()
        self.ready = threading.Condition(self.lock)
        self.failed = threading.Event()
        self.file_id = policy.identity(policy.plain(root.db))[:2]
        self._pending: list[grant_file.Pending] | None = None

    def stage_key(self, db: DB, actor: str, secret: bytes) -> None:
        if db is not self.db or not db.in_transaction or self._pending is None:
            raise Problem("TRANSACTION_REQUIRED", 5)
        self._pending.append(grant_file.Pending(self.root, actor, secret))

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[DB]:
        with self.lock:
            db = self.db
            require(
                policy.identity(policy.plain(self.root.db))[:2] == self.file_id,
                "CONTROLLER_CHANGED",
                3,
            )
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            self._pending = [] if write else None
            try:
                # A live writer must never interpret a missing binding table as a legacy root.
                schema.check(db)
                row = db.execute("SELECT instance FROM controller").fetchone()
                require(row is not None and row[0] == self.instance, "STALE_INSTANCE", 3)
                yield db
                for pending in self._pending or ():
                    pending.publish(db)
                db.commit()
            except BaseException:
                db.rollback()
                for pending in self._pending or ():
                    pending.rolled_back(db, self.file_id)
                raise
            finally:
                self._pending = None

    def shutdown(self, *, failed: bool = False) -> None:
        if failed:
            self.failed.set()
        self.stopping.set()
        with self.ready:
            self.ready.notify_all()


def mark_interrupted(db: DB) -> None:
    active = db.execute(
        "SELECT id,project FROM tasks WHERE state IN ('RUNNING','CANCEL_REQUESTED')"
    )
    for row in active.fetchall():
        db.execute(
            "UPDATE tasks SET state='INTERRUPTED',reason='SERVICE_INTERRUPTED',updated=? "
            "WHERE id=?",
            (codec.now(), row["id"]),
        )
        event(db, "worker", "TASK", project=row["project"], task=row["id"], state="INTERRUPTED")


def review(db: DB, root: Root) -> str:
    """Bind a human review to one verified snapshot, including intervening service cycles."""
    head = db.execute("SELECT seq,stamp FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    require(head is not None, "EVENT_CHANGED", 5)
    row = db.execute("SELECT instance,mode,started,stopped FROM controller").fetchone()
    return digest(["local-control-1", root.config(), list(row), list(head)])


@contextmanager
def authority(root: Root, *, expected: str | None = None) -> Iterator[Store]:
    """Only the service writes the ledger. Never reissue a claimed attempt."""
    require(root.schema == SCHEMA, "INCOMPATIBLE", 3)
    with (
        access.local_lock(root.home, "writer"),
        access.local_lock(root.home, "workbench"),
        closing(connect(root.db)) as db,
    ):
        instance = new_id()
        service = Store(root, db, instance)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                row = check(db, root)
                verify(db, root.schema)
                if expected is not None:
                    require(expected == review(db, root), "REVIEW_REQUIRED", 3)
                if row["instance"]:
                    event(db, "worker", "SERVICE", state="UNCLEAN_EXIT", subject=row["instance"])
                mark_interrupted(db)
                db.execute(
                    "UPDATE controller SET instance=?,started=?,stopped=NULL",
                    (instance, codec.now()),
                )
                event(db, OPERATOR, "SERVICE", state=mode(db), subject=instance)
        except BaseException:
            service.shutdown(failed=True)
            raise
        try:
            yield service
        finally:
            service.shutdown()
            if not service.failed.is_set() and db.in_transaction is False:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if (
                        schema.matches(db)
                        and db.execute(
                            "UPDATE controller SET instance=NULL,stopped=? WHERE instance=?",
                            (codec.now(), instance),
                        ).rowcount
                    ):
                        event(db, OPERATOR, "SERVICE", state="STOPPED", subject=instance)


def offline(root: Root, *, reviewed: bool = False) -> Record:
    """Inspect without attempting to acquire, renew or break a service lock."""
    with closing(connect(root.db, readonly=True)) as db:
        db.execute("BEGIN")
        row = check(db, root)
        count = verify(db, root.schema)
        result: Record = dict(
            controller=root.id,
            schema=root.schema,
            events=count,
            mode=row["mode"],
            last_started=row["started"],
            last_stopped=row["stopped"],
            service="UNCONFIRMED" if row["instance"] else "STOPPED",
            counts=dict(db.execute("SELECT state,count(*) FROM tasks GROUP BY state")),
        )
        if reviewed:
            result["review"] = review(db, root)
        return result
