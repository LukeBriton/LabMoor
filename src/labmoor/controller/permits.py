"""Effective authority for signed project, report, plan and search grants."""

from __future__ import annotations

from datetime import datetime

from ..execution import codec
from ..private import Problem, Record, digest, encode, require
from . import GRANT_SCHEMA, OBSERVER_SCHEMA, READABLE, SCHEMA, SHARE_SCHEMA, WATCH_SCHEMA
from .identity import OPERATOR
from .store import DB

CURSOR_END = 2**53 - 1
MAX_GRANTS = 512
# (project namespace, plan/search, digest) -> origin sequence in one snapshot.
WatchCache = dict[tuple[str, str, str], int]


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


def _proof(
    db: DB, kind: str, key: str, project: str, evidence: str, *, at: str | None = None
) -> int:
    events = db.execute(
        "SELECT * FROM events WHERE kind=? AND subject=? LIMIT 2", (kind, key)
    ).fetchall()
    require(len(events) == 1, "GRANT_DENIED", 3)
    event = events[0]
    prior = db.execute("SELECT stamp FROM events WHERE seq=?", (event["seq"] - 1,)).fetchone()
    require(
        prior
        and type(prior[0]) is str
        and type(event["at"]) is str
        and (at is None or event["at"] == at)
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
    require(
        all(type(data[k]) is str for k in ("id", "project", "role", "expires"))
        and (data["revoked"] is None or type(data["revoked"]) is str),
        "GRANT_DENIED",
        3,
    )
    row = db.execute(
        "SELECT plan,digest,approved_until,approval FROM grant_plans WHERE grant_id=?",
        (data["id"],),
    ).fetchone()
    snapshot = None
    if version >= SHARE_SCHEMA:
        snapshot = db.execute(
            "SELECT report,sha256 FROM grant_reports WHERE grant_id=?", (data["id"],)
        ).fetchone()
    watch = None
    if version >= WATCH_SCHEMA:
        watch = db.execute(
            "SELECT plan,digest,metric,threshold FROM grant_watches WHERE grant_id=?",
            (data["id"],),
        ).fetchone()
    if version >= OBSERVER_SCHEMA:
        search = db.execute(
            "SELECT race,digest FROM grant_races WHERE grant_id=?", (data["id"],)
        ).fetchone()
        if search:
            require(
                not row
                and not snapshot
                and not watch
                and data["role"] == "read"
                and all(type(value) is str for value in search),
                "GRANT_DENIED",
                3,
            )
            return dict(data, role="race", search=dict(search))
    if watch:
        require(
            not row
            and not snapshot
            and data["role"] == "read"
            and all(type(value) in (str, int) for value in watch),
            "GRANT_DENIED",
            3,
        )
        return dict(data, role="watch", watch=dict(watch))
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


def _watch_origin(db: DB, project: str, watch: Record, cache: WatchCache | None) -> int:
    """A grant can refer only to a complete grid that already existed at issuance."""
    from . import plan_watch

    try:
        key = (project, plan_watch.selection(watch), watch["digest"])
        if cache is not None and key in cache:
            return cache[key]
        plan_watch.validate(db, project, watch)
    except Problem as exc:
        raise Problem("GRANT_DENIED", 3) from exc
    # validate checks a unique CONSUMED followed by one initial TASK per trial.
    last = db.execute(
        "SELECT max(seq) FROM events WHERE kind='TASK' AND state='QUEUED' AND subject=?",
        (watch["plan"],),
    ).fetchone()[0]
    require(type(last) is int, "GRANT_DENIED", 3)
    if cache is not None:
        cache[key] = last
    return int(last)


def _watch_seconds(db: DB, data: Record) -> int:
    at = db.execute(
        "SELECT at FROM events WHERE kind='GRANT' AND subject=?", (data["id"],)
    ).fetchone()[0]
    try:
        codec.timestamp(at)
        codec.timestamp(data["expires"])
        if data["revoked"] is not None:
            codec.timestamp(data["revoked"])
    except Problem as exc:
        raise Problem("GRANT_DENIED", 3) from exc
    duration = datetime.fromisoformat(data["expires"]) - datetime.fromisoformat(at)
    seconds = int(duration.total_seconds())
    require(not duration.microseconds and 60 <= seconds <= 86400, "GRANT_DENIED", 3)
    return seconds


def issued(
    db: DB, raw: Record, *, version: int | None = None, watch_cache: WatchCache | None = None
) -> Record:
    """Verify the effective role including its limits, never just the backing read row."""
    return resolve(db, raw, version=version, watch_cache=watch_cache)[0]


def resolve(
    db: DB, raw: Record, *, version: int | None = None, watch_cache: WatchCache | None = None
) -> tuple[Record, Record | None]:
    """Return a verified grant and its search replay for use in this transaction only."""
    observed = None
    # Offline review history also resolves its original authors in 8007 and 8008.
    if version is None:
        version = int(db.execute("PRAGMA user_version").fetchone()[0])
    require(version in READABLE and version >= GRANT_SCHEMA, "INCOMPATIBLE", 3)
    data = describe(db, raw, version=version)
    sequence = _proof(db, "GRANT", data["id"], data["project"], digest(dict(data, revoked=None)))
    if "permit" in data:
        require(sequence > data["permit"]["approval"], "GRANT_DENIED", 3)
    if "snapshot" in data:
        source = data["snapshot"]
        origin = _proof(db, "REPORT", source["report"], data["project"], source["sha256"])
        require(origin < sequence, "GRANT_DENIED", 3)
    if "search" in data:
        from . import race_observer

        origin, observed = race_observer.origin(db, data["project"], data["search"], watch_cache)
        require(origin < sequence, "GRANT_DENIED", 3)
        _watch_seconds(db, data)
    if "watch" in data:
        origin = _watch_origin(db, data["project"], data["watch"], watch_cache)
        require(origin < sequence, "GRANT_DENIED", 3)
        _watch_seconds(db, data)
    if data["revoked"] is not None:
        # Older roles recorded the row and its event with separate clock reads.
        at = data["revoked"] if "watch" in data or "search" in data else None
        revoked = _proof(db, "REVOKED", data["id"], data["project"], digest(data), at=at)
        require(sequence < revoked, "GRANT_DENIED", 3)
    else:
        require(
            not db.execute(
                "SELECT 1 FROM events WHERE kind='REVOKED' AND subject=?", (data["id"],)
            ).fetchone(),
            "GRANT_DENIED",
            3,
        )
    return data, observed


def watch_request(db: DB, data: Record) -> str:
    """Recover the exact observer request digest from an issued logical grant."""
    args = dict(
        project=data["project"],
        role=data["role"],
        seconds=_watch_seconds(db, data),
        **data["search" if data["role"] == "race" else "watch"],
    )
    return digest(["grant", args])


def verify_receipt(
    db: DB,
    actor: str,
    action: str,
    stamp: str,
    result: Record,
    *,
    watch_cache: WatchCache | None = None,
) -> None:
    """Check the original logical grant even after expiration or later revocation."""
    changed = "REQUEST_CHANGED"
    saved = result.get("grant", {})
    require(actor == OPERATOR and type(saved) is dict and type(saved.get("id")) is str, changed, 5)
    raw = db.execute("SELECT * FROM grants WHERE id=?", (saved["id"],)).fetchone()
    require(raw, changed, 5)
    data = issued(db, dict(raw), watch_cache=watch_cache)
    if action == "grant":
        data["revoked"] = None
        if "watch" in data or "search" in data:
            require(stamp == watch_request(db, data), changed, 5)
    else:
        require(
            action == "revoke"
            and data["revoked"] is not None
            and stamp == digest([action, dict(grant=data["id"])]),
            changed,
            5,
        )
    require(encode(result) == encode(dict(grant=data)), changed, 5)
