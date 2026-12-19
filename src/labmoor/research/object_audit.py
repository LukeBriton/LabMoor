"""Cross-check a persisted segment with the original download decision and call."""

from __future__ import annotations

import sqlite3

from ..execution import ledger
from ..private import Record, decode, digest, encode, require
from . import protocol as wire


def authorized(db: sqlite3.Connection, part: Record) -> None:
    row = db.execute(
        "SELECT c.host,c.grant_id,c.intent,c.outcome,c.received,c.finished,"
        "g.digest,g.body,g.revoked FROM research_calls c JOIN research_grants g ON g.id=c.grant_id "
        "WHERE c.id=?",
        (part["id"],),
    ).fetchone()
    require(row, "OBJECT_AUTHORITY", 5)
    host, key, raw, result, length, end, stamp, body, revoked = row
    intent, grant = decode(raw), decode(body)
    request = part["request"]
    ref = request["ref"]
    actor = ledger.actor()
    require(
        digest(intent) == part["call"]
        and intent["id"] == part["id"]
        and intent["protocol"] == "object-1"
        and intent["authorization"] == "download"
        and intent["operation"] == "read"
        and intent["grant"] == key
        and result == "TRANSPORT_OK"
        and length == len(encode(part["response"])) + 1 + request["length"]
        and grant["actions"] == ["download"]
        and grant["policy"] == "research-v1"
        and grant["operator"] == actor
        and grant["binding"] == intent["binding"]
        and stamp == digest(grant)
        and grant["scope"] == intent["scope"]
        and grant["issued"] <= intent["at"] <= end < grant["expires"]
        and (revoked is None or end <= revoked)
        and grant["host"] == intent["host"] == host
        and grant["recovery"] == intent["attempt"] == ref["attempt"],
        "OBJECT_AUTHORITY",
        5,
    )
    authorized = db.execute(
        "SELECT id,body FROM research_decisions WHERE digest=?", (grant["authority"],)
    ).fetchone()
    require(authorized, "OBJECT_AUTHORITY", 5)
    decision = decode(authorized[1])
    review = decision["review"]
    operation = review["request"]
    details = operation["details"]
    obj = request["object"]
    object_key = wire.h("object", [ref["submission"], obj["kind"], obj["name"]])
    require(
        digest(decision) == grant["authority"]
        and authorized[0] == review["id"]
        and review["operator"] == actor
        and review["home"] == grant["home"]
        and review["issued"] <= grant["issued"] < review["expires"]
        and decision["until"] == grant["expires"]
        and operation["operation"] == "download"
        and operation["actions"] == grant["actions"]
        and operation["host"] == host
        and operation["recovery"] == grant["recovery"]
        and operation["binding"] == grant["binding"]
        and operation["args"] == dict(run=ref["run"], key=object_key)
        and wire.h("download", details) == operation["scope"] == grant["scope"]
        and details["version"] == request["version"]
        and details["proof"] == request["proof"]
        and details["events"] == request["events"]
        and details["item"] == obj
        and details["submission"] == ref["submission"]
        and details["key"] == object_key
        and details["command"] == intent["program"]
        and details["offset"] <= request["offset"]
        and request["offset"] + request["length"] <= details["offset"] + details["window"]["bytes"],
        "OBJECT_AUTHORITY",
        5,
    )
    for subject, op, value in (
        (part["id"], "research-read", part["call"]),
        (part["id"], "research-transport", "TRANSPORT_OK"),
        (key, "research-authority", stamp),
        (review["id"], "research-decision", grant["authority"]),
    ):
        records = db.execute(
            "SELECT actor,outcome FROM audit WHERE subject=? AND operation=? LIMIT 2", (subject, op)
        ).fetchall()
        require(records == [(actor, value)], "OBJECT_AUTHORITY", 5)
