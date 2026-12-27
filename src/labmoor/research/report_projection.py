"""Read-only views of the canonical report and CSV already verified by reporting.restore."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from copy import deepcopy
from io import BytesIO
from typing import NamedTuple

from ..private import Problem, Record, encode, require
from . import measurement, reporting, telemetry

FORMAT = "research-report-library-1"
_CHANGED = "REPORT_CHANGED"
_INVALID = "INVALID_REQUEST"
_COLUMNS = telemetry.NUMERIC.union(telemetry.CATEGORIES)
_SCHEMAS = (reporting.SCHEMA, reporting.MIXED_SCHEMA, reporting.COMPARISON_SCHEMA)


class Row(NamedTuple):
    experiment: int
    section: str
    row: int
    line: int
    offset: int
    raw: bytes
    values: Record


def _pick(data: Record, names: str) -> Record:
    return {name: data[name] for name in names.split()}


def _cells(raw: bytes) -> list[str]:
    # reporting.series emits only fixed ASCII categories, names and Python numbers.
    # None can contain delimiters or require CSV quoting.
    require(raw.endswith(b"\r\n"), _CHANGED, 3)
    return raw[:-2].decode("ascii").split(",", 3 + len(_COLUMNS))


def _values(names: list[str], cells: list[str]) -> Record:
    result: Record = {}
    for key, cell in zip(names, cells, strict=True):
        if not cell:
            continue
        if key in telemetry.NUMERIC:
            # Unlike raw training CSV, the canonical table can contain 15-digit JSON
            # integers. The writer preserves decimal points even for integral floats.
            value = float(cell) if "." in cell or "e" in cell else int(cell)
            require(measurement.finite(value) and str(value) == cell, _CHANGED, 3)
            result[key] = value
        else:
            require(cell in telemetry.CATEGORIES[key], _CHANGED, 3)
            result[key] = cell
    require(result, _CHANGED, 3)
    return result


def rows(report: Record, table: bytes) -> Iterator[Row]:
    """Consume the entire iterator to verify all experiments, row counts and trailing bytes."""
    info = report["csv"]
    require(
        type(table) is bytes
        and len(table) <= reporting.MAX_REPORT
        and type(info["bytes"]) is int
        and info["bytes"] == len(table)
        and info["sha256"] == hashlib.sha256(table).hexdigest(),
        _CHANGED,
        3,
    )
    stream = BytesIO(table)
    header = _cells(stream.readline())
    names = header[3:]
    require(
        header[:3] == ["experiment", "section", "row"]
        and names == sorted(set(names))
        and set(names) <= _COLUMNS,
        _CHANGED,
        3,
    )
    seen: set[str] = set()
    line = 1
    for index, experiment in enumerate(report["experiments"], 1):
        require(type(experiment["index"]) is int and experiment["index"] == index, _CHANGED, 3)
        metric = experiment["metrics"]
        if metric is None:
            continue
        count = metric["history_rows"]
        origin = metric["origin"]
        require(
            type(count) is int
            and 0 <= count <= measurement.HISTORY
            and (origin == "summary" or (origin == "last_row" and count > 0)),
            _CHANGED,
            3,
        )
        final = telemetry.values(metric["values"])
        summary = origin == "summary" and bool(final)
        for position in range(1, count + int(summary) + 1):
            offset = stream.tell()
            raw = stream.readline()
            cells = _cells(raw)
            line += 1
            section, row = ("history", position) if position <= count else ("summary", 1)
            require(cells[:3] == [str(index), section, str(row)], _CHANGED, 3)
            values = _values(names, cells[3:])
            seen.update(values)
            if section == "summary" or (origin == "last_row" and position == count):
                require(encode(values) == encode(final), _CHANGED, 3)
            yield Row(index, section, row, line, offset, raw, values)
    require(
        stream.tell() == len(table)
        and seen == set(names)
        and type(info["rows"]) is int
        and info["rows"] == line - 1,
        _CHANGED,
        3,
    )


def _experiment(report: Record, item: Record, fields: set[str]) -> Record:
    row = _pick(
        item,
        "index run attempt execution exit_code approved_at started_at finished_at "
        "plan origin snapshot environment_sha256",
    )
    runner = report if report["schema"] == reporting.SCHEMA else item
    row.update(_pick(runner, "runner_version runner_sha256"))
    metric = item["metrics"]
    row["metrics"] = None
    if metric is not None:
        row["metrics"] = dict(
            _pick(metric, "format origin sha256 limited history_rows file_index"),
            warnings=list(metric["warnings"]),
            values=telemetry.values(metric["values"]),
            fields=sorted(fields),
        )
    return row


def _comparison(value: Record | None) -> Record | None:
    if value is None:
        return None
    summary = _pick(value, "baseline snapshots_match environments_match")
    summary["warnings"] = list(value["warnings"])
    summary["rows"] = [
        deepcopy(_pick(row, "field values deltas rate same score units_known"))
        for row in value["rows"]
    ]
    return summary


def _project(action: str, args: Record, report: Record, table: bytes) -> Record:
    experiments = report["experiments"]
    require(
        report["schema"] in _SCHEMAS and type(experiments) is list and 1 <= len(experiments) <= 4,
        _CHANGED,
        3,
    )
    base = dict(format=FORMAT, verified=True, sha256=args["report"])
    if action == "report-show":
        fields: list[set[str]] = [set() for _ in experiments]
        for point in rows(report, table):
            if point.section == "history":
                fields[point.experiment - 1].update(telemetry.NUMERIC.intersection(point.values))
        return dict(
            base,
            schema=report["schema"],
            legacy=report["schema"] != reporting.COMPARISON_SCHEMA,
            csv=_pick(report["csv"], "bytes rows sha256"),
            experiments=[
                _experiment(report, item, keys)
                for item, keys in zip(experiments, fields, strict=True)
            ],
            comparison=_comparison(report["comparison"]),
        )

    index = args["experiment"]
    require(type(index) is int and 1 <= index <= 4, _INVALID)
    require(index <= len(experiments), "UNKNOWN_EXPERIMENT", 3)
    base.update(experiment=index, csv_sha256=report["csv"]["sha256"])
    if action == "report-curve":
        field = args["field"]
        require(type(field) is str and 1 <= len(field) <= 64, _INVALID)
        require(field in telemetry.NUMERIC, "REPORT_NO_DATA", 3)
        values = [
            p.values.get(field)
            for p in rows(report, table)
            if p.experiment == index and p.section == "history"
        ]
        n = sum(v is not None for v in values)
        require(n, "REPORT_NO_DATA", 3)
        return dict(
            base,
            field=field,
            limited=experiments[index - 1]["metrics"]["limited"],
            total=len(values),
            n=n,
            values=values,
        )

    after, limit = args.get("after", 0), args.get("limit", 12)
    require(type(after) is int and after >= 0 and type(limit) is int and 1 <= limit <= 32, _INVALID)
    items = []
    total = 0
    for point in rows(report, table):
        if point.experiment != index:
            continue
        if after <= total < after + limit:
            items.append(
                dict(
                    section=point.section,
                    row=point.row,
                    line=point.line,
                    offset=point.offset,
                    length=len(point.raw),
                    sha256=hashlib.sha256(point.raw).hexdigest(),
                    values=point.values,
                )
            )
        total += 1
    require(after <= total, _INVALID)
    end = after + len(items)
    return dict(base, total=total, items=items, next=end if end < total else None)


def project(action: str, args: Record, report: Record, table: bytes) -> Record:
    """Project a verified snapshot without resolving a path or querying current state."""
    require(
        type(args) is dict
        and type(args.get("report")) is str
        and re.fullmatch("[0-9a-f]{64}", args["report"]),
        _INVALID,
    )
    if action == "report-show":
        require(args.keys() == {"report"}, _INVALID)
    elif action == "report-curve":
        require(args.keys() == {"report", "experiment", "field"}, _INVALID)
    else:
        require(
            action == "report-rows"
            and {"report", "experiment"}
            <= args.keys()
            <= {"report", "experiment", "after", "limit"},
            _INVALID,
        )
    try:
        return _project(action, args, report, table)
    except (KeyError, IndexError, TypeError, ValueError, OverflowError, AttributeError):
        pass
    raise Problem(_CHANGED, 3)
