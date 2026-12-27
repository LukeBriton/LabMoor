"""Operator-only recovery evidence from one read transaction on the research ledger."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from pathlib import Path

from .. import state
from ..execution import codec, ledger
from ..private import Problem, Record, decode, digest, encode, require
from . import (
    deployment,
    evidence,
    fences,
    offline,
    records,
    refusals,
    requalification,
    verification,
)
from . import protocol as wire
from .exposure import ref

FORMAT = "research-recovery-1"
_CONFLICT = "LEDGER_CONFLICT"
_CHANGES = {"BOOT_CHANGED", "NODE_CHANGED", "STORAGE_CHANGED", "STORAGE_UNVERIFIED"}
# The browser and CLI may see these codes. Never forward arbitrary stored or nested errors.
_ERRORS = {
    "ABSENCE_UNPROVEN",
    "APPROVAL_MISMATCH",
    "APPROVAL_MISSING",
    "DEPLOYMENT_CHANGED",
    "DEPLOYMENT_MISSING",
    "INVALID_RECEIPT",
    "INVALID_ROOT",
    _CONFLICT,
    "LEDGER_FORMAT",
    "LEDGER_MISSING",
    "LEDGER_SCHEMA",
    "LEDGER_UNAVAILABLE",
    "LEDGER_VERSION",
    "NONLOCAL_PATH",
    "OPERATOR_MISMATCH",
    "PLAN_CORRUPT",
    "PLAN_HISTORY",
    "REFUSAL_UNPROVEN",
    "RESEARCH_LEDGER_MISSING",
    "RESERVATION_HISTORY",
    "SEND_FENCE",
    "STATE_HISTORY",
    "UNKNOWN_RESEARCH_RUN",
    "UNSAFE_LEDGER",
    "UNSAFE_PATH",
}


def _arguments(args: Record) -> None:
    require(type(args) is dict, "INVALID_REQUEST")
    require(set(args) == {"run"} or set(args) <= {"before", "limit"}, "INVALID_REQUEST")
    try:
        for key in ("run", "before"):
            if key in args:
                codec.uuid(args[key])
        codec.integer(args.get("limit", 10), 1, 25)
    except Problem:
        raise Problem("INVALID_REQUEST") from None


def _anchors(db: sqlite3.Connection, single: str | None) -> dict[str, dict[str, str]]:
    """Read the original order and any adjacent state seals in one pass, also on old roots."""
    keys = fences.reservations(db, focus=single)
    claims: dict[str, dict[str, str]] = {}
    rows = db.execute(
        "SELECT a.subject,a.operation,s.rowid,s.outcome FROM audit a LEFT JOIN audit s "
        "ON s.rowid=a.rowid+1 AND s.operation='research-state' AND s.subject=a.subject "
        "WHERE a.operation IN ('research-reserve','research-send-fence') ORDER BY a.rowid"
    )
    for key, action, sealed, checksum in rows:
        if action == "research-reserve":
            claims[key] = {}
        if sealed is not None and (single is None or key == single):
            require(type(checksum) is str and len(checksum) == 64, "STATE_HISTORY", 5)
            claims[key][action] = checksum
    require(set(keys) == claims.keys(), "RESERVATION_HISTORY", 5)
    return claims


def _initial(entry: Record, anchors: dict[str, str]) -> None:
    # Early v3 has phase history but no state seals. Never synthesize one for these ledgers.
    if not anchors:
        return
    # reserve and send-fence are inseparable in one apply invocation. A later recovery
    # observation may legitimately add the first seal to an otherwise unsealed old run.
    require("research-reserve" in anchors, "STATE_HISTORY", 5)
    initial = dict(entry, phase="PREPARING", status=None, error=None, cancel=None, copies={})
    initial.pop("refusal", None)
    initial.pop("release_at", None)
    initial["preflight"] = None
    require(anchors["research-reserve"] == digest(initial), "STATE_HISTORY", 5)
    if "release_at" in entry:
        sent = dict(
            initial, phase="IN_FLIGHT", preflight=entry["preflight"], release_at=entry["release_at"]
        )
        require(anchors.get("research-send-fence") == digest(sent), "SEND_FENCE", 5)


def _observation(entry: Record) -> None:
    """Replay checked the remote facts. Check the extra local observation axes too."""
    status = entry["status"]
    cancel = entry["cancel"]
    if cancel is not None:
        codec.fields(cancel, "requested_at grant")
        codec.timestamp(cancel["requested_at"])
        require(status and re.fullmatch("[0-9a-f]{32}", cancel["grant"]), _CONFLICT, 5)
    if status is None:
        return
    codec.fields(
        status,
        "phase supervisor child ready reason signal code error files "
        "execution events pending observed_at",
    )
    codec.timestamp(status["observed_at"])
    require(type(status["pending"]) is bool, _CONFLICT, 5)
    phase = status["phase"]
    execution = status["execution"]
    if phase in evidence.TERMINAL:
        require(execution == phase, _CONFLICT, 5)
    elif execution != "UNKNOWN":
        expected = "RUNNING" if phase == "STARTED" else "STARTING"
        require(status["supervisor"] and execution == expected, _CONFLICT, 5)


def _verify(
    home: Path,
    db: sqlite3.Connection,
    plan: Record,
    entry: Record,
    item: Record,
    anchors: dict[str, str],
) -> None:
    """A damaged attempt must not disappear from totals, even on another page."""
    fields = "submission submission_digest approval phase status error cancel copies preflight"
    if "release_at" in entry:
        fields += " release_at"
    if "refusal" in entry:
        fields += " refusal"
    codec.fields(entry, fields)
    require(
        (entry["error"] is None or type(entry["error"]) is str)
        and type(entry["copies"]) is dict
        and (not entry["copies"] or entry["status"]),
        _CONFLICT,
        5,
    )
    codec.uuid(plan["id"])
    codec.timestamp(plan["created"])
    codec.timestamp(plan["expires"])
    codec.sha(plan["capacity_group"])
    codec.integer(plan["scratch_bytes"], 0, 2**63 - 1)
    require(
        item["state"] == "VERIFIED"
        and item.get("capacity_group", plan["capacity_group"]) == plan["capacity_group"]
        and plan["ready"] is True
        and plan["snapshot"] == plan["contract"]["snapshot"],
        "DEPLOYMENT_CHANGED",
        5,
    )
    deployment.association(plan, item)
    grant_expires = verification.approval(db, home, entry, item)
    stamp = entry["approval"]
    expires = min(plan["expires"], grant_expires)
    require(
        plan["created"] <= stamp["at"] < expires == entry["submission"]["expires"],
        "APPROVAL_MISMATCH",
        5,
    )
    verification.preflight(entry, plan["contract"])
    _initial(entry, anchors)
    if entry["preflight"] is not None:
        codec.fields(entry["preflight"], "contract observed")
    if "refusal" in entry:
        verification.archived_refusal(home, db, plan, entry)
    _observation(entry)


def _runner(home: Path, item: Record) -> None:
    verification.archive(home, item)
    require(
        item["bootstrap"] == digest(deployment.command()) and deployment.supported(item),
        "RUNNER_CHANGED",
        3,
    )


def _survey_record(db: sqlite3.Connection, row: tuple[str, str, str, bytes]) -> Record:
    key, at, checksum, raw = row
    audit = db.execute(
        "SELECT actor,outcome FROM audit WHERE operation='research-survey' AND subject=? LIMIT 2",
        (key,),
    ).fetchall()
    data = decode(raw)
    codec.timestamp(at)
    codec.sha(data["scope"])
    require(
        audit == [(ledger.actor(), "VERIFIED")]
        and digest(data) == checksum
        and encode(data) == raw
        and type(data["report"]["storage"]["ok"]) is bool,
        "CORRUPT_OBSERVATION",
        5,
    )
    return data


def _survey(db: sqlite3.Connection, item: Record) -> list[str]:
    query = (
        "SELECT id,at,digest,body FROM research_observations "
        "WHERE host=? AND binding=? AND kind='survey' AND error IS NULL "
    )
    endpoint = (item["host"], item["binding"])
    baseline = db.execute(query + "AND id=?", (*endpoint, item["survey"])).fetchone()
    original = _survey_record(db, baseline)
    require(not requalification.changes(item, original["report"]), "CORRUPT_OBSERVATION", 5)
    # Keep known conflicts through outages, unrelated roots and incomplete storage probes.
    changes = requalification.conflicts(db, item)
    latest = db.execute(query + "ORDER BY rowid DESC LIMIT 1", endpoint).fetchone()
    data = original if latest[0] == item["survey"] else _survey_record(db, latest)
    if data["scope"] == original["scope"] and data["report"]["storage"]["ok"] is False:
        changes.append("STORAGE_UNVERIFIED")
    require(set(changes) <= _CHANGES, "CORRUPT_OBSERVATION", 5)
    return changes


def _review(
    home: Path, db: sqlite3.Connection, item: Record, group: str
) -> tuple[list[str], list[str]]:
    """Review current local material independently of the persisted reservation."""
    issues: list[str] = []
    try:
        changes = _survey(db, item)
    except verification.DAMAGED:
        changes = []
        issues.append("SURVEY_REVIEW")
    if changes:
        issues.append("DEPLOYMENT_DRIFT")
    verification.check(
        issues,
        "IDENTITY_REVIEW",
        lambda: require(deployment.bound_group(home, item) == group, "IDENTITY_INVALIDATED", 3),
    )
    verification.check(issues, "RUNNER_REVIEW", lambda: _runner(home, item))
    return changes, issues


def _proof(entry: Record) -> tuple[str, str]:
    if entry["phase"] == "PREPARING":
        return "BEFORE", "NONE"
    if entry["phase"] == "NOT_SENT":
        return "UNSENT", "UNSENT"
    if "refusal" in entry:
        absent = entry["refusal"]["version"] == refusals.ABSENCE
        return "CROSSED", "ABSENCE" if absent else "REFUSAL"
    if entry["phase"] in evidence.TERMINAL:
        return "CROSSED", "TERMINAL"
    return "CROSSED", "RECEIPT" if entry["status"] else "NONE"


def _next(row: Record, status: Record | None) -> str:
    if row["fence"] == "BEFORE":
        return "CHECK_SENDER"
    if row["proof"] == "UNSENT":
        return "UNSENT"
    if row["proof"] == "TERMINAL":
        return "REVIEW_RESULT"
    if row["proof"] in ("REFUSAL", "ABSENCE"):
        return "REVIEW_REFUSAL"
    if row["issues"]:
        return "REVIEW_IDENTITY"
    # Receipt.pending is a matching cancel marker. Only exited can prove cancellation.
    if row["control"] == "CANCEL_REQUESTED" or (
        status and (status["pending"] or status["reason"] == "cancel_requested")
    ):
        return "VERIFY_CANCEL"
    if (
        not status
        or row["observation"] != "FRESH"
        or row["execution"] == "UNKNOWN"
        or status["reason"]
        or status["error"]
    ):
        return "RECONCILE_ORIGINAL"
    return "OBSERVE"


def _row(
    plan: Record,
    entry: Record,
    resources: Record,
    storage: int,
    review: tuple[list[str], list[str]],
    as_of: datetime,
) -> Record:
    view = records.describe(plan, entry, as_of=as_of)
    status = entry["status"]
    times = {event["kind"]: event["at"] for event in status["events"]} if status else {}
    fence, proof = _proof(entry)
    changes, issues = review
    row = dict(
        run=view["run"],
        attempt=view["attempt"],
        node=ref("node", plan["placement"]["host"]),
        phase=view["phase"],
        execution=view["execution"],
        observation=view["observation"],
        control=view["control"],
        created_at=view["created_at"],
        release_at=entry.get("release_at"),
        accepted_at=times.get("accepted"),
        started_at=times.get("started"),
        observed_at=view["observed_at"],
        finished_at=times.get("exited", times.get("rejected")),
        held=view["held"],
        storage_bytes=str(storage),
        fence=fence,
        proof=proof,
        changes=changes,
        issues=issues,
        **resources,
    )
    return dict(row, next_step=_next(row, status))


def _read(home: Path, db: sqlite3.Connection, args: Record) -> Record:
    as_of = state.now()
    single, before, limit = args.get("run"), args.get("before"), args.get("limit", 10)
    claims = _anchors(db, single)
    if single or before:
        require((single or before) in claims, "UNKNOWN_RESEARCH_RUN", 3)
    if single:
        claims = {single: claims[single]}
    items: list[Record] = []
    result: Record = dict(
        format=FORMAT,
        at=as_of.isoformat(),
        network=False,
        scope="ONE" if single else "HELD",
        total=len(claims),
        held=0,
        cpu=0,
        memory_mib=0,
        gpu_slots=0,
        items=items,
        next=None,
    )
    reviews: dict[tuple[str, str], tuple[list[str], list[str]]] = {}
    installations = deployment.installations(db) if claims else {}
    eligible = before is None
    for key in reversed(claims):
        plan, entry = records.load(db, key)
        target = plan["deployment"]
        require(target in installations, "DEPLOYMENT_MISSING", 5)
        item = installations[target]
        _verify(home, db, plan, entry, item, claims[key])
        storage, _ = records.storage_charge(plan, entry)
        contract = plan["contract"]
        inputs = contract["inputs"]
        resources = dict(
            cpu=inputs["cpu"],
            memory_mib=inputs["memory_mib"],
            gpu_slots=len(wire.cards(contract["gpu"])),
        )
        held = entry["phase"] in records.HELD
        if held:
            result["held"] += 1
            for field, count in resources.items():
                result[field] += count
        if not eligible:
            eligible = key == before
            continue
        if not single and not held:
            continue
        if len(items) == limit:
            result["next"] = items[-1]["run"]
            continue
        identity = (target, plan["capacity_group"])
        if identity not in reviews:
            reviews[identity] = _review(home, db, item, plan["capacity_group"])
        items.append(_row(plan, entry, resources, storage, reviews[identity], as_of))
    return dict(result, evidence=digest(result))


def inspect(home: Path, args: Record) -> Record:
    """Replay one Run or all reservations, returning only a bounded, redacted page."""
    _arguments(args)
    try:
        home = home.absolute()
        with offline.view(home) as db:
            return _read(home, db, args)
    except Problem as error:
        if type(error.code) is str and error.code in _ERRORS:
            status = error.status if type(error.status) is int and 2 <= error.status <= 5 else 5
            raise Problem(error.code, status) from None
        raise Problem(_CONFLICT, 5) from None
    except verification.DAMAGED:
        raise Problem(_CONFLICT, 5) from None
