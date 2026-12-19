"""Separate system-only operator receipts from allocation and deployment evidence."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .. import state, transport
from ..execution import codec, ledger
from ..inventory import Host
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy

SCOPE = dict(system=True, gpu=False, envs=[])
WINDOW = 48
ERRORS = (
    OSError,
    Problem,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def _pair(db: sqlite3.Connection, home: Path, key: str) -> tuple[Record, Record]:
    codec.uuid(key)
    directory = home.absolute() / "direct-reviews"
    request = decode(policy.stable(directory / (key + ".json"), 32768))
    result = decode(policy.stable(directory / (key + ".result.json"), 4096))
    codec.fields(request, "id created expires approved review")
    codec.fields(
        result, "id review closed inspection permit" + (" hint" if "hint" in result else "")
    )
    review = request["review"]
    actor = ledger.actor()
    rows = db.execute(
        "SELECT at,actor,operation,outcome FROM audit WHERE subject=? AND operation IN "
        "('direct-operator-request','direct-operator-result') ORDER BY rowid LIMIT 3",
        (key,),
    ).fetchall()
    require(
        len(rows) == 2
        and rows[0][1:] == (actor, "direct-operator-request", digest(request))
        and rows[1][1:] == (actor, "direct-operator-result", digest(result)),
        "INVALID_EVIDENCE",
        5,
    )
    for at in (
        request["created"],
        request["approved"],
        request["expires"],
        rows[0][0],
        result["closed"],
        rows[1][0],
    ):
        codec.timestamp(at)
    require(
        request["created"] <= request["approved"] <= rows[0][0] < request["expires"]
        and rows[0][0] <= result["closed"] <= rows[1][0] <= state.now().isoformat()
        and datetime.fromisoformat(request["expires"]) - datetime.fromisoformat(request["created"])
        == timedelta(seconds=90),
        "INVALID_EVIDENCE",
        5,
    )
    require(
        request["id"] == result["id"] == key
        and result["review"] == digest(request)
        and result["permit"] is False
        and result["inspection"] in ("SYSTEM_OK", "INSPECTION_FAILED")
        and review["home"] == str(home.absolute())
        and review["operator"] == actor
        and review["channel"] == "external"
        and review["attempts"] == 1
        and review["timeout"] == 20
        and encode(review["scope"]) == encode(SCOPE)
        and review["stdin"] == policy.hash_bytes(encode(SCOPE)),
        "INVALID_EVIDENCE",
        5,
    )
    return review, result


def recent(db: sqlite3.Connection, home: Path) -> dict[str, tuple[Record, Record]]:
    """Losing a recent result cannot make an older check look like the latest success."""
    found: dict[str, tuple[Record, Record]] = {}
    rows = db.execute(
        "SELECT subject FROM audit WHERE operation='direct-operator-request' "
        "ORDER BY rowid DESC LIMIT ?",
        (WINDOW,),
    )
    for (key,) in rows:
        try:
            request, result = _pair(db, home, key)
            found.setdefault(request["host"], (request, result))
        except ERRORS:
            break
    return found


def inspection(
    home: Path, host: Host, install: Record, pair: tuple[Record, Record] | None
) -> Record | None:
    if not pair:
        return None
    try:
        review, result = pair
        require(
            review["host"] == host.id
            and host.mode == "external-overlay"
            and review["preview"]["profile"] == host.profile
            and review["binding"] == install["binding"]
            and review["original"] == digest(install)
            and review["argv"] == digest(transport.invocation(host))
            and not os.path.lexists(state.record_path(home, host, "permit")),
            "INVALID_EVIDENCE",
            5,
        )
        return dict(at=result["closed"], outcome=result["inspection"])
    except ERRORS:
        return None


def changes(install: Record, report: Record) -> list[str]:
    issues = []
    previous, now = install["node"], report["node"]
    if previous != now:
        issues.append("BOOT_CHANGED" if previous.get("boot") != now.get("boot") else "NODE_CHANGED")
    root = report["storage"]
    if not root["ok"]:
        issues.append("STORAGE_UNVERIFIED")
    elif install["target"]["storage"] != digest(root["result"]["path"]):
        issues.append("STORAGE_CHANGED")
    return issues


def newer_success(row: Record, path: Record) -> bool:
    return bool(
        row["state"] == "UNREACHABLE"
        and row["failed_at"]
        and path["state"] == "OK"
        and path["last_ok"]
        and path["last_ok"] > row["failed_at"]
    )


def conflicts(db: sqlite3.Connection, install: Record) -> list[str]:
    """Look back to the installation survey. A failed refresh cannot clear known drift."""
    host, binding = install["host"], install["binding"]
    baseline = db.execute(
        "SELECT rowid,digest,body FROM research_observations "
        "WHERE host=? AND binding=? AND kind='survey' AND id=? AND error IS NULL",
        (host, binding, install["survey"]),
    ).fetchone()
    require(baseline, "CORRUPT_OBSERVATION", 5)
    assert baseline
    before = decode(baseline[2], "CORRUPT_OBSERVATION")
    require(baseline[1] == digest(before), "CORRUPT_OBSERVATION", 5)
    rows = db.execute(
        "SELECT id,digest,body FROM research_observations "
        "WHERE host=? AND binding=? AND kind='survey' AND error IS NULL AND rowid>? "
        "ORDER BY rowid DESC",
        (host, binding, baseline[0]),
    )
    for key, stamp, raw in rows:
        data = decode(raw, "CORRUPT_OBSERVATION")
        checked = db.execute(
            "SELECT outcome FROM audit WHERE subject=? AND operation='research-survey' LIMIT 2",
            (key,),
        ).fetchall()
        require(
            checked == [("VERIFIED",)] and digest(data) == stamp,
            "CORRUPT_OBSERVATION",
            5,
        )
        try:
            report = data["report"]
            storage = report["storage"]
            complete = storage["ok"] is True
            same_root = complete and (
                data["scope"] == before["scope"]
                or storage["result"]["path"]["physical"] == install["target"]["root"]
            )
            if same_root:
                return changes(install, report)
            if report["node"] != install["node"]:
                # A separate root does not give evidence about the original mount.
                return [
                    "BOOT_CHANGED"
                    if report["node"]["boot"] != install["node"]["boot"]
                    else "NODE_CHANGED"
                ]
        except (AttributeError, KeyError, TypeError) as exc:
            raise Problem("CORRUPT_OBSERVATION", 5) from exc
    return []


def require_original(db: sqlite3.Connection, install: Record) -> None:
    require(not conflicts(db, install), "DEPLOYMENT_DRIFT", 3)
