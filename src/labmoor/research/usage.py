"""Bounded deployment accounting. No input paths or filenames from an API client."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..execution import codec, controller, ledger
from ..private import Problem, Record, decode, digest, encode, require
from . import access, deployment, physical, records, requalification, retained, survey, workspace
from . import protocol as wire
from .exposure import code

if TYPE_CHECKING:
    from .limits import Allocation

ACCOUNTING = "retained-storage-v1"
ATTEMPT_LIMIT = 128


@dataclass(frozen=True)
class Measurement:
    receipts: frozenset[str]
    size: int
    allow_credit: bool = True


def receipt(entry: Record) -> list[str]:
    return [digest(entry["submission"]), digest(entry["status"]["events"])]


def reference(target: str, attempt: str, fingerprints: list[str]) -> str:
    return digest([target, attempt, fingerprints])


def command() -> str:
    source = Path(physical.__file__).read_text(encoding="utf-8")
    source += "\n" + Path(retained.__file__).read_text(encoding="utf-8")
    return survey.fixed(source + "\nretained_main()\n")


def _current(saved: Record, profile: Record, name: str) -> bool:
    target = saved["target"]
    return bool(
        saved["state"] == "VERIFIED"
        and saved["binding"] == profile["binding"]
        and saved["host"] == name
        and target["folder"] == profile["install"]
        and target["root"] == profile["target"]["root"]
        and target["node"] == digest(saved["node"])
        and saved["proof"]["binding"] == digest(target)
    )


def scope(saved: Record, profile: Record, name: str, drift: bool, past: list[Allocation]) -> Record:
    """Describe the linked installation only, without rereading runs or authorizing a call."""
    attempts = pending = 0
    for item in past:
        if item.deployment == profile["install"]:
            attempts += int(item.receipt is not None)
            pending += int(item.held)
    blocked = None
    if not _current(saved, profile, name):
        blocked = "DEPLOYMENT_CHANGED"
    elif drift:
        blocked = "DEPLOYMENT_DRIFT"
    elif pending:
        blocked = "DEPLOYMENT_BUSY"
    elif attempts > ATTEMPT_LIMIT:
        blocked = "MEASURE_LIMIT"
    return dict(attempts=attempts, pending=pending, limit=ATTEMPT_LIMIT, blocked=blocked)


def selection(home: Path, name: str) -> Record:
    profile = workspace.host_profile(home, name)
    key = profile["install"]
    require(key, "RUNNER_MISSING", 3)
    attempts = {}
    with records.transaction(home) as db:
        saved = deployment.load(db, key)
        target = saved["target"]
        require(_current(saved, profile, name), "DEPLOYMENT_CHANGED", 3)
        requalification.require_original(db, saved)
        for run in records.keys(db):
            plan, entry = records.load(db, run)
            if plan["deployment"] != key or entry["phase"] == "NOT_SENT" or "refusal" in entry:
                continue
            require(entry["phase"] in records.DONE, "DEPLOYMENT_BUSY", 3)
            require(
                plan["placement"]["host"] == name
                and plan["contract"]["deployment"] == digest(target),
                "DEPLOYMENT_CHANGED",
                3,
            )
            codec.uuid(plan["attempt"])
            attempts[plan["attempt"]] = receipt(entry)
    require(len(attempts) <= ATTEMPT_LIMIT, "MEASURE_LIMIT", 3)
    return dict(install=saved, attempts=attempts, reader=digest(command()), accounting=ACCOUNTING)


def verify(raw: bytes, request: Record) -> Record:
    data = decode(raw, "INVALID_MEASUREMENT")
    require(encode(data) + b"\n" == raw, "INVALID_MEASUREMENT", 5)
    if set(data) == {"refused"}:
        wire.text(data["refused"], wire.CODE)
        raise Problem("MEASURE_" + data["refused"], 5)
    codec.fields(data, "request attempts groups")
    groups = data["groups"]
    codec.integer(data["attempts"], 0, ATTEMPT_LIMIT)
    require(
        data["request"] == digest(request) and data["attempts"] == len(request["attempts"]),
        "MEASUREMENT_CONFLICT",
        5,
    )
    return _totals(groups, data["attempts"], request["proof"]["bytes"])


def _totals(groups: Record, attempts: int, archive_bytes: int) -> Record:
    codec.integer(attempts, 0, ATTEMPT_LIMIT)
    codec.fields(groups, " ".join(retained.CATEGORIES))
    fields = "files directories logical allocated"
    total = dict.fromkeys(fields.split(), 0)
    for group in groups.values():
        codec.fields(group, fields)
        for key, value in group.items():
            codec.integer(value, 0, 2**52)
            total[key] += value
    runner = groups["runner"]
    metadata = groups["metadata"]
    require(
        runner["logical"] == archive_bytes
        and runner["files"] == 1
        and runner["directories"] == 0
        and metadata["directories"] == attempts + 1
        and metadata["files"] >= attempts + 1
        and total["files"] + total["directories"] <= retained.LIMIT
        and total["logical"] < 2**53
        and total["allocated"] < 2**53,
        "MEASUREMENT_CONFLICT",
        5,
    )
    return dict(attempts=attempts, groups=groups, **total)


def display(stored: Record, saved: Record, past: list[Allocation] | None) -> Record | None:
    """Only expose checked numbers from the linked deployment, including older summaries."""
    body = stored["body"]
    if stored["binding"] != saved["binding"] or body.get("deployment") != digest(saved["target"]):
        return None
    codec.timestamp(stored["at"])
    error = code(stored["error"])
    if error is not None:
        return dict(at=stored["at"], state="failed", error=error, totals=None)
    legacy = "accounting" not in body
    if not legacy and (
        body["accounting"] != ACCOUNTING
        or past is None
        or not any(
            row.deployment == saved["target"]["folder"]
            and row.measurement is not None
            and row.measurement.allow_credit
            for row in past
        )
    ):
        return None
    totals = body.get("totals")
    checked = None
    if isinstance(totals, dict):
        n = totals.get("attempts")
        if type(n) is int and 0 <= n <= ATTEMPT_LIMIT:
            try:
                checked = _totals(totals.get("groups", {}), n, saved["bytes"])
            except Problem:
                if legacy:
                    checked = dict(attempts=n)
    if not legacy and checked is None:
        return None
    return dict(
        at=stored["at"], state="legacy" if legacy else "measured", error=None, totals=checked
    )


def measurements(
    db: sqlite3.Connection, *, verify_coverage: bool = False
) -> dict[str, Measurement]:
    """Only new, explicitly reviewed measurements can replace workspace estimates."""
    latest: dict[str, Record] = {}
    failed: set[str] = set()
    actor = ledger.actor()
    audit = "SELECT subject,actor,outcome FROM audit WHERE operation=? ORDER BY rowid"
    events = db.execute(audit, ("research-retained",))
    seals = db.execute(audit, (ACCOUNTING,))
    for key, at, host, binding, checksum, body, error in db.execute(
        "SELECT id,at,host,binding,digest,body,error FROM research_observations "
        "WHERE kind='retained' ORDER BY rowid"
    ):
        data = decode(body, "MEASUREMENT_CONFLICT")
        require(
            events.fetchone() == (key, actor, error or "VERIFIED") and digest(data) == checksum,
            "MEASUREMENT_CONFLICT",
            5,
        )
        if "accounting" not in data:
            # Earlier approvals only covered display of the totals.
            continue
        require(
            data["accounting"] == ACCOUNTING
            and seals.fetchone() == (key, actor, digest([key, at, host, binding, checksum, error])),
            "MEASUREMENT_CONFLICT",
            5,
        )
        target = data["deployment"]
        codec.sha(target)
        if error is not None:
            failed.add(target)
        else:
            failed.discard(target)
            latest[target] = dict(host=host, binding=binding, data=data)
    require(events.fetchone() is None and seals.fetchone() is None, "MEASUREMENT_CONFLICT", 5)
    result = {}
    for target, row in latest.items():
        data = row["data"]
        saved = deployment.load(db, data["install"])
        attempts = data["attempts"]
        scope = dict(install=saved, attempts=attempts, reader=data["reader"], accounting=ACCOUNTING)
        require(
            saved["state"] == "VERIFIED"
            and saved["host"] == row["host"]
            and saved["binding"] == row["binding"]
            and digest(saved["target"]) == target
            and saved["proof"]["binding"] == target
            and type(attempts) is dict
            and wire.h("retained", scope) == data["scope"],
            "MEASUREMENT_CONFLICT",
            5,
        )
        totals = _totals(data["totals"]["groups"], len(attempts), saved["bytes"])
        require(encode(totals) == encode(data["totals"]), "MEASUREMENT_CONFLICT", 5)
        if verify_coverage:
            # Admission matches these fingerprints against its own replay in storage_totals.
            # The offline verifier has no candidate set, so replay only the named attempts.
            for attempt, expected in attempts.items():
                match = db.execute(
                    "SELECT id FROM research_runs WHERE attempt=?", (attempt,)
                ).fetchone()
                require(match, "MEASUREMENT_CONFLICT", 5)
                plan, entry = records.load(db, match[0])
                require(
                    plan["contract"]["deployment"] == target
                    and entry["phase"] in records.DONE
                    and records.addressable(entry)
                    and receipt(entry) == expected,
                    "MEASUREMENT_CONFLICT",
                    5,
                )
        result[target] = Measurement(
            frozenset(reference(target, k, v) for k, v in attempts.items()),
            sum(max(g["logical"], g["allocated"]) for g in totals["groups"].values()),
            allow_credit=target not in failed,
        )
    return result


def measure(home: Path, name: str, grant: str, scope: str) -> Record:
    """Caller holds the single writer lock across the recheck and both exchanges."""
    selected = selection(home, name)
    require(wire.h("retained", selected) == scope, "REVIEW_REQUIRED", 3)
    host = controller.target(home, name)
    saved = selected["install"]
    bound = saved["binding"]
    request = dict(
        target=saved["target"],
        proof=saved["proof"],
        attempts=selected["attempts"],
        nonce=codec.identifier(),
    )
    saved_ref = digest(saved["target"])
    try:
        deployment.rpc(home, host, saved, grant, scope, "hello", {})
        raw = access.exchange(
            home, host, grant, "measure", scope, command(), encode(request), timeout=35
        )
        totals = verify(raw, request)
        require(bound == access.endpoint(home, host), "IDENTITY_INVALIDATED", 3)
    except Problem as exc:
        failed = dict(deployment=saved_ref, accounting=ACCOUNTING)
        access.keep(home, host, "retained", bound, failed, exc.code, seal=ACCOUNTING)
        raise
    body = dict(
        accounting=ACCOUNTING,
        deployment=saved_ref,
        scope=scope,
        totals=totals,
        install=saved["target"]["folder"],
        attempts=selected["attempts"],
        reader=selected["reader"],
    )
    access.keep(home, host, "retained", bound, body, seal=ACCOUNTING)
    return totals
