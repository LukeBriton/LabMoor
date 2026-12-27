"""Offline local-CPU history transfer. No remote connections or restored authority."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import BinaryIO

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..research import access
from ..snapshot import policy
from . import (
    API,
    RACE_SCHEMA,
    READABLE,
    REPORT_SCHEMA,
    SCHEMA,
    SERIES_SCHEMA,
    TARGET,
    TEMPLATE_SCHEMA,
    grid_history,
    identity,
    schema,
    store,
)
from .identity import OPERATOR, Root

FORMAT = "local-backup-1"
LIMIT = 128 * 1024**2
HEADER = 16 * 1024
BLOCK = 1024**2
REDACTED = "0" * 64
EXCLUSIONS = (
    "credentials",
    "credential_fingerprints",
    "pairings",
    "runtime",
    "locks",
    "request_cache",
    "original_paths",
    "system_configuration",
)
BUSY = "CONTROLLER_BUSY"


@contextmanager
def _errors() -> Iterator[None]:
    """Never surface paths, malformed rows or untrusted SQLite diagnostics."""
    try:
        yield
    except OSError:
        raise Problem("BACKUP_IO", 5) from None
    except (
        sqlite3.Error,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RecursionError,
    ):
        raise Problem("BACKUP_INVALID", 5) from None


def _private_path(path: Path) -> Path:
    path = identity.location(path)
    if os.name == "nt":
        require(
            all(
                ":" not in p
                and p.rstrip(". ") == p
                and not policy.RESERVED.fullmatch(p.split(".")[0].rstrip())
                for p in path.parts[1:]
            ),
            "UNSAFE_PATH",
            3,
        )
    identity.private(path.parent, directory=True)
    # A child of an installation or controller is not a separate storage location.
    for parent in path.parents:
        execution = parent / "execution"
        if os.path.lexists(execution):
            policy.plain(execution, directory=True)
            require(not os.path.lexists(execution / "ledger.sqlite3"), "BACKUP_OVERLAP", 3)
        require(
            not os.path.lexists(parent / "controller.json")
            and not os.path.lexists(parent / "controller.local.json"),
            "BACKUP_OVERLAP",
            3,
        )
    return path


def _fresh(path: Path, *, root: bool) -> Path:
    path = _private_path(path)
    require(not os.path.lexists(path), "ROOT_EXISTS" if root else "BACKUP_EXISTS", 3)
    return path


def _pin(value: str) -> None:
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value), "BACKUP_DIGEST", 5)


def _file(path: Path) -> BinaryIO:
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")


def _identity(controller: str, capacity: int, version: int, at: str, build: str) -> Record:
    codec.timestamp(at)
    _pin(build)
    require(type(version) is int and version in READABLE, "INCOMPATIBLE", 3)
    return dict(
        format=FORMAT,
        complete=True,
        api=API,
        target=TARGET,
        scope="local-cpu-history",
        exclusions=list(EXCLUSIONS),
        at=at,
        exporter_build=build,
        schema=version,
        controller=identity.identifier(controller),
        capacity=identity.number(capacity, 1, 4),
    )


def _statistics(db: store.DB) -> Record:
    counts = {
        name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        for name in ("projects", "plans", "tasks", "points", "events", "grants")
    }
    counts.update(
        queued=db.execute("SELECT count(*) FROM tasks WHERE state='QUEUED'").fetchone()[0],
        approved=db.execute("SELECT count(*) FROM plans WHERE state='APPROVED'").fetchone()[0],
        consumed=db.execute("SELECT count(*) FROM plans WHERE state='CONSUMED'").fetchone()[0],
        shared=db.execute("SELECT count(*) FROM grants WHERE revoked IS NULL").fetchone()[0],
        reports=(
            db.execute("SELECT count(*) FROM reports").fetchone()[0]
            if db.execute("PRAGMA user_version").fetchone()[0] >= REPORT_SCHEMA
            else 0
        ),
    )
    if db.execute("PRAGMA user_version").fetchone()[0] >= SERIES_SCHEMA:
        from . import series

        size = series.budget(db)
        states = dict(db.execute("SELECT state,count(*) FROM measurements GROUP BY state"))
        counts.update(
            series=size["count"],
            series_bytes=size["used"],
            series_reserved=size["reserved"],
            series_queued=states.get("QUEUED", 0),
            series_ready=states.get("READY", 0),
            series_paused=states.get("PAUSED", 0),
        )
    if db.execute("PRAGMA user_version").fetchone()[0] >= TEMPLATE_SCHEMA:
        counts.update(grid_history.counts(db))
    if db.execute("PRAGMA user_version").fetchone()[0] >= RACE_SCHEMA:
        from . import race_history

        counts.update(race_history.counts(db))
    return counts


def _stopped(db: store.DB, version: int) -> None:
    schema.check(db, version)
    row = db.execute("SELECT * FROM controller").fetchone()
    require(row is not None and row["instance"] is None, BUSY, 3)
    last = db.execute("SELECT state FROM events WHERE kind='SERVICE' ORDER BY seq DESC LIMIT 1")
    service = last.fetchone()
    if row["started"] is None:
        require(
            row["stopped"] is None and service and service[0] in ("INITIALIZED", "RESTORED"),
            BUSY,
            3,
        )
    else:
        require(row["stopped"] and service and service[0] == "STOPPED", BUSY, 3)
        codec.timestamp(row["started"])
        codec.timestamp(row["stopped"])
    require(
        not db.execute(
            "SELECT 1 FROM tasks WHERE state IN ('RUNNING','CANCEL_REQUESTED')"
        ).fetchone(),
        BUSY,
        3,
    )
    require(db.execute("PRAGMA integrity_check(1)").fetchone()[0] == "ok", "LEDGER_DAMAGED", 5)
    store.verify(db, version)


def _snapshot(src: store.DB, path: Path, meta: Record) -> None:
    """Rebuild only known logical rows, never old free pages, keys or file bindings."""
    with _file(path):
        pass
    with closing(store.connect(path)) as dst, dst:
        pages = LIMIT // dst.execute("PRAGMA page_size").fetchone()[0]
        dst.execute(f"PRAGMA max_page_count={pages}")
        dst.execute("BEGIN IMMEDIATE")
        dst.execute("PRAGMA defer_foreign_keys=ON")
        dst.execute(f"PRAGMA user_version={meta['schema']}")
        for sql in schema.layout(meta["schema"]).values():
            dst.execute(sql)
        for table in schema.tables(meta["schema"]):
            if table == "requests":
                continue
            if table == "controller":
                row = src.execute("SELECT * FROM controller").fetchone()
                dst.execute(
                    "INSERT INTO controller VALUES(1,?,?,?,NULL,?,?)",
                    (digest(meta), REDACTED, row["mode"], row["started"], row["stopped"]),
                )
                continue
            query = f"SELECT * FROM {table} ORDER BY rowid"
            if table == "grants":
                query = (
                    "SELECT id,project,role,expires,revoked,'" + REDACTED + "' "
                    "FROM grants ORDER BY rowid"
                )
            rows = src.execute(query)
            columns = ",".join("?" for _ in rows.description)
            dst.executemany(f"INSERT INTO {table} VALUES({columns})", rows)
        require(
            dst.execute("PRAGMA page_count").fetchone()[0]
            * dst.execute("PRAGMA page_size").fetchone()[0]
            <= LIMIT,
            "BACKUP_LIMIT",
            5,
        )


def _pack(db: Path, file: Path, meta: Record, counts: Record) -> str:
    size = policy.plain(db).st_size
    require(0 < size <= LIMIT, "BACKUP_LIMIT", 5)
    with db.open("rb") as src:
        stamp = hashlib.file_digest(src, "sha256").hexdigest()
        src.seek(0)
        manifest = dict(
            source=meta,
            ledger=dict(bytes=size, sha256=stamp),
            counts=counts,
        )
        header = encode(manifest) + b"\n"
        require(len(header) <= HEADER, "BACKUP_LIMIT", 5)
        checksum = hashlib.sha256(header)
        with _file(file) as out:
            out.write(header)
            while chunk := src.read(BLOCK):
                out.write(chunk)
                checksum.update(chunk)
            out.flush()
            os.fsync(out.fileno())
    return checksum.hexdigest()


def _unpack(file: Path, sha256: str, path: Path) -> Record:
    """One bounded pass into private staging. Check the independent pin before parsing."""
    _pin(sha256)
    file = _private_path(file)
    identity.private(file)
    before = policy.plain(file)
    require(0 < before.st_size <= LIMIT + HEADER, "BACKUP_LIMIT", 5)
    with file.open("rb") as src, _file(path) as dst:
        require(os.path.samestat(before, os.fstat(src.fileno())), "INPUT_CHANGED", 5)
        header = src.readline(HEADER + 1)
        require(header.endswith(b"\n") and len(header) <= HEADER, "BACKUP_FORMAT", 5)
        checksum = hashlib.sha256(header)
        body = hashlib.sha256()
        size = 0
        while chunk := src.read(BLOCK):
            size += len(chunk)
            require(size <= LIMIT, "BACKUP_LIMIT", 5)
            checksum.update(chunk)
            body.update(chunk)
            dst.write(chunk)
    require(
        size + len(header) == before.st_size
        and policy.identity(before) == policy.identity(policy.plain(file)),
        "INPUT_CHANGED",
        5,
    )
    require(checksum.hexdigest() == sha256, "BACKUP_DIGEST", 5)
    manifest = decode(header, "BACKUP_FORMAT")
    source = manifest["source"]
    meta = _identity(
        source["controller"],
        source["capacity"],
        source["schema"],
        source["at"],
        source["exporter_build"],
    )
    require(
        header
        == encode(
            dict(
                source=meta,
                ledger=dict(bytes=size, sha256=body.hexdigest()),
                counts=manifest["counts"],
            )
        )
        + b"\n",
        "BACKUP_FORMAT",
        5,
    )
    return manifest


@contextmanager
def _checked(file: Path, sha256: str) -> Iterator[tuple[store.DB, Record]]:
    with tempfile.TemporaryDirectory(prefix=".lm-check-") as temp:
        path = Path(temp) / "copy.sqlite3"
        manifest = _unpack(file, sha256, path)
        source = manifest["source"]
        with closing(store.connect(path, readonly=True)) as db:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4 * BLOCK)
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            _stopped(db, source["schema"])
            row = db.execute("SELECT identity,owner_key FROM controller").fetchone()
            require(
                tuple(row) == (digest(source), REDACTED)
                and not db.execute("SELECT 1 FROM requests").fetchone()
                and not db.execute(
                    "SELECT 1 FROM grants WHERE fingerprint<>?", (REDACTED,)
                ).fetchone()
                and db.execute("PRAGMA page_count").fetchone()[0]
                * db.execute("PRAGMA page_size").fetchone()[0]
                == manifest["ledger"]["bytes"]
                and encode(_statistics(db)) == encode(manifest["counts"]),
                "BACKUP_FORMAT",
                5,
            )
            yield db, manifest


def _summary(manifest: Record, sha256: str) -> Record:
    meta = manifest["source"]
    return dict(
        format=FORMAT,
        verified=True,
        sha256=sha256,
        controller_tag=meta["controller"][:16],
        schema=meta["schema"],
        capacity=meta["capacity"],
        at=meta["at"],
        counts=manifest["counts"],
        ledger_bytes=manifest["ledger"]["bytes"],
        exclusions=list(EXCLUSIONS),
    )


def verify(file: Path, sha256: str) -> Record:
    """Validate an archive independently. The expected SHA-256 comes from a trusted channel."""
    with _errors(), _checked(file, sha256) as (_, manifest):
        return _summary(manifest, sha256)


def _closed(root: Root) -> tuple[int, ...]:
    require(
        not os.path.lexists(root.home / "runtime.json")
        and not any(os.path.lexists(str(root.db) + s) for s in ("-journal", "-wal", "-shm")),
        BUSY,
        3,
    )
    require(identity.load(root.home, accept_previous=True) == root, "CONTROLLER_CHANGED", 5)
    info = policy.plain(root.db)
    require(0 < info.st_size <= LIMIT, "BACKUP_LIMIT", 5)
    return policy.identity(info)


def _source(db: store.DB, root: Root) -> Record:
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4 * BLOCK)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    store.check(db, root)
    _stopped(db, root.schema)
    active = db.execute("SELECT id,fingerprint FROM grants WHERE revoked IS NULL")
    for key, stamp in active:
        require(policy.hash_bytes(root.key(key)) == stamp, "GRANT_DENIED", 5)
    return _statistics(db)


def _ticket(db: store.DB, root: Root, counts: Record) -> str:
    return digest(["local-export-1", store.review(db, root), counts])


def inspect(home: Path) -> Record:
    """Read-only backup preflight. Never open a lock file or request a running service."""
    with _errors():
        root = identity.load(home, accept_previous=True)
        before = _closed(root)
        with closing(store.connect(root.db, readonly=True)) as db:
            counts = _source(db, root)
            ticket = _ticket(db, root, counts)
            require(before == _closed(root), "CONTROLLER_CHANGED", 5)
        return dict(
            controller_tag=root.id[:16],
            schema=root.schema,
            capacity=root.capacity,
            counts=counts,
            ticket=ticket,
        )


def export(home: Path, output: Path, *, expected: str | None = None) -> Record:
    """Export a stopped controller. No discovery, service requests or automatic stop."""
    with _errors():
        root = identity.load(home, accept_previous=True)
        output = _fresh(output, root=False)
        with (
            access.writer(root.home),
            tempfile.TemporaryDirectory(prefix=".lm-export-", dir=output.parent) as temp,
        ):
            before = _closed(root)
            copy, package = Path(temp) / "copy.sqlite3", Path(temp) / "history"
            meta = _identity(root.id, root.capacity, root.schema, codec.now(), identity.build())
            with closing(store.connect(root.db, readonly=True)) as db:
                counts = _source(db, root)
                if expected is not None:
                    require(expected == _ticket(db, root, counts), "REVIEW_REQUIRED", 3)
                _snapshot(db, copy, meta)
            checksum = _pack(copy, package, meta, counts)
            summary = verify(package, checksum)
            require(before == _closed(root), "CONTROLLER_CHANGED", 5)
            _fresh(output, root=False)
            if os.name == "nt":
                package.rename(output)
            else:
                os.link(package, output)
                package.unlink()
            policy.durable(output.parent)
            return summary


def _retire(db: store.DB, source: Record, sha256: str) -> None:
    """Preserve decisions as history. Old approvals, delegates and queued work cannot run."""
    from . import permits, racing, series_store

    now = codec.now()
    approvals = db.execute("SELECT id,project,digest FROM plans WHERE state='APPROVED'")
    for key, project, stamp in approvals.fetchall():
        db.execute("UPDATE plans SET state='DRAFT',expires=NULL WHERE id=?", (key,))
        store.event(
            db,
            OPERATOR,
            "APPROVAL_RESET",
            project=project,
            subject=key,
            state="DRAFT",
            evidence=stamp,
        )
    delegates = db.execute("SELECT * FROM grants WHERE revoked IS NULL")
    watches: permits.WatchCache = {}
    for row in delegates.fetchall():
        key = row["id"]
        grant = permits.issued(db, dict(row), watch_cache=watches)
        db.execute("UPDATE grants SET revoked=? WHERE id=?", (now, key))
        store.event(
            db,
            OPERATOR,
            "REVOKED",
            project=row["project"],
            subject=key,
            evidence=digest(dict(grant, revoked=now)),
            at=now,
        )
    pending = db.execute("SELECT id,project FROM tasks WHERE state='QUEUED'")
    reason = "RESTORED_REVIEW_REQUIRED"
    for key, project in pending.fetchall():
        db.execute(
            "UPDATE tasks SET state='BLOCKED',reason=?,updated=? WHERE id=?", (reason, now, key)
        )
        store.event(
            db, OPERATOR, "TASK", task=key, project=project, state="BLOCKED", evidence=reason
        )
    series_store.retire(db)
    racing.retire(db)
    store.event(
        db, OPERATOR, "SERVICE", state="RESTORED", subject=source["controller"], evidence=sha256
    )
    stats = _statistics(db)
    require(not any(stats[k] for k in ("queued", "approved", "shared")), "RESTORE_FAILED", 5)


def _publish(stage: Root, target: Root) -> None:
    # mkdir reserves the name without replacing even an empty directory on POSIX.
    # A power loss before publication leaves an inert, occupied path. Retry elsewhere.
    home = _fresh(target.home, root=True)
    home.mkdir(mode=0o700)
    for folder in ("execution", "credentials"):
        (stage.home / folder).rename(home / folder)
    policy.durable(home)
    policy.publish(home / "controller.json", encode(target.config()))
    policy.durable(home.parent)


def restore(home: Path, file: Path, sha256: str, *, dry_run: bool) -> Record:
    """Rebuild in a private staging directory, upgrading there even in a rehearsal."""
    require(type(dry_run) is bool, "INVALID_REQUEST")
    with _errors(), _checked(file, sha256) as (src, manifest):
        home = _fresh(home, root=True)
        source = manifest["source"]
        version = source["schema"]
        with tempfile.TemporaryDirectory(prefix=".lm-restore-", dir=home.parent) as temp:
            stage = store.initialize(Path(temp) / "stage", source["capacity"])
            target = replace(stage, home=home)
            require(target.id != source["controller"], "RESTORE_FAILED", 5)
            copy = Path(temp) / "copy.sqlite3"
            _snapshot(src, copy, source)
            os.replace(copy, stage.db)
            with closing(store.connect(stage.db)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                schema.upgrade(db, version)
                db.execute(
                    "UPDATE controller SET identity=?, owner_key=?, mode='PAUSED', "
                    "instance=NULL, started=NULL, stopped=NULL",
                    (digest(stage.config()), policy.hash_bytes(stage.key(OPERATOR))),
                )
                _retire(db, source, sha256)
                store.check(db, stage)
                _stopped(db, SCHEMA)
                counts = _statistics(db)
                db.execute("UPDATE controller SET identity=?", (digest(target.config()),))
            policy.durable(stage.db.parent)
            if not dry_run:
                _publish(stage, target)
            return dict(
                format=FORMAT,
                sha256=sha256,
                dry_run=dry_run,
                restored=not dry_run,
                source_schema=version,
                source_controller_tag=source["controller"][:16],
                controller_tag=None if dry_run else target.id[:16],
                controller=None if dry_run else target.id,
                schema=SCHEMA,
                capacity=target.capacity,
                mode="PAUSED",
                service="STOPPED",
                counts=counts,
                blocked=manifest["counts"]["queued"],
                reset_approvals=manifest["counts"]["approved"],
                revoked=manifest["counts"]["shared"],
                retired_races=manifest["counts"].get("active_races", 0),
                exclusions=list(EXCLUSIONS),
            )
