"""Select each run's step on validation data before describing paired test readings."""

from __future__ import annotations

from fractions import Fraction
from itertools import pairwise

from ..private import Problem, Record, digest, require
from . import cohort, series_codec
from .identity import fields, number

FORMAT = "local-selection-1"
_INVALID = "INVALID_REQUEST"
_CHANGED = "SERIES_CHANGED"
Rows = dict[int, Record]
Pair = tuple[Rows, Rows]


def design(value: object) -> list[str]:
    """Apply the existing cohort limits and preserve the assignment order."""
    if type(value) is not dict:
        raise Problem(_INVALID)
    fields(value, "axis select measure steps groups")
    steps = value["steps"]
    require(type(steps) is list and 2 <= len(steps) <= 8, _INVALID)
    previous = -1
    for step in steps:
        previous = number(step, previous + 1, 2**53 - 1)
    require(value["measure"] in ("accuracy", "uar", "f1", "loss"), _INVALID)
    return cohort.design(
        dict(
            axis=value["axis"],
            split="val",
            metric=value["select"],
            step=steps[0],
            groups=value["groups"],
        )
    )


def _layout(source: Record, steps: list[int], val: Rows, test: Rows) -> None:
    """Check that the supplied rows can coexist in one ordered, bounded file."""
    line = end = tests = 0
    limit = series_codec.MAX_ROWS
    anchors: list[tuple[int, int]] = []
    cursors: dict[str, Record] = {"val": {}, "test": {}}
    for row in sorted((*val.values(), *test.values()), key=lambda r: r["line"]):
        gap = row["line"] - line - 1
        require(0 <= gap <= row["offset"] - end <= gap * series_codec.MAX_LINE, _CHANGED, 5)
        line, end = row["line"], row["offset"] + row["length"]
        limit = min(limit, row["index"] + series_codec.MAX_BYTES - end)
        cursor = cursors[row["split"]]
        require(row["step"] > cursor.get("step", -1), _CHANGED, 5)
        cursor["step"] = row["step"]
        for key in series_codec._ORDERED:
            if key in row["values"]:
                value = row["values"][key]
                require(value >= cursor.get(key, 0), _CHANGED, 5)
                cursor[key] = value
        if row["split"] == "test":
            tests += 1
        else:
            anchors.append((row["step"], row["index"] - tests))

    if not source["rows"]:
        return
    # Remove known test positions. Each remaining gap can hold at most its free
    # physical rows and its unrequested integer steps, including any required endpoints.
    first, last = source["first_step"], source["last_step"]
    endpoints = {first, last}
    anchors.insert(0, (first - 1, 0))
    anchors.append((last + 1, limit - tests + 1))
    capacity = len(val)
    for (lo, left), (hi, right) in pairwise(anchors):
        free = hi - lo - 1 - sum(lo < step < hi for step in steps)
        slots = min(free, right - left - 1)
        require(slots >= sum(lo < edge < hi for edge in endpoints), _CHANGED, 5)
        capacity += slots
    require(len(endpoints | val.keys()) <= source["rows"] <= capacity, _CHANGED, 5)


def _check_rows(source: Record, spec: Record, pair: Pair) -> None:
    require(type(pair) is tuple and len(pair) == 2, _CHANGED, 5)
    steps = spec["steps"]
    for rows in pair:
        require(type(rows) is dict and len(rows) <= len(steps), _CHANGED, 5)
        for step, point in rows.items():
            require(
                type(step) is int
                and step in steps
                and type(point) is dict
                and type(point.get("values")) is dict,
                _CHANGED,
                5,
            )
    val, test = pair
    for step in steps:
        cohort._point(source, val.get(step), dict(step=step, metric=spec["select"], split="val"))
    measured = sum(spec["select"] in p["values"] for p in val.values())
    require(measured <= source["n"] <= measured + source["rows"] - len(val), _CHANGED, 5)
    if test:
        # The reviewed summary describes the entire val split only. Check the
        # supplied test subset against its own counts and the same file coordinates.
        subset = dict(
            source,
            rows=len(test),
            first_step=min(test),
            last_step=max(test),
            n=sum(spec["measure"] in p["values"] for p in test.values()),
        )
        for step, point in test.items():
            cohort._point(subset, point, dict(step=step, metric=spec["measure"], split="test"))
    _layout(source, steps, val, test)


