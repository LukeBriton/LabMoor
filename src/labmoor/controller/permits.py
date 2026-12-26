"""Explicit approval bindings for a project reader allowed to enqueue one reviewed plan."""

from __future__ import annotations

from ..execution import codec
from ..private import Record, digest, require
from .identity import OPERATOR
from .store import DB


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


def describe(db: DB, raw: Record) -> Record:
    """Present a logical grant. The underlying grant alone confers read access at most."""
    data = {k: raw[k] for k in ("id", "project", "role", "expires", "revoked")}
    row = db.execute(
        "SELECT plan,digest,approved_until,approval FROM grant_plans WHERE grant_id=?",
        (data["id"],),
    ).fetchone()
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


def issued(db: DB, raw: Record) -> Record:
    """Verify the effective role including its limits, never just the backing read row."""
    data = describe(db, raw)
    proofs = db.execute(
        "SELECT seq,actor,project,evidence FROM events WHERE kind='GRANT' AND subject=?",
        (data["id"],),
    ).fetchall()
    require(
        len(proofs) == 1
        and proofs[0]["actor"] == OPERATOR
        and proofs[0]["project"] == data["project"]
        and proofs[0]["evidence"] == digest(dict(data, revoked=None))
        and ("permit" not in data or proofs[0]["seq"] > data["permit"]["approval"]),
        "GRANT_DENIED",
        3,
    )
    return data
