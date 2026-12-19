"""Bounded file publication after a full SQLite cursor and receipt check."""

from __future__ import annotations

import os
import sqlite3
import stat
import tempfile
from pathlib import Path

from ..private import Problem, Record, require
from ..snapshot import policy
from . import segments


def compare(
    db: sqlite3.Connection,
    entry: Record,
    name: str,
    path: Path,
    size: int,
    *,
    expected: os.stat_result | None = None,
) -> None:
    reason = "CONFLICT" if expected is None else "OUTPUT_CHANGED"
    policy.tree(path.parent)
    before = policy.plain(path)
    require(
        before.st_size == size and (expected is None or os.path.samestat(before, expected)),
        reason,
        5,
    )
    with path.open("rb") as stream:

        def match(chunk: bytes) -> None:
            require(stream.read(len(chunk)) == chunk, reason, 5)

        require(os.path.samestat(os.fstat(stream.fileno()), before), reason, 5)
        segments.inspect(db, entry, name, stop=0, consume=match)
        require(
            not stream.read(1)
            and policy.identity(before)[:4] == policy.identity(os.fstat(stream.fileno()))[:4]
            and policy.identity(before) == policy.identity(policy.plain(path)),
            reason,
            5,
        )


def retire(temp: Path, owner: os.stat_result, dest: Path, linked: bool) -> None:
    """Only remove the original temporary name, never an unknown replacement."""
    try:
        policy.tree(temp.parent)
        current = temp.lstat()
        if (
            not stat.S_ISREG(current.st_mode)
            or not os.path.samestat(owner, current)
            or current.st_size != owner.st_size
        ):
            return
        if linked:
            if current.st_nlink != 2 or not os.path.samestat(current, dest.lstat()):
                return
        elif current.st_nlink != 1:
            return
        temp.unlink()
    except (OSError, Problem):
        # A retained link also prevents the final single-link verification.
        return


def publish(db: sqlite3.Connection, entry: Record, name: str, dest: Path, size: int) -> None:
    """Caller retains the same transaction throughout verification and publication."""
    policy.tree(dest.parent)
    if os.path.lexists(dest):
        compare(db, entry, name, dest, size)
        return
    stream = tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".export-", delete=False)
    temp = Path(stream.name)
    owner = os.fstat(stream.fileno())
    linked = False
    moved = False
    try:
        with stream:

            def write(chunk: bytes) -> None:
                require(stream.write(chunk) == len(chunk), "LOCAL_IO", 5)

            try:
                segments.inspect(db, entry, name, stop=0, consume=write)
                stream.flush()
                os.fsync(stream.fileno())
            finally:
                owner = os.fstat(stream.fileno())
            require(owner.st_size == size, "OUTPUT_CHANGED", 5)
        compare(db, entry, name, temp, size, expected=owner)
        if os.name == "nt":
            temp.rename(dest)
            moved = True
        else:
            os.link(temp, dest, follow_symlinks=False)
            linked = True
    except FileExistsError as exc:
        raise Problem("CONFLICT", 5) from exc
    finally:
        if not moved:
            retire(temp, owner, dest, linked)
    policy.durable(dest.parent)
    compare(db, entry, name, dest, size, expected=owner)
