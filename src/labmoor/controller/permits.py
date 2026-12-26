"""Effective authority for signed, project or immutable-report grants."""

from __future__ import annotations

from ..execution import codec
from ..private import Record, digest, require
from . import SCHEMA, SHARE_SCHEMA
from .identity import OPERATOR
from .store import DB

CURSOR_END = 2**53 - 1
MAX_GRANTS = 512


def check_index(db: DB, *, adding: bool = False) -> None:
    """All existing grants must be reachable through positive, exact integer cursors."""
    count, first, last = db.execute("SELECT count(*),min(rowid),max(rowid) FROM grants").fetchone()
    require(
        count <= MAX_GRANTS and (not count or 0 < first <= last < CURSOR_END - int(adding)),
        "GRANT_DENIED",
        3,
    )
    if adding:
        require(count < MAX_GRANTS, "GRANT_LIMIT")


def _proof(db: DB, kind: str, key: str, project: str, evidence: str) -> int:
    events = db.execute(
        "SELECT * FROM events WHERE kind=? AND subject=? LIMIT 2", (kind, key)
    ).fetchall()
    require(len(events) == 1, "GRANT_DENIED", 3)
    event = events[0]
    prior = db.execute("SELECT stamp FROM events WHERE seq=?", (event["seq"] - 1,)).fetchone()
    require(
        prior
        and event["actor"] == OPERATOR
        and event["project"] == project
        and event["task"] is None
        and event["state"] is None
        and event["evidence"] == evidence
        and event["stamp"] == digest([prior[0], *event[:-1]]),
        "GRANT_DENIED",
        3,
    )
    return int(event["seq"])


def decision(db: DB, plan: Record) -> int:
    """Only the most recent review can authorize a new dispatch."""
    require(plan["state"] == "APPROVED", "APPROVAL_REQUIRED", 3)
    proof = db.execute(
        "SELECT seq,actor,kind,evidence FROM events WHERE subject=? AND project=? "
        "AND kind IN ('APPROVED','APPROVAL_RESET','CONSUMED') ORDER BY seq DESC LIMIT 1",
        (plan["id"], plan["project"]),
    ).fetchone()
    require(
        proof
        and proof["actor"] == OPERATOR
        and proof["kind"] == "APPROVED"
        and proof["evidence"] == digest([plan["digest"], plan["expires"]]),
        "APPROVAL_REQUIRED",
        3,
    )
    codec.timestamp(plan["expires"])
    require(plan["expires"] > codec.now(), "APPROVAL_EXPIRED", 3)
    return int(proof["seq"])


def describe(db: DB, raw: Record, *, version: int = SCHEMA) -> Record:
    """Interpret bindings before checking the receipt for the complete logical scope."""
    data = {k: raw[k] for k in ("id", "project", "role", "expires", "revoked")}
    row = db.execute(
        "SELECT plan,digest,approved_until,approval FROM grant_plans WHERE grant_id=?",
        (data["id"],),
    ).fetchone()
    if version >= SHARE_SCHEMA:
        snapshot = db.execute(
            "SELECT report,sha256 FROM grant_reports WHERE grant_id=?", (data["id"],)
        ).fetchone()
        if snapshot:
            require(
                not row
                and data["role"] == "read"
                and db.execute(
                    "SELECT 1 FROM reports WHERE id=? AND project=? AND stamp=?",
                    (snapshot["report"], data["project"], snapshot["sha256"]),
                ).fetchone(),
                "GRANT_DENIED",
                3,
            )
            return dict(data, role="report", snapshot=dict(snapshot))
    if not row:
        return data
    binding = dict(row)
    codec.timestamp(binding["approved_until"])
    receipt = db.execute(
        "SELECT e.evidence,p.digest FROM events e JOIN plans p ON e.subject=p.id "
        "WHERE e.seq=? AND e.actor=? AND e.kind='APPROVED' AND e.state='APPROVED' "
        "AND e.project=? AND p.project=e.project AND p.id=?",
        (binding["approval"], OPERATOR, data["project"], binding["plan"]),
    ).fetchone()
    require(
        data["role"] == "read"
        and data["expires"] <= binding["approved_until"]
        and receipt
        and receipt["digest"] == binding["digest"]
        and receipt["evidence"] == digest([binding["digest"], binding["approved_until"]]),
        "GRANT_DENIED",
        3,
    )
    return dict(data, role="submit", permit=binding)


def issued(db: DB, raw: Record, *, version: int = SCHEMA) -> Record:
    """Verify the effective role including its limits, never just the backing read row."""
    data = describe(db, raw, version=version)
    sequence = _proof(db, "GRANT", data["id"], data["project"], digest(dict(data, revoked=None)))
    if "permit" in data:
        require(sequence > data["permit"]["approval"], "GRANT_DENIED", 3)
    if "snapshot" in data:
        source = data["snapshot"]
        origin = _proof(db, "REPORT", source["report"], data["project"], source["sha256"])
        require(origin < sequence, "GRANT_DENIED", 3)
    return data
