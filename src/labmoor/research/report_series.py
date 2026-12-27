"""Convert one restored experiment to local numeric series without reading either controller."""

from __future__ import annotations

import re
from collections import Counter
from typing import NamedTuple

from ..controller import series_codec
from ..private import Problem, Record, digest, encode, require
from ..snapshot.policy import hash_bytes
from . import report_projection, reporting, scalars

FORMAT = "research-report-series-1"
OUTPUT = "measurements.jsonl"
INDEX = "provenance.json"
MAX_INDEX = 2 * 1024**2
_INVALID = "INVALID_REQUEST"
_CHANGED = "REPORT_CHANGED"
_MAPPING = "REPORT_SERIES_MAPPING"
_AXIS = "REPORT_SERIES_AXIS"
_SPLIT = "REPORT_SERIES_SPLIT"
_CHOICES = (*series_codec.SPLITS, "recorded")
_GENERIC = {
    "loss": "loss",
    "accuracy": "accuracy",
    "acc": "accuracy",
    "f1": "f1",
    "uar": "uar",
    "lr": "lr",
    "learning_rate": "lr",
    "elapsed_seconds": "elapsed_s",
    "samples": "samples",
}
_FIXED = {
    "train_loss": ("loss", "train"),
    "train_accuracy": ("accuracy", "train"),
    "val_loss": ("loss", "val"),
    "validation_loss": ("loss", "val"),
    "val_accuracy": ("accuracy", "val"),
    "validation_accuracy": ("accuracy", "val"),
    "test_loss": ("loss", "test"),
    "test_accuracy": ("accuracy", "test"),
}
_FIELDS = {
    **{field: (metric, _CHOICES) for field, metric in _GENERIC.items()},
    **{field: (metric, (split,)) for field, (metric, split) in _FIXED.items()},
}
_RECORDED = {
    "train": {"train"},
    "validation": {"val"},
    "valid": {"val"},
    "test": {"test"},
    "eval": {"val", "test"},
}


class _History(NamedTuple):
    rows: list[report_projection.Row]
    limited: bool
    warnings: list[str]
    source: Record


def _name(value: object) -> bool:
    return type(value) is str and 1 <= len(value) <= 64


def validate(args: Record, *, preview: bool) -> None:
    """Validate the closed request, including static mapping conflicts, before restore."""
    keys = {"report", "experiment"}
    if preview:
        keys.update(("axis", "columns", "allow_limited"))
    require(
        type(preview) is bool
        and type(args) is dict
        and args.keys() == keys
        and type(args["report"]) is str
        and re.fullmatch("[0-9a-f]{64}", args["report"])
        and type(args["experiment"]) is int
        and 1 <= args["experiment"] <= 4,
        _INVALID,
    )
    if not preview:
        return
    columns = args["columns"]
    require(
        type(args["allow_limited"]) is bool
        and _name(args["axis"])
        and type(columns) is list
        and 1 <= len(columns) <= 8,
        _INVALID,
    )
    require(args["axis"] in scalars.AXES, _AXIS, 3)
    fields: set[str] = set()
    targets: set[tuple[str, str]] = set()
    for col in columns:
        require(
            type(col) is dict
            and col.keys() == {"field", "split"}
            and _name(col["field"])
            and _name(col["split"]),
            _INVALID,
        )
        field, split = col["field"], col["split"]
        require(field in _FIELDS and field not in fields, _MAPPING, 3)
        fields.add(field)
        metric, options = _FIELDS[field]
        require(split in _CHOICES, _SPLIT, 3)
        require(split in options, _MAPPING, 3)
        for part in series_codec.SPLITS if split == "recorded" else (split,):
            require((part, metric) not in targets, _MAPPING, 3)
            targets.add((part, metric))


def _history(report: Record, table: bytes, args: Record) -> _History:
    # A report key hashes the entire canonical file, including its terminating LF.
    try:
        schema = report["schema"]
        items = report["experiments"]
        require(
            schema in (reporting.SCHEMA, reporting.MIXED_SCHEMA, reporting.COMPARISON_SCHEMA)
            and type(items) is list
            and 1 <= len(items) <= 4
            and hash_bytes(encode(report) + b"\n") == args["report"],
            _CHANGED,
            3,
        )
        index = args["experiment"]
        require(index <= len(items), "UNKNOWN_EXPERIMENT", 3)
        rows = [
            row
            for row in report_projection.rows(report, table)
            if row.experiment == index and row.section == "history"
        ]
        item = items[index - 1]
        metrics = item["metrics"]
        if metrics is None:
            return _History(rows, False, [], {})
        runner = report if schema == reporting.SCHEMA else item
        require(type(metrics["limited"]) is bool and type(metrics["warnings"]) is list, _CHANGED, 3)
        source = dict(
            schema=schema,
            run=item["run"],
            attempt=item["attempt"],
            snapshot=item["snapshot"],
            environment_sha256=item["environment_sha256"],
            runner_version=runner["runner_version"],
            runner_sha256=runner["runner_sha256"],
            csv_sha256=report["csv"]["sha256"],
            metrics_sha256=metrics["sha256"],
            file_index=metrics["file_index"],
        )
        return _History(rows, metrics["limited"], list(metrics["warnings"]), source)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        pass
    raise Problem(_CHANGED, 3)


