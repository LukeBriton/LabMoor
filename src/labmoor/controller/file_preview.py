"""Bounded, temporary browser previews. No persistent storage or job authority."""

from __future__ import annotations

import base64
import re
import time
from dataclasses import dataclass, field

from ..private import Problem, Record, digest, require
from ..snapshot.policy import hash_bytes
from . import lightning_csv, series, series_codec, tensorboard_events, trainer_history
from .identity import fields, identifier, new_id, number

FEATURE = "metrics-preview-1"
ACTIONS = {"file-preview-" + op for op in ("start", "append", "read", "drop")}
SECONDS = 180
MAX_ACTIVE = 2
CHUNK = series.CHUNK
CLOSED = "PREVIEW_CLOSED"
CHANGED = "PREVIEW_CHANGED"
_LIMITS = {
    "csv": series_codec.MAX_BYTES,
    "jsonl": series_codec.MAX_BYTES,
    "trainer": trainer_history.MAX_SOURCE,
    "lightning": lightning_csv.MAX_SOURCE,
    "event-catalog": tensorboard_events.MAX_SOURCE,
    "tensorboard": tensorboard_events.MAX_SOURCE,
}
_RESTART_BOUNDS = {
    "trainer": (2, trainer_history.MAX_RECORDS),
    "lightning": (3, lightning_csv.MAX_RECORDS + 1),
    "tensorboard": (2, tensorboard_events.MAX_RECORDS),
}


@dataclass(repr=False)
class _Pending:
    deadline: float
    kind: str
    size: int
    sha256: str
    starts: list[int]
    mappings: list[str] | None
    omit_zero_lr: bool
    buffer: bytearray = field(default_factory=bytearray)
    files: dict[str, bytes] = field(default_factory=dict)
    reviewed: str | None = None

    def finish(self) -> Record:
        raw = bytes(self.buffer)
        self.buffer.clear()
        require(hash_bytes(raw) == self.sha256, CHANGED, 3)
        if self.kind == "trainer":
            result, self.files = trainer_history.convert(
                raw, self.starts, omit_zero_lr=self.omit_zero_lr
            )
        elif self.kind == "event-catalog":
            result = tensorboard_events.catalog(raw)
        elif self.kind == "tensorboard":
            result, self.files = tensorboard_events.convert(
                raw, self.starts, mappings=self.mappings, omit_zero_lr=self.omit_zero_lr
            )
        elif self.kind == "lightning":
            result, self.files = lightning_csv.convert(
                raw, self.starts, mappings=self.mappings, omit_zero_lr=self.omit_zero_lr
            )
        else:
            points = series_codec.parse(raw, self.kind)
            result = dict(
                format="series-input-1",
                source=dict(
                    type=self.kind, size=self.size, sha256=self.sha256, records=len(points)
                ),
                groups=trainer_history._groups(points),
            )
            result["digest"] = digest(result)
        self.reviewed = result["digest"]
        return result

    def part(self, args: Record) -> Record:
        fields(args, "id digest part offset")
        require(self.reviewed is not None and self.reviewed == args["digest"], CHANGED, 3)
        part = args["part"]
        require(part in ("output", "provenance"), "INVALID_REQUEST")
        name = trainer_history.OUTPUT if part == "output" else trainer_history.INDEX
        content = self.files[name]
        offset = number(args["offset"], 0, len(content) - 1)
        require(offset % CHUNK == 0, CHANGED, 3)
        block = content[offset : offset + CHUNK]
        end = offset + len(block)
        return dict(
            part=part,
            offset=offset,
            data=base64.b64encode(block).decode("ascii"),
            next=end if end < len(content) else None,
        )


def _begin(args: Record, now: float) -> _Pending:
    fields(args, "kind size sha256 restart_at mappings omit_zero_lr")
    kind = args["kind"]
    require(type(kind) is str and kind in _LIMITS, "INVALID_REQUEST")
    size = number(args["size"], 1, _LIMITS[kind])
    sha = args["sha256"]
    require(type(sha) is str and re.fullmatch("[0-9a-f]{64}", sha), "SERIES_DIGEST")
    starts = args["restart_at"]
    first, last = _RESTART_BOUNDS.get(kind, (1, 0))
    mappings = args["mappings"]
    omit = args["omit_zero_lr"]
    require(
        type(omit) is bool
        and type(starts) is list
        and len(starts) < series_codec.MAX_GROUPS
        and all(type(v) is int and first <= v <= last for v in starts)
        and starts == sorted(set(starts)),
        "INVALID_REQUEST",
    )
    if mappings is not None:
        max_mappings = (
            tensorboard_events.MAX_TAGS if kind == "tensorboard" else lightning_csv.MAX_COLUMNS
        )
        require(
            kind in ("lightning", "tensorboard")
            and type(mappings) is list
            and 0 < len(mappings) <= max_mappings
            and all(type(v) is str and 0 < len(v) <= 32 for v in mappings),
            "INVALID_REQUEST",
        )
    if kind in ("csv", "jsonl", "event-catalog"):
        require(not starts and not omit, "INVALID_REQUEST")
    return _Pending(
        now + SECONDS, kind, size, sha, list(starts), list(mappings) if mappings else None, omit
    )


class Previews:
    """One workbench association. Serialized by the same guard as pairing replacement."""

    def __init__(self) -> None:
        self._items: dict[str, _Pending] = {}

    def clear(self) -> None:
        self._items.clear()

    def expire(self) -> None:
        now = time.monotonic()
        for key, item in list(self._items.items()):
            if now >= item.deadline:
                del self._items[key]

    def handle(self, action: str, args: Record) -> Record:
        require(type(args) is dict and action in ACTIONS, "INVALID_REQUEST")
        self.expire()
        if action == "file-preview-start":
            require(len(self._items) < MAX_ACTIVE, "PREVIEW_LIMIT")
            item = _begin(args, time.monotonic())
            key = new_id()
            require(key not in self._items, "PREVIEW_LIMIT")
            self._items[key] = item
            return dict(id=key, chunk=CHUNK, seconds=SECONDS)
        key = identifier(args.get("id"))
        pending = self._items.get(key)
        if pending is None:
            raise Problem(CLOSED, 3)
        if action == "file-preview-drop":
            fields(args, "id")
            del self._items[key]
            return dict(closed=True)
        if action == "file-preview-read":
            return pending.part(args)
        fields(args, "id offset data")
        offset = number(args["offset"], 0, pending.size - 1)
        require(pending.reviewed is None and offset == len(pending.buffer), CHANGED, 3)
        block = series._unpack(args["data"])
        require(len(block) == min(CHUNK, pending.size - offset), CHANGED, 3)
        pending.buffer.extend(block)
        if len(pending.buffer) < pending.size:
            return dict(received=len(pending.buffer), preview=None)
        # No retained source on error or after parsing. Keep only reviewed derived bytes.
        del self._items[key]
        preview = pending.finish()
        require(time.monotonic() < pending.deadline, CLOSED, 3)
        if pending.files:
            self._items[key] = pending
        return dict(received=pending.size, preview=preview)
