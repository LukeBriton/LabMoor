"""Explicit read-only reconciliation through a separately approved SSH endpoint."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec, ledger
from ..inventory import Host
from ..private import Problem, Record, decode, digest, require
from . import (
    access,
    connections,
    control,
    deployment,
    offline,
    records,
    requalification,
    route_registry,
    verification,
)
from . import protocol as wire

START = "route-start-v1"
HELLO = "route-hello-v1"
OK = "route-reconciled-v1"
TIMEOUT = "route-timeout-v1"
BLOCKED = "route-blocked-v1"
STATES = {
    START: "INCOMPLETE",
    HELLO: "INCOMPLETE",
    OK: "VERIFIED",
    TIMEOUT: "TIMEOUT",
    BLOCKED: "BLOCKED",
}


def channel(key: str) -> str:
    # Not a valid inventory alias. Keep the primary route's timeline separate.
    codec.sha(key)
    return "route:" + key


def authority(via: Record) -> str:
    codec.fields(
        via, "key run attempt state submission deployment primary alternate prior network priority"
    )
    codec.uuid(via["run"])
    codec.uuid(via["attempt"])
    for k in ("key", "state", "submission", "deployment", "primary", "alternate", "prior"):
        codec.sha(via[k])
    codec.integer(via["priority"], 1, 99)
    require(via["network"] in route_registry.NETWORKS, "INVALID_ROUTE", 3)
    return wire.h("route-status-1", via)


def last(db: sqlite3.Connection, key: str) -> Record:
    """Verify the last approval, stage ordering and transport audit before using a route."""
    rows = db.execute(
        "SELECT at,actor,operation,outcome FROM audit WHERE subject=? "
        "AND operation IN (?,?,?,?,?) ORDER BY rowid DESC LIMIT 4",
        (key, *STATES),
    ).fetchall()
    channel_id = channel(key)
    if not rows:
        require(
            not db.execute(
                "SELECT 1 FROM research_calls WHERE host=? LIMIT 1", (channel_id,)
            ).fetchone(),
            "ROUTE_HISTORY",
            5,
        )
        return dict(
            at=None, state="UNTESTED", stamp=digest(None), grant=None, stage=None, attempt=None
        )
    at, owner, action, grant = rows[0]
    codec.timestamp(at)
    require(owner == ledger.actor(), "ROUTE_HISTORY", 5)
    found = db.execute("SELECT digest,body FROM research_grants WHERE id=?", (grant,)).fetchone()
    require(found, "ROUTE_HISTORY", 5)
    assert found
    item = decode(found[1])
    via = item["via"]
    require(
        digest(item) == found[0]
        and item["operator"] == owner
        and via["key"] == key
        and authority(via) == item["scope"]
        and item["policy"] == "route-status-1"
        and item["recovery"] == via["attempt"]
        and item["actions"] == ["hello", "status"]
        and item["binding"] == via["primary"],
        "ROUTE_HISTORY",
        5,
    )
    approval = db.execute(
        "SELECT body FROM research_decisions WHERE digest=?", (item["authority"],)
    ).fetchone()
    require(approval, "ROUTE_HISTORY", 5)
    assert approval
    decision = decode(approval[0])
    req = decision["review"]["request"]
    require(
        digest(decision) == item["authority"]
        and req["details"]["via"] == via
        and req["scope"] == item["scope"]
        and req["operation"] == "route-status"
        and req["host"] == item["host"]
        and req["recovery"] == via["attempt"]
        and decision["review"]["operator"] == owner,
        "ROUTE_HISTORY",
        5,
    )
    path: list[str] = []
    previous = None
    for when, actor, stage, identifier in rows:
        if identifier != grant:
            previous = (when, actor, stage, identifier)
            break
        codec.timestamp(when)
        require(actor == owner and when <= at, "ROUTE_HISTORY", 5)
        path.insert(0, stage)
    valid = (
        [START],
        [START, HELLO],
        [START, HELLO, OK],
        [START, BLOCKED],
        [START, TIMEOUT],
        [START, HELLO, TIMEOUT],
        [START, HELLO, BLOCKED],
    )
    require(path in valid and digest(previous) == via["prior"], "ROUTE_HISTORY", 5)
    if HELLO in path:
        calls = db.execute(
            "SELECT id,grant_id,intent,outcome,finished FROM research_calls "
            "WHERE grant_id=? ORDER BY rowid LIMIT 3",
            (grant,),
        ).fetchall()
        required = ["hello", "status"] if action == OK else ["hello"]
        require(len(required) <= len(calls) <= 2, "ROUTE_HISTORY", 5)
        for kind, call in zip(required, calls[: len(required)], strict=True):
            evidence = decode(call[2])
            require(
                connections.point(db, channel_id, call)[0] == "OK"
                and evidence["operation"] == kind
                and evidence["protocol"] == "route-status-1"
                and evidence["endpoint"] == via["alternate"]
                and evidence["scope"] == item["scope"]
                and evidence["attempt"] == via["attempt"],
                "ROUTE_HISTORY",
                5,
            )
    return dict(
        at=at,
        state=STATES[action],
        stamp=digest(rows[0]),
        grant=grant,
        stage=action,
        attempt=via["attempt"],
    )


def listing(home: Path, db: sqlite3.Connection, plan: Record) -> list[Record]:
    install = deployment.load(db, plan["deployment"])
    deployment.association(plan, install)
    rows = []
    for key, item in route_registry.entries(db, home).items():
        if item["deployment"] != digest(install):
            continue
        history = last(db, key)
        link = connections.history(db, channel(key))
        rows.append(
            dict(
                key=key,
                network=item["network"],
                priority=item["priority"],
                state="RETIRED" if item["retired"] else history["state"],
                at=history["at"],
                same_attempt=history["attempt"] == plan["attempt"],
                transport=link["state"],
                last_ok=link["last_ok"],
                last_failed=link["last_failed"],
                current="UNKNOWN",
            )
        )
    return sorted(rows, key=lambda r: (r["state"] == "RETIRED", r["priority"], r["key"]))


def inspect(home: Path, run: str) -> Record:
    codec.uuid(run)
    with offline.view(home) as db:
        plan, _ = records.load(db, run)
        return dict(run=run, attempt=plan["attempt"], items=listing(home, db, plan))


def selection(
    home: Path, db: sqlite3.Connection, key: str, plan: Record, entry: Record, install: Record
) -> Record:
    codec.sha(key)
    require(entry["phase"] not in ("PREPARING", "NOT_SENT"), "NOT_SUBMITTED", 3)
    deployment.association(plan, install)
    verification.archive(home, install)
    route_registry.resolve(home, db, key, install)
    item = route_registry.stored(home, key)
    history = last(db, key)
    require(history["state"] in ("UNTESTED", "VERIFIED", "TIMEOUT"), "ROUTE_BLOCKED", 3)
    return dict(
        key=key,
        run=plan["run"],
        attempt=plan["attempt"],
        state=digest(entry),
        submission=entry["submission_digest"],
        prior=history["stamp"],
        **{k: item[k] for k in ("deployment", "primary", "alternate", "network", "priority")},
    )


def destination(
    home: Path,
    db: sqlite3.Connection,
    grant: Record,
    grant_id: str,
    action: str,
    command: str,
    payload: bytes,
    *,
    started: str | None = None,
) -> Host:
    """Recheck both bindings, the original reference, RPC frame and exact sequence before SSH."""
    via = grant["via"]
    require(
        authority(via) == grant["scope"]
        and action in ("hello", "status")
        and grant["recovery"] == via["attempt"]
        and grant["actions"] == ["hello", "status"],
        "RECOVERY_ONLY",
        3,
    )
    plan, entry = records.load(db, via["run"])
    install = deployment.load(db, plan["deployment"])
    deployment.association(plan, install)
    requalification.require_original(db, install)
    require(
        plan["attempt"] == via["attempt"]
        and digest(entry) == via["state"]
        and entry["submission_digest"] == via["submission"]
        and digest(install) == via["deployment"]
        and via["primary"] == install["binding"] == grant["binding"],
        "REVIEW_REQUIRED",
        3,
    )
    host = route_registry.resolve(home, db, via["key"], install)
    require(
        command == deployment.command()
        and route_registry.stored(home, via["key"])["alternate"] == via["alternate"],
        "ROUTE_CHANGED",
        3,
    )
    prefix = deployment.header("rpc", install["target"], install["proof"])
    require(payload.startswith(prefix), "RECOVERY_ONLY", 3)
    msg = wire.parse(payload[len(prefix) :], wire.CONTROL)
    require(
        wire.operation(msg) == action
        and (action == "hello" or msg["body"] == dict(ref=wire.reference(entry["submission"]))),
        "RECOVERY_ONLY",
        3,
    )
    latest = last(db, via["key"])
    require(
        latest["grant"] == grant_id and latest["stage"] == (START if action == "hello" else HELLO),
        "APPROVAL_CLOSED",
        3,
    )
    prior = list(
        db.execute(
            "SELECT id,intent,outcome FROM research_calls WHERE grant_id=? ORDER BY rowid LIMIT 3",
            (grant_id,),
        )
    )
    if started is not None:
        require(prior and prior[-1][0] == started and prior[-1][2] is None, "APPROVAL_CLOSED", 3)
        prior.pop()
    if action == "status":
        require(len(prior) == 1 and prior[0][2] == "TRANSPORT_OK", "APPROVAL_CLOSED", 3)
        hello = decode(prior.pop()[1])
        require(
            hello["operation"] == "hello"
            and hello["scope"] == grant["scope"]
            and hello["host"] == channel(via["key"]),
            "APPROVAL_CLOSED",
            3,
        )
    require(not prior, "APPROVAL_CLOSED", 3)
    return host


def recover(home: Path, request: Record, grant: str) -> Record:
    """Never write alternate failures into the original Attempt or resubmit."""
    via = request["details"]["via"]
    key = via["key"]
    run = via["run"]
    attempt = via["attempt"]
    scope = authority(via)
    require(
        scope == request["scope"] and request["operation"] == "route-status", "RECOVERY_ONLY", 3
    )
    with access.writer(home):
        with records.transaction(home) as db:
            plan, entry = records.load(db, run)
            install = deployment.load(db, plan["deployment"])
            require(via == selection(home, db, key, plan, entry, install), "REVIEW_REQUIRED", 3)
            host = deployment.recovery_target(home, db, install)
            approval = access.check(db, home, host, grant, "hello", scope, attempt, 95)
            require(approval.get("via") == via, "APPROVAL_MISMATCH", 3)
            ledger.audit(db, key, START, grant)
        outcome = BLOCKED
        try:
            deployment.rpc(home, host, install, grant, scope, "hello", {}, attempt=attempt)
            with records.transaction(home) as db:
                ledger.audit(db, key, HELLO, grant)
            body = dict(ref=wire.reference(entry["submission"]))
            status = deployment.rpc(
                home, host, install, grant, scope, "status", body, attempt=attempt
            )
            result = control.record(home, run, status, "status")
            outcome = OK
            return result
        except Problem as exc:
            if exc.code == "SSH_TIMEOUT":
                outcome = TIMEOUT
            raise
        finally:
            with records.transaction(home) as db:
                ledger.audit(db, key, outcome, grant)


def projection(home: Path, db: sqlite3.Connection, plan: Record) -> list[Record] | None:
    """Corrupt route evidence cannot hide the original experiment or its local files."""
    try:
        if not db.execute(
            "SELECT 1 FROM audit WHERE operation=? LIMIT 1", (route_registry.REGISTER,)
        ).fetchone():
            return []
        return listing(home, db, plan)
    except (
        Problem,
        OSError,
        sqlite3.Error,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        return None
