"""Descriptive paired statistics for an operator's reviewed seed or fold assignments."""

from __future__ import annotations

import math
import re
import statistics
from fractions import Fraction

from ..private import Problem, Record, digest, require
from . import alignment, series_codec
from .identity import fields, identifier, label, number

FORMAT = "local-cohort-1"
_INVALID = "INVALID_REQUEST"
_CHANGED = "SERIES_CHANGED"
_MAX_STEP = 2**53 - 1
_SOURCE = set("id label format sha256 receipt segment rows n first_step last_step".split())
_POINT = set("index line offset length sha256 segment split step values".split())


def _label(value: object, error: str) -> str:
    try:
        return label(value)
    except Problem:
        raise Problem(error, 5 if error == _CHANGED else 2) from None


def design(value: object) -> list[str]:
    """Validate the closed assignment without sorting or mutating any declaration."""
    if type(value) is not dict:
        raise Problem(_INVALID)
    fields(value, "axis split metric step groups")
    require(value["axis"] in ("seed", "fold") and value["split"] in ("val", "test"), _INVALID)
    require(value["metric"] in ("accuracy", "uar", "f1", "loss"), _INVALID)
    number(value["step"], 0, _MAX_STEP)
    groups = value["groups"]
    require(type(groups) is list and 2 <= len(groups) <= 6, _INVALID)
    names: set[str] = set()
    units: set[int] = set()
    keys: list[str] = []
    for group in groups:
        require(type(group) is dict, _INVALID)
        fields(group, "label members")
        name = _label(group["label"], _INVALID).casefold()
        require(name not in names, _INVALID)
        names.add(name)
        members = group["members"]
        require(type(members) is list and 1 <= len(members) <= 12, _INVALID)
        require(len(keys) + len(members) <= 24, _INVALID)
        assigned: set[int] = set()
        for member in members:
            require(type(member) is dict, _INVALID)
            fields(member, "id segment unit")
            key = identifier(member["id"])
            number(member["segment"], 0, 63)
            unit = number(member["unit"], 0, 999999)
            require(key not in keys and unit not in assigned, _INVALID)
            assigned.add(unit)
            keys.append(key)
        units.update(assigned)
        require(len(units) <= 12, _INVALID)
    return keys


