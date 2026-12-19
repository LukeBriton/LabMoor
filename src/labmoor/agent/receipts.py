"""Small, ordered records in the controller audit. Never persist a sharing key here."""

from __future__ import annotations

import sqlite3

from ..execution import codec, ledger
from ..private import Record, decode, digest, encode, require

DRAFT = "agent-draft-v1"
REQUEST = "agent-request-v1"
DECISION = "agent-decision-v1"
LIMIT = 8


def handle(key: str) -> str:
    return digest(["model-share-v1", key])


def history(db: sqlite3.Connection, key: str, operation: str) -> list[Record]:
    limit = LIMIT * 2 if operation == DECISION else LIMIT
    rows = db.execute(
        "SELECT actor,outcome FROM audit WHERE subject=? AND operation=? ORDER BY rowid LIMIT ?",
        (handle(key), operation, limit + 1),
    )
    actor = ledger.actor()
    result = []
    for i, (owner, raw) in enumerate(rows, 1):
        require(
            owner == actor and i <= limit and type(raw) is str and len(raw) <= 1024,
            "AGENT_HISTORY",
            5,
        )
        item = decode(raw.encode(), "AGENT_HISTORY")
        codec.fields(item, "body stamp")
        body = item["body"]
        require(
            type(body) is dict and item["stamp"] == digest([key, operation, i, body]),
            "AGENT_HISTORY",
            5,
        )
        result.append(body)
    return result


def save(db: sqlite3.Connection, key: str, operation: str, body: Record) -> int:
    i = len(history(db, key, operation)) + 1
    require(i <= (LIMIT * 2 if operation == DECISION else LIMIT), "SHARE_LIMIT", 3)
    raw = encode(dict(body=body, stamp=digest([key, operation, i, body])))
    require(len(raw) <= 1024, "AGENT_HISTORY", 5)
    ledger.audit(db, handle(key), operation, raw.decode("ascii"))
    return i
