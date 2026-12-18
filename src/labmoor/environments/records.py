"""Private, immutable operation records. Single trusted controller."""

from pathlib import Path

from ..execution.ledger import actor
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot.policy import durable, folder, publish, stable
from .spec import SHA, match

LIMIT = 1024 * 1024


def save(store: Path, kind: str, body: Record) -> str:
    data = dict(schema=1, actor=actor(), kind=kind, body=body)
    key = digest(data)
    raw = encode(data)
    require(len(raw) <= LIMIT, "RECORD_LIMIT")
    path = folder(store, kind) / (key + ".json")
    publish(path, raw)
    require(stable(path, LIMIT) == raw, "PERSISTENCE", 5)
    return key


def load(store: Path, kind: str, key: str) -> Record:
    match(key, SHA)
    raw = stable(store / kind / (key + ".json"), LIMIT)
    data = decode(raw)
    require(
        raw == encode(data)
        and digest(data) == key
        and data.get("schema") == 1
        and data.get("kind") == kind
        and data.get("actor") == actor()
        and isinstance(data.get("body"), dict),
        "INVALID_RECORD",
        3,
    )
    return dict(data["body"])


def consume(store: Path, key: str) -> None:
    parent = folder(store, "consumed")
    try:
        (parent / match(key, SHA)).mkdir(mode=0o700)
    except FileExistsError as exc:
        raise Problem("APPROVAL_CLOSED", 3) from exc
    durable(parent)
