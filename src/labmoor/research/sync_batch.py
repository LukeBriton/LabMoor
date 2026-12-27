"""Suggest one existing review at a time using only a scoped, offline inventory."""

from __future__ import annotations

from dataclasses import dataclass

from ..private import Record
from . import object_reader, object_transfer, results
from . import protocol as wire


@dataclass(frozen=True)
class Choice:
    item: Record
    action: str
    rank: int
    remaining: int
    window: int


def _choose(item: Record) -> Choice | None:
    # Removing a saved intent takes this object out of recommendations. Reopening the
    # same attempt still allows a deliberate manual review of a stopped transfer.
    if item["stamp"] and not item["saved"]:
        return None
    if item["error"] or item["recovery_error"] or item["last_error"]:
        return None
    replica = item["download"] or {}
    text = item["analysis"]
    if replica.get("error") or (text and text["warning"]):
        return None
    offset = replica.get("offset", 0)
    if item["can_finalize"]:
        return Choice(item, "finalize", 0, 0, 0)
    requested = item["saved"] and not item["verified"]
    if item["can_collect"] and text and (text["offset"] or (requested and not offset)):
        remaining = text["remaining"]
        if remaining is None or text["verified"]:
            return None
        bound = wire.CHUNK * results.COLLECT_ROUNDS
        important = item["kind"] == "log" or item["name"] == "metrics.json"
        rank = 1 if important and remaining <= bound else 2 if remaining <= bound else 3
        return Choice(item, "collect", rank, remaining, min(remaining, bound))
    if item["can_download"] and (requested or offset):
        remaining = item["bytes"] - offset
        if remaining <= 0:
            return None
        bound = object_reader.RANGE * object_transfer.ROUNDS
        return Choice(item, "download", 4, remaining, min(remaining, bound))
    return None


def recommend(items: list[Record]) -> tuple[list[Record], Record | None]:
    """Choose before pagination. No approval, file read, network access or durable intent."""
    eligible = [c for item in items if (c := _choose(item)) is not None]
    if not eligible:
        return [], None
    # Smaller remaining work first within each class. Preserve the original order for ties.
    eligible.sort(key=lambda c: (c.rank, c.remaining))
    first = eligible[0]
    run, attempt = first.item["run"], first.item["attempt"]
    if first.action == "collect":
        selected = [
            choice
            for choice in eligible
            if choice.action == "collect"
            and choice.item["run"] == run
            and choice.item["attempt"] == attempt
        ][:3]
    else:
        selected = [first]
    return [choice.item for choice in selected], dict(
        run=run,
        attempt=attempt,
        action=first.action,
        network=first.action != "finalize",
        bytes=sum(choice.window for choice in selected),
    )
