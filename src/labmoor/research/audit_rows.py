"""Bounded raw audit lookups for a single read transaction on an early ledger."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from ..execution import layout

REFUSAL = (
    "research-submit-uncertain",
    "research-status-uncertain",
    "research-state",
    "research-reconcile-refusal",
    "research-submit",
    "research-status",
    "research-read",
    "research-cancel",
    "research-read-uncertain",
    "research-cancel-uncertain",
)
STATE = (
    *REFUSAL,
    "research-reserve",
    "research-send-fence",
    "research-cancel-intent",
    "research-abandon-preparation",
)
ORIGINAL = ("research-authority", "research-plan")
_OPERATIONS = (*STATE, *ORIGINAL)
MAX_ROWS = 32768
MAX_BYTES = 8 * 1024 * 1024
Row = tuple[str, str, str, str]
Rows = dict[str, list[Row]]


class Reader(sqlite3.Connection):
    """One private, read-only connection per offline context. Never used for writes."""

    _checked: bool = False
    _version: int | None = None
    _rows: Rows | None = None

    def _collect(self) -> Rows | None:
        # Discard the entire index on oversized or irregular input. The original SQL
        # path still interprets those records, including duplicates and unknown actors.
        if self.execute("PRAGMA encoding").fetchone() != ("UTF-8",):
            return None
        placeholders = ",".join("?" * len(_OPERATIONS))
        columns = ",".join(
            f"CASE WHEN typeof({key})='text' AND length(CAST({key} AS BLOB))<=256 "
            f"THEN CAST({key} AS BLOB) END"
            for key in ("subject", "at", "actor", "outcome")
        )
        query = (
            f"SELECT {columns},operation FROM audit WHERE operation IN ({placeholders}) "
            "ORDER BY rowid LIMIT ?"
        )
        rows: Rows = {}
        remaining = MAX_BYTES
        cursor = self.execute(query, (*_OPERATIONS, MAX_ROWS + 1))
        for number, (*values, action) in enumerate(cursor, start=1):
            if number > MAX_ROWS or any(type(value) is not bytes for value in values):
                return None
            remaining -= sum(map(len, values)) + len(action)
            if remaining < 0:
                return None
            try:
                subject, at, actor, outcome = (value.decode("utf-8") for value in values)
            except UnicodeDecodeError:
                return None
            rows.setdefault(subject, []).append((at, actor, action, outcome))
        return rows

    def lookup(self, subject: str) -> list[Row] | None:
        if not self.in_transaction or self.total_changes:
            self._checked = True
            self._rows = None
        if not self._checked:
            self._checked = True
            indexed = self.execute(
                "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (layout.INDEX,)
            ).fetchone()
            if not indexed and self.execute("PRAGMA query_only").fetchone() == (1,):
                self._version = self.execute("PRAGMA data_version").fetchone()[0]
                self._rows = self._collect()
        if self._rows is None:
            return None
        # Offline readers normally close without a second BEGIN. Never serve old rows
        # if the same handle is reused after another connection committed a change.
        if self.execute("PRAGMA data_version").fetchone()[0] != self._version:
            self._rows = None
            return None
        return self._rows.get(subject, [])


def _lookup(db: sqlite3.Connection, subject: str) -> list[Row] | None:
    if isinstance(db, Reader) and type(subject) is str:
        return db.lookup(subject)
    return None


def original(db: sqlite3.Connection, subject: str, operation: str) -> list[tuple[str, str, str]]:
    """Read at most two original decisions so duplicate evidence remains detectable."""
    rows = _lookup(db, subject)
    if rows is not None and operation in ORIGINAL:
        found = []
        for issued, actor, kind, value in rows:
            if kind == operation:
                found.append((issued if operation == "research-authority" else "", actor, value))
                if len(found) == 2:
                    break
        return found
    at = "''" if operation == "research-plan" else "at"
    return list(
        db.execute(
            f"SELECT {at},actor,outcome FROM audit WHERE subject=? AND operation=? LIMIT 2",
            (subject, operation),
        )
    )


def history(
    db: sqlite3.Connection, subject: str, *, refusal: bool = False
) -> Iterator[tuple[str, str, str]]:
    allowed = REFUSAL if refusal else STATE
    rows = _lookup(db, subject)
    if rows is not None:
        for _, actor, action, outcome in rows:
            if action in allowed:
                yield actor, action, outcome
        return
    slots = ",".join("?" * len(allowed))
    yield from db.execute(
        f"SELECT actor,operation,outcome FROM audit WHERE subject=? AND operation IN ({slots}) "
        "ORDER BY rowid",
        (subject, *allowed),
    )
