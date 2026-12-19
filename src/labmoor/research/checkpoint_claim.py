"""Optional producer evidence from the same Attempt's verified metrics artifact."""

from __future__ import annotations

import re
import sqlite3

from ..private import Problem, Record, decode, require
from . import measurement, results

FIELD = "labmoor_checkpoints_v1"
METRICS = "metrics.json"


def declared(raw: bytes, name: str, size: int) -> str | None:
    if not raw or len(raw) > measurement.LIMIT:
        return None
    try:
        report = decode(raw)
    except Problem:
        # Other formats are valid artifacts but supply no usable JSON declaration.
        return None

    table = report.get(FIELD, {})
    require(type(table) is dict, "CHECKPOINT_DECLARATION", 5)
    claims = [table[name]] if name in table else []
    if name == "head.pt" and report.get("validation") == "synthetic-head-v1":
        claims.append(
            dict(bytes=report.get("checkpoint_bytes"), sha256=report.get("checkpoint_sha256"))
        )

    expected: str | None = None
    for claim in claims:
        require(
            type(claim) is dict
            and set(claim) == {"bytes", "sha256"}
            and type(claim["bytes"]) is int
            and isinstance(claim["sha256"], str)
            and re.fullmatch("[0-9a-f]{64}", claim["sha256"]),
            "CHECKPOINT_DECLARATION",
            5,
        )
        require(
            claim["bytes"] == size and expected in (None, claim["sha256"]),
            "CHECKPOINT_MISMATCH",
            5,
        )
        expected = claim["sha256"]
    return expected


def expected(db: sqlite3.Connection, entry: Record, item: Record) -> str | None:
    if item["kind"] != "checkpoint":
        return None
    cursor = entry["copies"].get(METRICS)
    if not cursor or not cursor["verified"] or cursor["offset"] > measurement.LIMIT:
        return None
    raw = results.content(db, entry, METRICS)
    return declared(raw, item["name"], item["bytes"])


def compare(reference: str | None, checksum: str) -> None:
    require(reference in (None, checksum), "CHECKPOINT_MISMATCH", 5)