def catalog(report: Record, table: bytes, args: Record) -> Record:
    """Show supported columns in CSV order. Choices still require per-row checks."""
    validate(args, preview=False)
    history = _history(report, table, args)
    counts = Counter(name for row in history.rows for name in row.values)
    return dict(
        format=FORMAT,
        **args,
        rows=len(history.rows),
        limited=history.limited,
        warnings=history.warnings,
        axes=[axis for axis in scalars.AXES if counts[axis]],
        fields=[
            dict(field=field, metric=metric, splits=list(splits), n=counts[field])
            for field, (metric, splits) in sorted(_FIELDS.items())
            if counts[field]
        ],
    )


def _partition(values: Record, columns: list[Record]) -> dict[str, Record]:
    labels = [values[key] for key in ("split", "part") if key in values]
    allowed = set(series_codec.SPLITS)
    for label in labels:
        allowed.intersection_update(_RECORDED[label])
    require(allowed, _SPLIT, 3)
    parts: dict[str, Record] = {}
    for col in columns:
        field, split = col["field"], col["split"]
        if field not in values:
            continue
        # A wide row can have a generic training loss and a fixed validation loss.
        if field in _GENERIC:
            if split == "recorded":
                require(labels and "eval" not in labels and len(allowed) == 1, _SPLIT, 3)
                split = next(iter(allowed))
            require(split in allowed, _SPLIT, 3)
        parts.setdefault(split, {})[col["metric"]] = values[field]
    return parts


def _project(
    history: _History, axis: str, columns: list[Record]
) -> tuple[bytes, list[Record], int]:
    data = bytearray()
    lines: list[Record] = []
    used = 0
    selected = {col["field"] for col in columns}
    for row in history.rows:
        if selected.isdisjoint(row.values):
            continue
        require(axis in row.values, _AXIS, 3)
        step = row.values[axis]
        require(
            type(step) in (int, float) and 0 <= step <= 2**53 - 1 and int(step) == step, _AXIS, 3
        )
        parts = _partition(row.values, columns)
        used += 1
        anchor = dict(
            history_row=row.row,
            csv_line=row.line,
            offset=row.offset,
            length=len(row.raw),
            csv_sha256=hash_bytes(row.raw),
        )
        for split in series_codec.SPLITS:
            if split not in parts:
                continue
            raw = encode(dict(step=int(step), split=split, **parts[split])) + b"\n"
            data.extend(raw)
            require(len(data) <= series_codec.MAX_BYTES, "SERIES_LIMIT")
            lines.append(dict(line=len(lines) + 1, sha256=hash_bytes(raw), **anchor))
    return bytes(data), lines, used


def convert(report: Record, table: bytes, args: Record) -> tuple[Record, dict[str, bytes]]:
    """Bind each emitted line to its exact CSV bytes; import the numeric file separately."""
    validate(args, preview=True)
    history = _history(report, table, args)
    present = {field for row in history.rows for field in row.values}
    require(not present.isdisjoint(_FIELDS), "REPORT_NO_DATA", 3)
    require(not history.limited or args["allow_limited"], "REPORT_SERIES_LIMITED", 3)
    columns = []
    for col in args["columns"]:
        field = col["field"]
        require(field in present, _MAPPING, 3)
        columns.append(dict(col, metric=_FIELDS[field][0]))
    data, lines, used = _project(history, args["axis"], columns)
    preview: Record = dict(
        format=FORMAT,
        report=args["report"],
        experiment=args["experiment"],
        axis=args["axis"],
        columns=columns,
        limited=history.limited,
        warnings=history.warnings,
        source_rows=len(history.rows),
        used_rows=used,
        skipped_rows=len(history.rows) - used,
        summary=series_codec.summarize(series_codec.parse(data, "jsonl")),
        output=dict(file=OUTPUT, bytes=len(data), sha256=hash_bytes(data)),
    )
    proof = encode(dict(preview, source=history.source, lines=lines))
    require(len(proof) <= MAX_INDEX, "REPORT_LIMIT", 3)
    preview["index"] = dict(file=INDEX, bytes=len(proof), sha256=hash_bytes(proof))
    preview["digest"] = digest(preview)
    return preview, {OUTPUT: data, INDEX: proof}
