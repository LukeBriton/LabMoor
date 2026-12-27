"""Offline inspection of one operator-selected object-1 transfer. Never publishes bytes."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, require
from ..snapshot import policy
from . import (
    checkpoint_claim,
    deployment,
    measurement,
    object_audit,
    object_files,
    object_transfer,
    offline,
    segments,
    verification,
)
from .exposure import Catalog
from .object_ledger import Trace

FORMAT = "object-health-1"
# Only these historical failures can clear on a fresh local check or a new decision.
_REVIEWABLE = {
    "CONTROLLER_BUSY",
    "DESTINATION_CONFLICT",
    "LOCAL_ERROR",
    "LOCAL_IO",
    "LOCAL_SHORT_WRITE",
    "LOCAL_STORAGE_LOW",
    "NOT_AUTHORIZED",
    "REVIEW_REQUIRED",
    "SERIES_EXPIRED",
    "SSH_TIMEOUT",
}
# A well-shaped stored error can still be private text.
_SOURCE = _REVIEWABLE | {
    "APPROVAL_MISMATCH",
    "CHECKPOINT_DECLARATION",
    "CHECKPOINT_MISMATCH",
    "DEPLOYMENT_DRIFT",
    "IDENTITY_INVALIDATED",
    "IDENTITY_UNVERIFIED",
    "LOCAL_OBJECT_CHANGED",
    "OBJECT_AUTHORITY",
    "OBJECT_ACCOUNT_MISMATCH",
    "OBJECT_CHECKSUM",
    "OBJECT_DEPLOYMENT_CHANGED",
    "OBJECT_EVIDENCE_CHANGED",
    "OBJECT_FRAME",
    "OBJECT_LENGTH",
    "OBJECT_METADATA_INVALID",
    "OBJECT_NODE_CHANGED",
    "OBJECT_OUTPUT_UNKNOWN",
    "OBJECT_OUTPUT_UNSAFE",
    "OBJECT_PATH_CHANGED",
    "OBJECT_RECEIPT_CHANGED",
    "OBJECT_RECEIPT_INVALID",
    "OBJECT_RUNNER_CHANGED",
    "OBJECT_SHORT_READ",
    "OBJECT_SOURCE_CHANGED",
    "OBJECT_STORAGE_CHANGED",
    "OBJECT_UNAVAILABLE",
    "RUNNER_CHANGED",
    "SSH_TRUST_AUTH_OR_CONNECTION_FAILED",
    "TRANSPORT_EVIDENCE",
    "UNEXPECTED_STDERR",
    "UNSAFE_PATH",
}
_REJECTIONS = {
    "APPROVAL_MISMATCH",
    "APPROVAL_MISSING",
    "DEPLOYMENT_CHANGED",
    "DEPLOYMENT_MISSING",
    "INVALID_ROOT",
    "LEDGER_CONFLICT",
    "LEDGER_MISSING",
    "LEDGER_UNAVAILABLE",
    "LEDGER_VERSION",
    "NONLOCAL_PATH",
    "NOT_TERMINAL",
    "OBJECT_CHANGED",
    "OBJECT_HISTORY",
    "OBJECT_UNAVAILABLE",
    "OPERATOR_MISMATCH",
    "PLAN_CORRUPT",
    "PLAN_HISTORY",
    "RESEARCH_LEDGER_MISSING",
    "STATE_HISTORY",
    "UNKNOWN_OBJECT",
    "UNKNOWN_RESEARCH_RUN",
    "UNSAFE_LEDGER",
    "UNSAFE_PATH",
}


def _marks(home: Path, part: Record) -> tuple[tuple[int, ...], ...]:
    body, metadata = object_files.evidence(home, part["call"])
    policy.tree(body.parent)
    return tuple(policy.identity(policy.plain(p)) for p in (body, metadata))


def _published(home: Path, trace: Trace, checksum: str) -> None:
    """Both sides of an interrupted rename are possible. Never finish it here."""
    sealed = trace.sealed
    assert sealed
    require(checksum == sealed["sha256"], "OBJECT_CHECKSUM", 5)
    final = object_files.destination(home, trace.key)
    policy.tree(final.parent)
    staged = final.with_name(sealed["name"] + ".partial")
    if trace.checksum or os.path.lexists(final):
        require(not os.path.lexists(staged), "DESTINATION_CONFLICT", 5)
        path = final
    else:
        path = staged
    conflict = path == final and not trace.checksum
    require(
        object_files.mark(policy.plain(path)) == sealed["identity"],
        "DESTINATION_CONFLICT" if conflict else "LOCAL_OBJECT_CHANGED",
        5,
    )
    object_files.verify(path, trace.offset, checksum)
    require(object_files.mark(policy.plain(path)) == sealed["identity"], "LOCAL_OBJECT_CHANGED", 5)


def _replay(home: Path, db: sqlite3.Connection, trace: Trace, item: Record, report: Record) -> None:
    # Release the read transaction before streaming up to 16 GiB of ranges and one local copy.
    report["transfer"] = "DAMAGED"
    error = "OBJECT_AUTHORITY"
    try:
        for index, part in enumerate(trace.parts, 1):
            report["range_error"] = index
            object_audit.authorized(db, part)
        db.rollback()
        error = "OBJECT_EVIDENCE_CHANGED"
        marks = []
        checksum = hashlib.sha256()
        for index, part in enumerate(trace.parts, 1):
            report["range_error"] = index
            marks.append(_marks(home, part))
            checksum.update(object_files.block(home, part))
        report["range_error"] = None
        sha = checksum.hexdigest() if trace.offset == item["bytes"] else None
        if sha:
            require(item["sha256"] in (None, sha), "OBJECT_CHECKSUM", 5)
            if trace.sealed:
                error = "LOCAL_OBJECT_CHANGED"
                _published(home, trace, sha)
        # A previously checked file may have disappeared during the rest of a long scan.
        error = "OBJECT_EVIDENCE_CHANGED"
        for index, part in enumerate(trace.parts, 1):
            report["range_error"] = index
            require(marks[index - 1] == _marks(home, part), error, 5)
        report["range_error"] = None
    except verification.DAMAGED as exc:
        if isinstance(exc, Problem) and exc.code in (
            "UNSAFE_PATH",
            "DESTINATION_CONFLICT",
            "OBJECT_CHECKSUM",
        ):
            error = exc.code
        report["error"] = error
        return
    report["sha256"] = sha
    if trace.checksum:
        report["transfer"] = "VERIFIED"
    elif trace.sealed:
        report["transfer"] = "SEALED"
    elif sha:
        report["transfer"] = "RECEIVED"
    else:
        report["transfer"] = "PARTIAL" if trace.offset else "INDEXED"


def _analysis(db: sqlite3.Connection, entry: Record, item: Record, report: Record) -> bool:
    """Check the independent text cursor. Return whether a text read is still useful."""
    checkpoint = item["kind"] == "checkpoint"
    name = checkpoint_claim.METRICS if checkpoint else item["name"]
    report["claim"] = "ABSENT" if checkpoint else "NOT_APPLICABLE"
    if checkpoint:
        source = next((f for f in entry["status"]["files"] if f["name"] == name), None)
        if (
            not source
            or source["kind"] != "artifact"
            or source["error"]
            or not 0 < source["bytes"] <= measurement.LIMIT
        ):
            return False
    try:
        cursor = entry["copies"].get(name)
        if cursor is not None:
            require(
                type(cursor["verified"]) is bool
                and type(cursor["offset"]) is int
                and (not checkpoint or cursor["offset"] <= measurement.LIMIT),
                "CURSOR_CORRUPT",
                5,
            )
        if not checkpoint or not cursor or not cursor["verified"]:
            segments.inspect(db, entry, name, stop=0, check_prefix=True)
            if checkpoint:
                report["claim"] = "PENDING"
            return not (cursor and cursor["verified"])
        reference = checkpoint_claim.expected(db, entry, item)
        if reference:
            report["claim"] = "PENDING"
            if report["sha256"]:
                checkpoint_claim.compare(reference, report["sha256"])
                report["claim"] = "MATCH"
    except verification.DAMAGED as exc:
        code = "CURSOR_CORRUPT"
        if isinstance(exc, Problem) and exc.code in (
            "OUTPUT_CHANGED",
            "CHECKPOINT_MISMATCH",
            "CHECKPOINT_DECLARATION",
        ):
            code = exc.code
        if checkpoint:
            report["claim"] = "MISMATCH" if code == "CHECKPOINT_MISMATCH" else "INVALID"
        report["error"] = report["error"] or code
    return False


def _review(
    db: sqlite3.Connection, home: Path, install: Record, item: Record, report: Record, pending: bool
) -> None:
    state = report["transfer"]
    if state == "DAMAGED":
        return
    if state in ("INDEXED", "PARTIAL") and item["kind"] == "artifact" and not pending:
        # The download review rejects an artifact already verified through the text cursor.
        if not report["error"]:
            report["next"] = "NONE"
        return
    if state in ("INDEXED", "PARTIAL", "RECEIVED"):
        try:
            required, shortfall = object_files.space(
                home, report["key"], item["bytes"], report["offset"]
            )
            report.update(required_bytes=required, shortfall_bytes=shortfall)
            if shortfall:
                report["error"] = report["error"] or "LOCAL_STORAGE_LOW"
        except verification.DAMAGED as exc:
            code = "LOCAL_IO"
            if isinstance(exc, Problem) and exc.code in ("DESTINATION_CONFLICT", "UNSAFE_PATH"):
                code = exc.code
            report["error"] = report["error"] or code
    if report["error"]:
        return
    if state == "VERIFIED" and (item["kind"] != "checkpoint" or not pending):
        report["next"] = "NONE"
        return
    history_ok = not report["source_error"] or report["source_error"] in _REVIEWABLE
    if state in ("RECEIVED", "SEALED"):
        if history_ok:
            report["next"] = "REVIEW_FINALIZE"
        return
    name = checkpoint_claim.METRICS if state == "VERIFIED" else item["name"]
    try:
        deployment.recovery_target(home, db, install)
        require(Catalog(home).clean(name), "PRIVATE_INPUT", 3)
    except verification.DAMAGED as exc:
        if isinstance(exc, Problem) and exc.code == "PRIVATE_INPUT":
            report["error"] = "PRIVATE_INPUT"
        else:
            code = (
                "IDENTITY_UNVERIFIED"
                if isinstance(exc, Problem) and exc.code == "IDENTITY_UNVERIFIED"
                else "IDENTITY_INVALIDATED"
            )
            report.update(next="REVIEW_IDENTITY", error=code)
        return
    if history_ok:
        report["next"] = "REVIEW_METRICS" if state == "VERIFIED" else "REVIEW_DOWNLOAD"


def _read(home: Path, db: sqlite3.Connection, run: str, key: str) -> Record:
    path = home / "execution" / "ledger.sqlite3"
    identity = policy.identity(policy.plain(path))
    version = db.execute("PRAGMA data_version").fetchone()
    install, entry, item, trace = object_transfer.selected(db, run, key)
    require(
        install["state"] == "VERIFIED"
        and db.execute(
            "SELECT host FROM research_deployments WHERE id=?", (install["target"]["folder"],)
        ).fetchone()
        == (install["host"],),
        "DEPLOYMENT_CHANGED",
        5,
    )
    verification.approval(db, home, entry, install)
    report: Record = dict(
        format=FORMAT,
        run=run,
        attempt=entry["submission"]["attempt"],
        key=key,
        kind=item["kind"],
        bytes=item["bytes"],
        offset=trace.offset,
        ranges=len(trace.parts),
        remaining=item["bytes"] - trace.offset,
        next="CHECK",
        error=None,
        range_error=None,
        sha256=None,
        required_bytes=None,
        shortfall_bytes=None,
        source_error=trace.error
        if trace.error is None or trace.error in _SOURCE
        else "UNAVAILABLE",
    )
    _replay(home, db, trace, item, report)
    if not db.in_transaction:
        db.execute("BEGIN")
    # data_version is comparable only on the same connection. An unrelated commit
    # also invalidates this conservative point-in-time review.
    require(db.execute("PRAGMA data_version").fetchone() == version, "OBJECT_CHANGED", 3)
    pending = _analysis(db, entry, item, report)
    _review(db, home, install, item, report, pending)
    db.rollback()
    policy.tree(path.parent)
    require(
        identity == policy.identity(policy.plain(path))
        and db.execute("PRAGMA data_version").fetchone() == version,
        "OBJECT_CHANGED",
        3,
    )
    return report


def inspect(home: Path, run: str, key: str) -> Record:
    """Read one original local object without authorizing, fetching or repairing it."""
    try:
        codec.uuid(run)
        codec.sha(key)
    except Problem:
        raise Problem("INVALID_REQUEST") from None
    try:
        home = home.absolute()
        with offline.view(home) as db:
            return _read(home, db, run, key)
    except Problem as exc:
        if type(exc.code) is str and exc.code in _REJECTIONS:
            status = exc.status if type(exc.status) is int and 2 <= exc.status <= 5 else 5
            raise Problem(exc.code, status) from None
        raise Problem("OBJECT_HISTORY", 5) from None
    except verification.DAMAGED:
        raise Problem("OBJECT_HISTORY", 5) from None
