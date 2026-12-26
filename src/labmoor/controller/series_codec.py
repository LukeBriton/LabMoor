"""Strict, bounded numeric files with physical line provenance and sparse measurements."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from decimal import Decimal
from io import BytesIO
from typing import NoReturn

from ..private import Problem, Record, require

MAX_BYTES = 1024 * 1024
MAX_LINE = 1024
MAX_ROWS = 8192
MAX_GROUPS = 32
SPLITS = ("train", "val", "test")
METRICS = ("epoch", "samples", "loss", "lr", "elapsed_s", "accuracy", "f1", "uar")
_FIELDS = frozenset(("step", "segment", "split", *METRICS))
_ORDERED = ("epoch", "samples", "elapsed_s")
_INTEGER = re.compile(r"0|[1-9][0-9]{0,15}")
_DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]+)?")
_ZERO = re.compile(r"-?0(?:\.0+)?(?:[Ee][+-]?[0-9]+)?")
_NUMBER_ERROR = "SERIES_NUMBER"


class _Number(str):
    """Keep the original token distinct from a quoted JSON string until its field is known."""


def _constant(_: str) -> NoReturn:
    raise Problem(_NUMBER_ERROR)


def _unique(pairs: list[tuple[str, object]]) -> Record:
    row = dict(pairs)
    require(len(row) == len(pairs), "SERIES_FIELDS")
    return row


def _integer(raw: object, limit: int = 2**53 - 1) -> int:
    require(type(raw) is _Number and _INTEGER.fullmatch(raw), _NUMBER_ERROR)
    value = int(str(raw))
    require(value <= limit, _NUMBER_ERROR)
    return value


def _measurement(name: str, raw: object) -> int | float:
    if name in ("epoch", "samples"):
        return _integer(raw)
    require(type(raw) is _Number and len(raw) <= 64 and _DECIMAL.fullmatch(raw), _NUMBER_ERROR)
    token = str(raw)
    value = float(token)
    require(math.isfinite(value) and value >= 0, _NUMBER_ERROR)
    if value == 0:
        # Do not silently turn a tiny nonzero measurement into an actual zero.
        require(name != "lr" and _ZERO.fullmatch(token), _NUMBER_ERROR)
        return 0.0
    if name in ("accuracy", "f1", "uar"):
        # An out-of-range decimal immediately above one can round down to exactly 1.0.
        require(value < 1 or (value == 1 and Decimal(token) <= 1), _NUMBER_ERROR)
    return value


def _fields(names: list[str]) -> None:
    keys = set(names)
    require(
        len(keys) == len(names)
        and {"step", "split"} <= keys <= _FIELDS
        and not keys.isdisjoint(METRICS),
        "SERIES_FIELDS",
    )


def _json_row(text: str, decoder: json.JSONDecoder) -> Record:
    # No accepted key or value contains these characters. Bound depth before decoding.
    require(text.count("{") == 1 and "[" not in text, "SERIES_FORMAT")
    try:
        row = decoder.decode(text)
    except ValueError:
        row = None
    require(type(row) is dict, "SERIES_FORMAT")
    _fields(list(row))
    return dict(row)


def _line(raw: bytes) -> str:
    require(len(raw) <= MAX_LINE, "SERIES_LIMIT")
    body = raw[:-2] if raw.endswith(b"\r\n") else raw.removesuffix(b"\n")
    require(body.strip() and b"\r" not in body, "SERIES_LINE")
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        pass
    raise Problem("SERIES_FORMAT")


def parse(data: bytes, fmt: str) -> list[Record]:
    """Parse a complete file or prefix ending at a known row boundary."""
    require(type(data) is bytes and fmt in ("csv", "jsonl"), "SERIES_FORMAT")
    require(len(data) <= MAX_BYTES, "SERIES_LIMIT")
    require(not data.startswith(b"\xef\xbb\xbf"), "SERIES_FORMAT")
    decoder = json.JSONDecoder(
        object_pairs_hook=_unique, parse_int=_Number, parse_float=_Number, parse_constant=_constant
    )
    points: list[Record] = []
    cursors: dict[tuple[int, str], Record] = {}
    segment = 0
    columns: list[str] = []
    source = BytesIO(data)
    line = 0
    while raw := source.readline(MAX_LINE + 1):
        line += 1
        require(len(points) < MAX_ROWS, "SERIES_LIMIT")
        text = _line(raw)
        if fmt == "csv":
            require('"' not in text, "SERIES_FORMAT")
            cells = text.split(",")
            if line == 1:
                _fields(cells)
                columns = cells
                continue
            require(len(cells) == len(columns), "SERIES_FIELDS")
            row: Record = {
                name: cell if name == "split" else (_Number(cell) if cell else None)
                for name, cell in zip(columns, cells, strict=True)
            }
        else:
            row = _json_row(text, decoder)

        split = row["split"]
        require(type(split) is str and split in SPLITS, "SERIES_FIELDS")
        step = _integer(row["step"])
        part = 0 if row.get("segment") is None else _integer(row["segment"], 63)
        values = {
            name: _measurement(name, row[name]) for name in METRICS if row.get(name) is not None
        }
        require(values, "SERIES_FIELDS")
        require(part >= segment, "SERIES_ORDER")
        segment = part
        cursor = cursors.setdefault((part, split), {})
        require(len(cursors) <= MAX_GROUPS, "SERIES_LIMIT")
        require(step > cursor.get("step", -1), "SERIES_ORDER")
        cursor["step"] = step
        for key in _ORDERED:
            if key in values:
                require(values[key] >= cursor.get(key, 0), "SERIES_ORDER")
                cursor[key] = values[key]
        points.append(
            dict(
                index=len(points) + 1,
                line=line,
                offset=source.tell() - len(raw),
                length=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                segment=part,
                split=split,
                step=step,
                values=values,
            )
        )
    require(points, "SERIES_EMPTY")
    return points


def summarize(points: list[Record]) -> Record:
    """Summarize parsed points without pooling splits or inferring absent measurements."""
    require(points, "SERIES_EMPTY")
    groups: dict[tuple[int, str], list[Record]] = defaultdict(list)
    for point in points:
        groups[point["segment"], point["split"]].append(point)
    summaries = []
    for (segment, split), rows in sorted(groups.items()):
        metrics = {}
        for name in METRICS:
            values = [row["values"][name] for row in rows if name in row["values"]]
            if values:
                metrics[name] = dict(
                    n=len(values), missing=len(rows) - len(values), min=min(values), max=max(values)
                )
        summaries.append(
            dict(
                segment=segment,
                split=split,
                rows=len(rows),
                first_step=rows[0]["step"],
                last_step=rows[-1]["step"],
                metrics=metrics,
            )
        )
    return dict(rows=len(points), groups=summaries)


def _minmax(values: list[int | float]) -> list[int]:
    """Keep both endpoints and the first occurrence of each interior bucket extreme."""
    interior = len(values) - 2
    selected = [0]
    for i in range(99):
        bucket = range(1 + i * interior // 99, 1 + (i + 1) * interior // 99)
        low = min(bucket, key=values.__getitem__)
        high = max(bucket, key=values.__getitem__)
        selected.extend(sorted({low, high}))
    selected.append(len(values) - 1)
    return selected


def curve(points: list[Record], segment: int, split: str, metric: str) -> Record:
    """Sample for display only. Statistics use every recorded value in the selected group."""
    require(
        type(segment) is int and 0 <= segment <= 63 and split in SPLITS and metric in METRICS,
        "SERIES_NO_DATA",
    )
    rows = [p for p in points if p["segment"] == segment and p["split"] == split]
    valid = [p for p in rows if metric in p["values"]]
    require(valid, "SERIES_NO_DATA")
    values = [p["values"][metric] for p in valid]
    n = len(valid)
    selected = range(n) if n <= 200 else _minmax(values)
    samples = [
        dict(index=valid[i]["index"], line=valid[i]["line"], step=valid[i]["step"], value=values[i])
        for i in selected
    ]
    return dict(
        segment=segment,
        split=split,
        metric=metric,
        n=n,
        missing=len(rows) - n,
        min=min(values),
        max=max(values),
        method="all" if n <= 200 else "minmax",
        samples=samples,
    )
