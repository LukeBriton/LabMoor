"""Operator-only aggregate diagnostics. Never include project or credential identifiers."""

from __future__ import annotations

import sqlite3
import sys

from .. import __version__
from ..execution import codec
from ..private import Record, digest, require
from . import API, SCHEMA, TARGET, backup, identity, operations, records, reports, store
from .store import DB, Store

FORMAT = "local-diagnostics-1"
REASONS = (
    "DEPENDENCY_FAILED",
    "INPUT_CHANGED",
    "RUNTIME_CHANGED",
    "CANCELLED_BY_OPERATOR",
    "SERVICE_INTERRUPTED",
    "TIME_LIMIT",
    "TRAINING_FAILED",
    "EXECUTOR_TIMEOUT",
    "EXECUTOR_EXIT",
    "EXECUTOR_INVALID",
    "RESTORED_REVIEW_REQUIRED",
)


def _groups(
    db: DB, query: str, allowed: tuple[str, ...], params: tuple[str, ...] = ()
) -> dict[str, int]:
    result = dict.fromkeys((*allowed, "UNKNOWN"), 0)
    for value, count in db.execute(query, params):
        result[value if value in allowed else "UNKNOWN"] += count
    return result


def snapshot(db: DB, service: Store, scope: records.Scope, args: Record) -> Record:
    """One read transaction, with a fixed vocabulary even if stored text has changed."""
    require(scope == records.Scope(), "PERMISSION_DENIED", 3)
    identity.fields(args)
    at = codec.now()
    mode = "STOPPING" if service.stopping.is_set() else store.mode(db)
    require(mode in ("STOPPING", "RUNNING", "PAUSED", "DRAINING"), "SERVICE_CHANGED", 5)
    tasks = _groups(db, "SELECT state,count(*) FROM tasks GROUP BY state", records.STATES)
    reasons = _groups(
        db,
        "SELECT reason,count(*) FROM tasks WHERE reason IS NOT NULL GROUP BY reason",
        REASONS,
    )
    plans = _groups(
        db,
        "SELECT state,count(*) FROM plans GROUP BY state",
        ("DRAFT", "APPROVED", "CONSUMED"),
    )
    grants = _groups(
        db,
        "SELECT CASE WHEN r.grant_id IS NOT NULL THEN 'report' "
        "WHEN b.grant_id IS NOT NULL THEN 'submit' ELSE g.role END,count(*) "
        "FROM grants g LEFT JOIN grant_plans b ON b.grant_id=g.id "
        "LEFT JOIN grant_reports r ON r.grant_id=g.id "
        "WHERE g.revoked IS NULL AND g.expires>? GROUP BY 1",
        ("read", "prepare", "execute", "submit", "report"),
        (at,),
    )
    expiry = db.execute(
        "SELECT count(*) FROM plans WHERE state='APPROVED' AND expires<=?",
        (at,),
    ).fetchone()[0]
    pending = sum(tasks[k] for k in records.PENDING)
    page_bytes = db.execute("PRAGMA page_size").fetchone()[0]
    pages = db.execute("PRAGMA page_count").fetchone()[0]
    free_pages = db.execute("PRAGMA freelist_count").fetchone()[0]
    count, size = db.execute(
        "SELECT count(*),coalesce(sum(length(body)),0) FROM reports"
    ).fetchone()
    events = db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]
    snapshot_data: Record = dict(
        format=FORMAT,
        at=at,
        target=TARGET,
        api=API,
        schema=SCHEMA,
        version=__version__,
        build=identity.build(),
        mode=mode,
        python=".".join(str(v) for v in sys.version_info[:3]),
        platform=sys.platform if sys.platform in ("win32", "linux", "darwin") else "other",
        sqlite=sqlite3.sqlite_version,
        queue=dict(
            capacity=service.root.capacity,
            pending=pending,
            limit=operations.MAX_QUEUE,
            running=tasks["RUNNING"] + tasks["CANCEL_REQUESTED"],
            states=tasks,
            reasons=reasons,
            plans=plans,
            expired_approvals=expiry,
        ),
        storage=dict(
            ledger_bytes=pages * page_bytes,
            free_page_bytes=free_pages * page_bytes,
            backup_max_bytes=backup.LIMIT,
            reports_bytes=size,
            reports=count,
            reports_limit=reports.MAX_REPORTS,
            reports_max_bytes=reports.MAX_TOTAL,
        ),
        active_grants=grants,
        event_cursor=events,
    )
    return dict(diagnostics=snapshot_data, sha256=digest(snapshot_data))