def _integer(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _sha(value: object) -> bool:
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def _source(source: Record, member: Record) -> None:
    require(type(source) is dict and source.keys() == _SOURCE, _CHANGED, 5)
    _label(source["label"], _CHANGED)
    count = source["rows"]
    require(
        source["id"] == member["id"]
        and type(source["segment"]) is int
        and source["segment"] == member["segment"]
        and source["format"] in ("csv", "jsonl")
        and _sha(source["sha256"])
        and _sha(source["receipt"])
        and _integer(count, 0, series_codec.MAX_ROWS)
        and _integer(source["n"], 0, count),
        _CHANGED,
        5,
    )
    first, last = source["first_step"], source["last_step"]
    if count == 0:
        require(first is last is None, _CHANGED, 5)
    else:
        require(
            _integer(first, 0, _MAX_STEP)
            and _integer(last, first + count - 1, _MAX_STEP)
            and (count > 1 or first == last),
            _CHANGED,
            5,
        )


def _point(source: Record, point: Record | None, spec: Record) -> None:
    """Check the chosen parse row against the declared slice, including sparse endpoints."""
    count, first, last = source["rows"], source["first_step"], source["last_step"]
    step, metric = spec["step"], spec["metric"]
    if point is None:
        if count:
            require(
                step not in (first, last) and (not first < step < last or last - first + 1 > count),
                _CHANGED,
                5,
            )
        return
    require(
        type(point) is dict
        and point.keys() == _POINT
        and count
        and first <= step <= last
        and (step in (first, last) or count > 2),
        _CHANGED,
        5,
    )
    # Strictly increasing integer steps bound how many rows must precede and follow this one.
    before = max(int(first < step), count - 1 - (last - step))
    after = max(int(step < last), count - 1 - (step - first))
    index, line = point["index"], point["line"]
    offset, length = point["offset"], point["length"]
    values = point["values"]
    require(
        type(point["step"]) is int
        and point["step"] == step
        and type(point["segment"]) is int
        and point["segment"] == source["segment"]
        and point["split"] == spec["split"]
        and _integer(index, before + 1, series_codec.MAX_ROWS - after)
        and type(line) is int
        and line == index + int(source["format"] == "csv")
        and _integer(length, 1, series_codec.MAX_LINE)
        and _integer(offset, line - 1, series_codec.MAX_BYTES - length - after)
        and offset <= (line - 1) * series_codec.MAX_LINE
        and _sha(point["sha256"])
        and type(values) is dict
        and 0 < len(values) <= len(series_codec.METRICS)
        and all(k in series_codec.METRICS and alignment._valid(v, k) for k, v in values.items())
        and (source["n"] > 0 if metric in values else source["n"] < count),
        _CHANGED,
        5,
    )


def _sources(preview: Record, selected: dict[str, Record | None]) -> dict[str, Record]:
    require(type(preview) is dict, _INVALID)
    fields(preview, "format design units sources digest")
    require(preview["format"] == FORMAT, _INVALID)
    spec = preview["design"]
    keys = design(spec)
    members = [member for group in spec["groups"] for member in group["members"]]
    units, sources = preview["units"], preview["sources"]
    require(
        type(units) is list
        and len(units) <= 12
        and all(type(unit) is int for unit in units)
        and units == sorted({member["unit"] for member in members})
        and type(sources) is list
        and len(sources) == len(keys)
        and type(selected) is dict
        and selected.keys() == set(keys),
        _CHANGED,
        5,
    )
    for member, source in zip(members, sources, strict=True):
        _source(source, member)
    require(
        preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"}),
        "COHORT_REVIEW_REQUIRED",
        3,
    )
    by_id = dict(zip(keys, sources, strict=True))
    for key, source in by_id.items():
        _point(source, selected[key], spec)
    return by_id


def _sample(values: list[Fraction]) -> tuple[Fraction, float, float]:
    """Retain exact binary inputs and differences through ranking and sample variance."""
    mean = sum(values, Fraction()) / len(values)
    try:
        shown = float(mean)
        spread = float(statistics.stdev(values))
    except ArithmeticError:
        raise Problem("COHORT_RANGE", 5) from None
    require(
        math.isfinite(shown)
        and (shown != 0 or mean == 0)
        and math.isfinite(spread)
        and (spread != 0 or all(v == values[0] for v in values)),
        "COHORT_RANGE",
        5,
    )
    return mean, shown, spread


def _statistics(
    groups: list[Record],
    data: list[dict[int, Fraction]],
    common: list[int],
    minimize: bool,
    rank: bool,
) -> None:
    baseline = [data[0][unit] for unit in common]
    scores: list[Fraction] = []
    for index, group in enumerate(groups):
        values = [data[index][unit] for unit in common]
        mean, group["mean"], group["stdev"] = _sample(values)
        scores.append(-mean if minimize else mean)
        if index:
            delta = [v - b for v, b in zip(values, baseline, strict=True)]
            _, group["delta_mean"], group["delta_stdev"] = _sample(delta)
            group["wins"] = sum((d < 0 if minimize else d > 0) for d in delta)
            group["ties"] = sum(d == 0 for d in delta)
            group["losses"] = len(delta) - group["wins"] - group["ties"]
    if rank:
        for group, score in zip(groups, scores, strict=True):
            group["rank"] = 1 + sum(other > score for other in scores)


def compute(preview: Record, selected: dict[str, Record | None]) -> Record:
    """Compare every group on the same complete units at exactly the reviewed step."""
    sources = _sources(preview, selected)
    spec, units = preview["design"], preview["units"]
    cells: list[Record] = []
    data: list[dict[int, Fraction]] = []
    for index, group in enumerate(spec["groups"]):
        members = {member["unit"]: member["id"] for member in group["members"]}
        available: dict[int, Fraction] = {}
        for unit in units:
            key = members.get(unit)
            cell: Record = dict(
                group=index, unit=unit, id=key, line=None, offset=None, length=None, value=None
            )
            if key is None:
                status = "NO_MEMBER"
            elif not sources[key]["rows"]:
                status = "NO_SPLIT"
            elif (point := selected[key]) is None:
                status = "NO_STEP"
            else:
                cell.update(line=point["line"], offset=point["offset"], length=point["length"])
                value = point["values"].get(spec["metric"])
                status = "NO_VALUE" if value is None else "OK"
                if value is not None:
                    cell["value"] = value
                    available[unit] = Fraction(value)
            cells.append(dict(cell, status=status))
        data.append(available)
    common = [unit for unit in units if all(unit in row for row in data)]
    groups: list[Record] = [
        dict(
            group=index,
            available=len(row),
            n=len(common),
            mean=None,
            stdev=None,
            delta_mean=None,
            delta_stdev=None,
            wins=0,
            ties=0,
            losses=0,
            rank=None,
        )
        for index, row in enumerate(data)
    ]
    minimize = spec["metric"] == "loss"
    verdict = "INSUFFICIENT"
    if len(common) >= 2:
        rank = spec["split"] == "val"
        verdict = "RANKED" if rank else "DESCRIPTIVE"
        _statistics(groups, data, common, minimize, rank)
    result = dict(
        direction="minimize" if minimize else "maximize",
        verdict=verdict,
        common=common,
        excluded=[unit for unit in units if unit not in common],
        cells=cells,
        groups=groups,
    )
    return dict(result, evidence=digest(dict(preview=preview, result=result)))
