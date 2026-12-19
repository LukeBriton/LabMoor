"""Only closed, expiring, explicitly reviewed data may cross the local tool boundary."""

from __future__ import annotations

import math
import os
from datetime import timedelta
from pathlib import Path

from .. import state
from ..execution import codec, ledger
from ..private import Record, decode, digest, encode, require
from ..scheduling import spec
from ..snapshot import policy

LIMIT = 8
MAX_BYTES = 16384
TTL = timedelta(hours=1)
RATES = frozenset(
    (
        "accuracy acc uar f1 precision recall auc test_accuracy val_accuracy validation_accuracy"
    ).split()
)
FIELDS = RATES | frozenset(
    "loss train_loss validation_loss val_loss test_loss eval_loss mae mse rmse".split()
)
STATES = frozenset("REJECTED SUCCEEDED FAILED CANCELLED NOT_SENT UNKNOWN STARTING RUNNING".split())
PHASES = frozenset(
    "PREPARING IN_FLIGHT AMBIGUOUS OBSERVED SUCCEEDED FAILED CANCELLED REJECTED NOT_SENT".split()
)
SCORES = frozenset("OMITTED NOT_SUCCESSFUL MISSING CONFLICT MULTIPLE REPORTED".split())


def owner(home: Path) -> str:
    return digest(["brief-owner", str(home.absolute()), ledger.actor()])


def number(key: str, value: object) -> bool:
    return (
        type(value) in (int, float)
        and isinstance(value, (int, float))
        and -1e15 < value < 1e15
        and math.isfinite(value)
        and (key not in RATES or 0 <= value <= 1)
    )


def validate(row: Record, index: int) -> None:
    codec.fields(
        row,
        "index phase execution observed_at reconcile verified_files remote_checkpoints "
        "unavailable score_status scores",
    )
    codec.integer(row["index"], index, index)
    if row["observed_at"] is not None:
        codec.timestamp(row["observed_at"])
    for key in ("verified_files", "remote_checkpoints", "unavailable"):
        codec.integer(row[key], 0, 18)
    scores = row["scores"]
    require(
        row["phase"] in PHASES
        and row["execution"] in STATES
        and type(row["reconcile"]) is bool
        and row["score_status"] in SCORES
        and type(scores) is dict
        and set(scores) <= FIELDS
        and all(number(k, v) for k, v in scores.items())
        and bool(scores) == (row["score_status"] == "REPORTED")
        and (not scores or row["execution"] == "SUCCEEDED"),
        "INVALID_BRIEF",
        3,
    )


def visible(data: Record, home: Path) -> Record:
    codec.fields(data, "version owner scope created expires items")
    codec.sha(data["scope"])
    codec.integer(data["version"], 1, 1)
    codec.timestamp(data["created"])
    codec.timestamp(data["expires"])
    start, end = spec.timestamp(data["created"]), spec.timestamp(data["expires"])
    require(start + TTL == end and start <= state.now() < end, "BRIEF_EXPIRED", 3)
    items = data["items"]
    require(
        data["owner"] == owner(home) and type(items) is list and 1 <= len(items) <= LIMIT,
        "INVALID_BRIEF",
        3,
    )
    for i, item in enumerate(items, 1):
        validate(item, i)
    return dict(created=data["created"], expires=data["expires"], items=items)


def folder(home: Path) -> Path:
    return home.absolute() / "research" / "briefs"


def load(home: Path, key: str) -> Record:
    codec.sha(key)
    path = folder(home)
    policy.tree(path)
    closed = path / (key + ".closed")
    require(not os.path.lexists(closed), "BRIEF_CLOSED", 3)
    raw = policy.stable(path / (key + ".json"), MAX_BYTES)
    data = decode(raw, "INVALID_BRIEF")
    require(digest(data) == key and encode(data) == raw, "INVALID_BRIEF", 3)
    result = visible(data, home)
    require(not os.path.lexists(closed), "BRIEF_CLOSED", 3)
    return result
