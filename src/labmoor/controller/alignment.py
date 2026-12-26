"""Align two reviewed local measurement groups by exact step, without filling gaps."""

from __future__ import annotations

import hashlib
import math
from operator import itemgetter

from ..private import Record, encode, require
from . import series_codec

_CHANGED = "SERIES_CHANGED"
_MAX_INTEGER = 2**53 - 1
_BUCKETS = 21
_MAX_SAMPLES = 128


def _valid(value: object, metric: str) -> bool:
    if metric in ("epoch", "samples"):
        return type(value) is int and 0 <= value <= _MAX_INTEGER
    if type(value) is not float or not math.isfinite(value) or value < 0:
        return False
    if metric in ("accuracy", "f1", "uar"):
        return value <= 1
    return metric != "lr" or value > 0


def _select(side: Record, points: list[Record], split: str, metric: str) -> dict[int, Record]:
    """Keep the original row coordinates, even if the selected metric is absent."""
    require(type(points) is list and len(points) <= series_codec.MAX_ROWS, _CHANGED, 5)
    selected = {}
    n = 0
    previous = -1
    for point in points:
        if point["segment"] != side["segment"] or point["split"] != split:
            continue
        step = point["step"]
        require(type(step) is int and previous < step <= _MAX_INTEGER, _CHANGED, 5)
        previous = step
        values = point["values"]
        if metric in values:
            require(_valid(values[metric], metric), _CHANGED, 5)
            n += 1
        selected[step] = dict(
            line=point["line"],
            offset=point["offset"],
            length=point["length"],
            value=values.get(metric),
        )
    require(n, "SERIES_NO_DATA", 3)
    counts = dict(rows=len(selected), n=n, first_step=next(iter(selected)), last_step=previous)
    for name, actual in counts.items():
        require(type(side.get(name)) is int and side[name] == actual, _CHANGED, 5)
    return selected


def _point(row: Record) -> Record:
    return dict(
        index=row["index"],
        step=row["step"],
        baseline=row["baseline"]["value"] if row["baseline"] is not None else None,
        candidate=row["candidate"]["value"] if row["candidate"] is not None else None,
        delta=row["delta"],
    )


def _sample(rows: list[Record]) -> tuple[str, list[Record]]:
    total = len(rows)
    if total <= _MAX_SAMPLES:
        return "all", [_point(row) for row in rows]
    # Endpoints are independent of the 21 buckets, which include every union row.
    keep = {1, total}
    for i in range(_BUCKETS):
        start, end = i * total // _BUCKETS, (i + 1) * total // _BUCKETS
        bucket = [_point(row) for row in rows[start:end]]
        for name in ("baseline", "candidate", "delta"):
            valid = [point for point in bucket if point[name] is not None]
            if valid:
                keep.add(min(valid, key=itemgetter(name))["index"])
                keep.add(max(valid, key=itemgetter(name))["index"])
    return "bucket_extrema", [_point(rows[index - 1]) for index in sorted(keep)]


def evidence_bytes(preview: Record, comparison: Record, rows: list[Record]) -> bytes:
    """Canonical export, independent of pagination and of the digest it defines."""
    body = {name: value for name, value in comparison.items() if name != "evidence"}
    return encode(dict(preview=preview, comparison=body, rows=rows))


def compare(
    preview: Record, baseline: list[Record], candidate: list[Record]
) -> tuple[Record, list[Record]]:
    """Use a verified preview and both complete files as parsed by series_codec."""
    split, metric = preview.get("split", ""), preview.get("metric", "")
    require(split in series_codec.SPLITS and metric in series_codec.METRICS, "INVALID_REQUEST")
    left, right = preview["baseline"], preview["candidate"]
    for side in (left, right):
        segment = side.get("segment")
        require(type(segment) is int and 0 <= segment <= 63, "INVALID_REQUEST")
    require(
        left["id"] != right["id"] or left["segment"] != right["segment"],
        "COMPARISON_SAME_SOURCE",
        3,
    )
    a = _select(left, baseline, split, metric)
    b = _select(right, candidate, split, metric)
    rows = []
    low = high = last = None
    n = baseline_only = candidate_only = neither = 0
    for index, step in enumerate(sorted(a.keys() | b.keys()), 1):
        first, second = a.get(step), b.get(step)
        x = first["value"] if first is not None else None
        y = second["value"] if second is not None else None
        delta = y - x if x is not None and y is not None else None
        row = dict(index=index, step=step, baseline=first, candidate=second, delta=delta)
        rows.append(row)
        if delta is not None:
            n += 1
            if low is None or delta < low["delta"]:
                low = row
            if high is None or delta > high["delta"]:
                high = row
            last = row
        elif x is not None:
            baseline_only += 1
        elif y is not None:
            candidate_only += 1
        else:
            neither += 1
    sampling, samples = _sample(rows)
    comparison = dict(
        total=len(rows),
        n=n,
        baseline_only=baseline_only,
        candidate_only=candidate_only,
        neither=neither,
        low=_point(low) if low is not None else None,
        high=_point(high) if high is not None else None,
        last=_point(last) if last is not None else None,
        sampling=sampling,
        samples=samples,
    )
    raw = evidence_bytes(preview, comparison, rows)
    comparison["evidence"] = hashlib.sha256(raw).hexdigest()
    return comparison, rows
