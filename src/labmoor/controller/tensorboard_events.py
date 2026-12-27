"""Interpret one bounded TensorBoard stream as explicit, traceable measurement rows."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from ..private import Record, digest, encode, require
from ..snapshot.policy import hash_bytes
from . import series_codec, tensorboard_wire, trainer_history

FORMAT = "tensorboard-scalars-1"
CATALOG = "tensorboard-catalog-1"
MAX_SOURCE = tensorboard_wire.MAX_SOURCE
MAX_RECORDS = tensorboard_wire.MAX_RECORDS
MAX_TAGS = tensorboard_wire.MAX_TAGS
MAX_INDEX = 8 * 1024**2
OUTPUT = trainer_history.OUTPUT
INDEX = trainer_history.INDEX
_MAP = re.compile(r"([1-9][0-9]{0,2}):([a-z]+):([a-z0-9_]+)")
_MAPPING_ERROR = "TENSORBOARD_MAPPING"
_LIMIT = "TENSORBOARD_LIMIT"
_RESTART = "TENSORBOARD_RESTART"
Target = tuple[str, str]


def _defaults() -> dict[bytes, Target]:
    names: dict[bytes, Target] = {}
    for split in series_codec.SPLITS:
        for metric in (*series_codec.METRICS, "acc"):
            for name in (
                f"{split}/{metric}",
                f"{split}_{metric}",
                f"{metric}/{split}",
                f"{metric.capitalize()}/{split}",
                f"step/split_{split}/{metric}",
            ):
                names[name.encode("ascii")] = (split, "accuracy" if metric == "acc" else metric)
            if split == "val":
                for label in ("validation", "valid"):
                    names[f"step/split_{label}/{metric}".encode("ascii")] = (
                        split,
                        "accuracy" if metric == "acc" else metric,
                    )
    names[b"lr"] = ("train", "lr")
    return names


_DEFAULTS = _defaults()


def _mappings(mappings: list[str] | None) -> dict[int, Target] | None:
    if mappings is None:
        return None
    require(type(mappings) is list and 0 < len(mappings) <= MAX_TAGS, _MAPPING_ERROR)
    result: dict[int, Target] = {}
    for value in mappings:
        require(type(value) is str and len(value) <= 32, _MAPPING_ERROR)
        match = _MAP.fullmatch(value)
        require(match, _MAPPING_ERROR)
        assert match
        position, split, metric = match.groups()
        tag = int(position)
        require(
            tag <= MAX_TAGS
            and tag not in result
            and split in series_codec.SPLITS
            and metric in series_codec.METRICS
            and (split, metric) not in result.values(),
            _MAPPING_ERROR,
        )
        result[tag] = (split, metric)
    return result


@dataclass
class _Tags:
    entries: dict[bytes, Record] = field(default_factory=dict, repr=False)
    records: int = 0
    events: int = 0
    values: int = 0

    def see(self, frame: tensorboard_wire.Frame) -> None:
        self.records += 1
        if not frame.summary and frame.number != 1:
            self.events += 1
        self.values += frame.ignored
        for value in frame.values:
            key = value.tag
            if key not in self.entries:
                require(len(self.entries) < MAX_TAGS, _LIMIT)
                self.entries[key] = dict(
                    tag=len(self.entries) + 1,
                    sha256=hash_bytes(key),
                    name=key.decode("ascii") if key in _DEFAULTS else None,
                    count=0,
                    first=frame.number,
                    last=frame.number,
                )
            item = self.entries[key]
            item["count"] += 1
            item["last"] = frame.number

    def source(self, data: bytes) -> Record:
        return dict(
            size=len(data), sha256=hash_bytes(data), records=self.records, tags=len(self.entries)
        )


def catalog(data: bytes) -> Record:
    """Return only whitelisted names. Unknown tags have a stable byte digest and ordinal."""
    tags = _Tags()
    for frame in tensorboard_wire.read(data):
        tags.see(frame)
    result: Record = dict(
        format=CATALOG,
        source=tags.source(data),
        tags=list(tags.entries.values()),
        ignored=dict(events=tags.events, values=tags.values),
    )
    result["digest"] = digest(result)
    return result


def _number(metric: str, value: float) -> int | float:
    require(math.isfinite(value), "TENSORBOARD_NUMBER")
    if metric in ("epoch", "samples"):
        require(0 <= value <= 2**53 - 1 and int(value) == value, "TENSORBOARD_NUMBER")
        return int(value)
    return value


@dataclass
class _Row:
    segment: int
    split: str
    step: int
    values: dict[str, int | float] = field(default_factory=dict)
    fields: dict[str, list[Record]] = field(default_factory=dict)

    def contribute(self, metric: str, value: float, source: Record) -> int:
        numeric = _number(metric, value)
        existed = metric in self.values
        if existed:
            require(self.values[metric] == numeric, "TENSORBOARD_CONFLICT")
        else:
            self.values[metric] = numeric
        self.fields.setdefault(metric, []).append(source)
        return int(existed)

    def render(self) -> bytes:
        return (
            encode(dict(segment=self.segment, split=self.split, step=self.step, **self.values))
            + b"\n"
        )


def _project(
    data: bytes,
    starts: list[int],
    mappings: list[str] | None,
    omit: bool,
) -> tuple[Record, list[_Row], list[Record]]:
    tags = _Tags()
    explicit = _mappings(mappings)
    chosen: dict[int, Target] = {}
    cursors: dict[tuple[int, str], _Row] = {}
    rows: list[_Row] = []
    origins: list[Record] = []
    segment = merged = duplicates = unmapped = zero_lr = 0
    for frame in tensorboard_wire.read(data):
        tags.see(frame)
        restart = frame.number in starts
        if restart:
            require(rows, _RESTART)
            segment += 1
        touched: dict[str, _Row] = {}
        for item in frame.values:
            ordinal = tags.entries[item.tag]["tag"]
            target = _DEFAULTS.get(item.tag) if explicit is None else explicit.get(ordinal)
            if not target:
                unmapped += 1
                continue
            if ordinal not in chosen:
                require(target not in chosen.values(), _MAPPING_ERROR)
                chosen[ordinal] = target
            split, metric = target
            if omit and metric == "lr" and item.value == 0:
                zero_lr += 1
                continue
            if split not in touched:
                row = cursors.get((segment, split))
                if row is None or frame.step > row.step:
                    row = _Row(segment, split, frame.step)
                    rows.append(row)
                    cursors[segment, split] = row
                    require(
                        len(rows) <= series_codec.MAX_ROWS
                        and len(cursors) <= series_codec.MAX_GROUPS,
                        "SERIES_LIMIT",
                    )
                else:
                    require(row.step == frame.step, "SERIES_ORDER")
                    merged += 1
                touched[split] = row
            source = dict(frame=frame.number, index=item.index, tag=ordinal, encoding=item.encoding)
            duplicates += touched[split].contribute(metric, item.value, source)
        require(not restart or touched, _RESTART)
        if touched:
            origins.append(
                dict(
                    frame=frame.number,
                    offset=frame.offset,
                    length=frame.length,
                    sha256=frame.sha256,
                )
            )
    require(segment == len(starts), _RESTART)
    require(explicit is None or explicit == chosen, _MAPPING_ERROR)
    require(rows, "TENSORBOARD_EMPTY")
    description = []
    for entry in tags.entries.values():
        tag = entry["tag"]
        if tag in chosen:
            split, metric = chosen[tag]
            description.append(dict(tag=tag, sha256=entry["sha256"], split=split, metric=metric))
    preview = dict(
        format=FORMAT,
        source=tags.source(data),
        mapping=dict(tags=description, omit_zero_lr=omit),
        ignored=dict(events=tags.events, values=tags.values, unmapped=unmapped, zero_lr=zero_lr),
        restart_at=list(starts),
        merged=merged,
        duplicates=duplicates,
    )
    return preview, rows, origins


def convert(
    data: bytes,
    starts: list[int],
    *,
    mappings: list[str] | None = None,
    omit_zero_lr: bool = False,
) -> tuple[Record, dict[str, bytes]]:
    """Check all frames, then validate the exact JSONL against normal intake rules."""
    require(type(data) is bytes and type(omit_zero_lr) is bool, "INVALID_REQUEST")
    require(
        type(starts) is list
        and len(starts) < series_codec.MAX_GROUPS
        and all(type(n) is int and 2 <= n <= MAX_RECORDS for n in starts)
        and starts == sorted(set(starts)),
        _RESTART,
    )
    preview, rows, origins = _project(data, starts, mappings, omit_zero_lr)
    output = b"".join(row.render() for row in rows)
    points = series_codec.parse(output, "jsonl")
    preview["groups"] = trainer_history._groups(points)
    preview["output"] = dict(
        file=OUTPUT, size=len(output), sha256=hash_bytes(output), rows=len(points)
    )
    lines = [
        dict(line=point["line"], sha256=point["sha256"], fields=row.fields)
        for point, row in zip(points, rows, strict=True)
    ]
    proof = encode(dict(preview, lines=lines, source_frames=origins))
    require(len(proof) <= MAX_INDEX, _LIMIT)
    preview["provenance"] = dict(file=INDEX, size=len(proof), sha256=hash_bytes(proof))
    preview["digest"] = digest(preview)
    return preview, {INDEX: proof, OUTPUT: output}
