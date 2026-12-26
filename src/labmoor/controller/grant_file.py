"""One locally generated credential, published only at the end of a grant transaction."""

from __future__ import annotations

import os
from pathlib import Path
from sqlite3 import Connection

from ..private import Problem, require
from ..snapshot import policy
from . import identity


class Pending:
    def __init__(self, root: identity.Root, actor: str, secret: bytes):
        self._root = root
        self._actor = identity.identifier(actor)
        self._secret = secret
        self._file: tuple[int, ...] | None = None
        self._written = 0

    def _path(self) -> Path:
        path = self._root.credential(self._actor)
        policy.tree(path.parent)
        identity.private(path.parent, directory=True)
        return path

    def publish(self, db: Connection) -> None:
        """Require both the GRANT decision and private, exclusive new storage."""
        row = db.execute(
            "SELECT g.fingerprint FROM grants g JOIN events e ON e.subject=g.id "
            "WHERE g.id=? AND e.kind='GRANT' AND g.revoked IS NULL",
            (self._actor,),
        ).fetchone()
        require(
            db.in_transaction and row and row[0] == policy.hash_bytes(self._secret),
            "GRANT_DENIED",
            5,
        )
        path = self._path()
        try:
            fd = os.open(
                path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
            )
        except FileExistsError:
            raise Problem("CONFLICT", 5) from None
        try:
            self._file = policy.identity(os.fstat(fd))[:2]
            self._written = os.write(fd, self._secret)
            require(self._written == len(self._secret), "GRANT_WRITE_INCOMPLETE", 5)
            os.fsync(fd)
        finally:
            os.close(fd)
        policy.durable(path.parent)
        require(self._root.key(self._actor) == self._secret, "GRANT_DENIED", 5)

    def rolled_back(self, db: Connection, database: tuple[int, ...]) -> None:
        """Do not remove a key after a lost commit acknowledgement or file replacement."""
        if self._file is None:
            return
        code = "GRANT_ROLLBACK_UNCONFIRMED"
        try:
            require(
                not db.in_transaction
                and policy.identity(policy.plain(self._root.db))[:2] == database,
                code,
                5,
            )
            if db.execute("SELECT 1 FROM grants WHERE id=?", (self._actor,)).fetchone():
                return
            path = self._path()
            require(
                policy.identity(policy.plain(path))[:2] == self._file
                and policy.stable(path, 32) == self._secret[: self._written]
                and policy.identity(policy.plain(path))[:2] == self._file,
                code,
                5,
            )
            path.unlink()
            policy.durable(path.parent)
        except (OSError, Problem) as exc:
            raise Problem(code, 5) from exc