def _validate(preview: Record, selected: dict[str, Pair]) -> None:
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
        and all(type(u) is int for u in units)
        and units == sorted({member["unit"] for member in members})
        and type(sources) is list
        and len(sources) == len(keys)
        and type(selected) is dict
        and selected.keys() == set(keys),
        _CHANGED,
        5,
    )
    seen: set[str] = set()
    for member, source in zip(members, sources, strict=True):
        cohort._source(source, member)
        require(source["sha256"] not in seen, _CHANGED, 5)
        seen.add(source["sha256"])
    require(
        preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"}),
        "SELECTION_REVIEW_REQUIRED",
        3,
    )
    for source in sources:
        _check_rows(source, spec, selected[source["id"]])


def _reading(rows: Rows, step: int, metric: str) -> Record:
    if step not in rows:
        return dict(
            step=step,
            status="NO_STEP",
            value=None,
            line=None,
            offset=None,
            length=None,
            sha256=None,
        )
    row = rows[step]
    value = row["values"].get(metric)
    return dict(
        step=step,
        status="NO_VALUE" if value is None else "OK",
        value=value,
        line=row["line"],
        offset=row["offset"],
        length=row["length"],
        sha256=row["sha256"],
    )


def _choose(checks: list[Record], minimize: bool) -> tuple[int | None, int]:
    """Only validation readings enter the choice. Their order already breaks ties."""
    if any(item["status"] != "OK" for item in checks):
        return None, 0
    best = (min if minimize else max)(item["value"] for item in checks)
    tied = [item["step"] for item in checks if item["value"] == best]
    return tied[0], len(tied)


def _cell(
    spec: Record, index: int, unit: int, key: str | None, selected: dict[str, Pair]
) -> Record:
    cell: Record = dict(group=index, unit=unit, id=key, checks=[], chosen=None, tied=0, test=None)
    if key is None:
        return dict(cell, status="NO_MEMBER")
    val, test = selected[key]
    checks = [_reading(val, step, spec["select"]) for step in spec["steps"]]
    chosen, tied = _choose(checks, spec["select"] == "loss")
    cell.update(checks=checks, chosen=chosen, tied=tied)
    if chosen is None:
        return dict(cell, status="INCOMPLETE_VAL")
    reading = _reading(test, chosen, spec["measure"])
    status = {"NO_STEP": "NO_TEST_STEP", "NO_VALUE": "NO_TEST_VALUE", "OK": "OK"}[reading["status"]]
    return dict(cell, status=status, test=reading)


def compute(preview: Record, selected: dict[str, Pair]) -> Record:
    """Summarize exact same-unit test pairs with no ranking or test-based fallback."""
    _validate(preview, selected)
    spec, units = preview["design"], preview["units"]
    cells = []
    data: list[dict[int, Fraction]] = []
    for index, group in enumerate(spec["groups"]):
        members = {m["unit"]: m["id"] for m in group["members"]}
        available: dict[int, Fraction] = {}
        for unit in units:
            cell = _cell(spec, index, unit, members.get(unit), selected)
            cells.append(cell)
            if cell["status"] == "OK":
                available[unit] = Fraction(cell["test"]["value"])
        data.append(available)
    common = [u for u in units if all(u in row for row in data)]
    groups: list[Record] = [
        dict(
            group=i,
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
        for i, row in enumerate(data)
    ]
    minimize = spec["measure"] == "loss"
    if len(common) >= 2:
        cohort._statistics(groups, data, common, minimize, rank=False)
    result = dict(
        selection_direction="minimize" if spec["select"] == "loss" else "maximize",
        direction="minimize" if minimize else "maximize",
        verdict="DESCRIPTIVE" if len(common) >= 2 else "INSUFFICIENT",
        common=common,
        excluded=[u for u in units if u not in common],
        cells=cells,
        groups=groups,
    )
    return dict(result, evidence=digest(dict(preview=preview, result=result)))
