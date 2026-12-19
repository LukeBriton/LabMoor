"""Bounded, positive-list projections of classification counts, CSV history and progress."""

from __future__ import annotations

import csv
import io
import math
import re
from collections import deque

from ..private import Record

LIMIT = 2 * 1024**2
HISTORY = 1024
RATES = frozenset(
    "accuracy acc train_accuracy validation_accuracy val_accuracy eval_accuracy test_accuracy "
    "uar f1 precision recall top1 top5 auc".split()
)
INDICES = frozenset(
    "step epoch iteration steps epochs batch batches train_samples validation_samples train_size "
    "validation_size seed width classes samples best_step completed total".split()
)
NUMBER = re.compile(r"-?\d{1,12}(?:\.\d{1,22})?(?:[eE][+-]?\d{1,3})?")


def finite(value: object) -> bool:
    return (
        type(value) in (int, float)
        and isinstance(value, (float, int))
        and -1e15 < value < 1e15
        and math.isfinite(value)
    )


def number(field: str, cell: str) -> float | int | None:
    percent = cell.endswith("%") and field in RATES
    raw = cell[:-1] if percent else cell
    if not NUMBER.fullmatch(raw):
        return None
    value = float(raw) if "." in raw or "e" in raw.lower() else int(raw)
    if not finite(value):
        return None
    if percent:
        return value / 100 if 0 <= value <= 100 else None
    return value


def matrix(obj: Record) -> tuple[Record | None, list[str]]:
    """Only square, bounded, integer counts. Rows are truth and columns are predictions."""
    keys = [name for name in ("confusion", "confusion_matrix") if name in obj]
    if not keys:
        return None, []
    counts = obj[keys[0]]
    if len(keys) != 1 or type(counts) is not list or not 2 <= len(counts) <= 16:
        return None, ["INVALID_MATRIX"]
    n = len(counts)
    if not all(
        type(row) is list
        and len(row) == n
        and all(type(val) is int and 0 <= val <= 10**9 for val in row)
        for row in counts
    ):
        return None, ["INVALID_MATRIX"]
    totals = [sum(row) for row in counts]
    total = sum(totals)
    if not 0 < total <= 10**9:
        return None, ["INVALID_MATRIX"]
    if "samples" in obj and (type(obj["samples"]) is not int or obj["samples"] != total):
        return None, ["MATRIX_SIZE_MISMATCH"]
    hits = 0
    classes = []
    recalls: list[float] = []
    for i, row in enumerate(counts):
        tp = row[i]
        hits += tp
        predicted = sum(r[i] for r in counts)
        support = totals[i]
        if support:
            recalls.append(tp / support)
        classes.append(
            dict(
                support=support,
                predicted=predicted,
                precision=tp / predicted if predicted else None,
                recall=tp / support if support else None,
                f1=2 * tp / (predicted + support) if predicted + support else None,
            )
        )
    accuracy = hits / total
    uar = sum(recalls) / len(recalls) if len(recalls) == n else None
    warnings = []
    for key, value in (("accuracy", accuracy), ("uar", uar)):
        if value is not None and finite(obj.get(key)) and abs(obj[key] - value) > 0.0001:
            warnings.append(key.upper() + "_MISMATCH")
    return dict(
        counts=counts, classes=classes, total=total, hits=hits, accuracy=accuracy, uar=uar
    ), warnings


def csv_history(
    raw: bytes, numeric: frozenset[str], categories: dict[str, set[str]]
) -> Record | None:
    """No type inference beyond known columns, no spreadsheet formulas or arbitrary labels."""
    if not raw or len(raw) > LIMIT:
        return None
    history: deque[Record] = deque(maxlen=HISTORY)
    seen = 0
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        names = [field.strip().lower() for field in next(rows, [])]
        if (
            not 1 <= len(names) <= 64
            or len(set(names)) != len(names)
            or any(not name or len(name) > 64 for name in names)
            or not numeric.intersection(names)
        ):
            return None
        for index, row in enumerate(rows):
            if index >= 65536:
                return None
            if not row:
                continue
            if len(row) != len(names):
                return None
            point: Record = {}
            for name, col in zip(names, row, strict=True):
                value = col.strip()
                if name in numeric:
                    result = number(name, value)
                    if result is not None:
                        point[name] = result
                elif name in categories and value in categories[name]:
                    point[name] = value
            if numeric.intersection(point):
                history.append(point)
                seen += 1
    except (UnicodeError, csv.Error):
        return None
    if not history:
        return None
    return dict(
        values=history[-1],
        history=list(history),
        limited=seen > HISTORY,
        origin="last_row",
        matrix=None,
        warnings=[],
        format="csv",
    )


def progress(samples: list[Record]) -> Record | None:
    """Display only reported pairs, never estimated progress from elapsed time."""
    for point in reversed(samples):
        for key, denominator, unit in (
            ("epoch", "epochs", "epoch"),
            ("step", "steps", "step"),
            ("batch", "batches", "batch"),
            ("completed", "total", "item"),
            ("step", "epochs", "step_epochs"),
        ):
            if unit == "step_epochs" and point.get("stage") not in ("train", "validation"):
                continue
            count = point.get(key)
            total = point.get(denominator)
            if (
                type(count) is int
                and type(total) is int
                and 0 <= count <= total <= 10**12
                and total
            ):
                return dict(
                    completed=count,
                    total=total,
                    unit=unit,
                    stage=point.get("stage"),
                    part=point.get("part"),
                )
    return None


def stages(samples: list[Record], source: str) -> list[Record]:
    """Keep feature extraction, training and validation progress distinct and in order."""
    result: list[Record] = []
    seen = set()
    for row in reversed(samples):
        item = progress([row])
        if not item:
            continue
        key = (item["stage"], item["part"], item["unit"])
        if key not in seen:
            seen.add(key)
            result.append(dict(item, source=source))
        if len(result) >= 8:
            break
    return result[::-1]
