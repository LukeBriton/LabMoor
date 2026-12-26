"""Read-only comparisons. Deltas require aligned, complete evaluation summaries."""

from __future__ import annotations

import re
from pathlib import Path

from ..execution import codec
from ..private import Record, require
from . import measurement, offline, views
from .exposure import Catalog

SCORES = measurement.RATES | frozenset(
    "loss train_loss val_loss test_loss eval_loss validation_loss perplexity mae mse rmse "
    "avg_loss cer wer".split()
)


def values(detail: Record) -> Record:
    report = detail["metrics"]
    if report:
        return dict(report["values"])
    samples = detail["logs"]["stdout"]["samples"]
    return dict(samples[-1]) if samples else {}


def summary(items: list[Record], *, legacy: bool = False) -> Record:
    """Describe observed arithmetic, never rank runs or infer a missing dataset split."""
    points = [values(d) for d in items]
    warnings = []
    if len({d["project"] for d in items}) != 1 or any(d["settings"] is None for d in items):
        warnings.append("DIFFERENT_PROJECT")
    elif not legacy:  # Only saved v1/v2 reports used name-only comparisons.
        bindings = [d.get("project_scope") for d in items]
        if not all(isinstance(b, str) and re.fullmatch("[0-9a-f]{64}", b) for b in bindings):
            warnings.append("REGISTRATION_UNKNOWN")
        elif len(set(bindings)) != 1:
            warnings.append("DIFFERENT_REGISTRATION")
    if len({p.get("task") for p in points}) > 1:
        warnings.append("DIFFERENT_TASK")
    if any(d["execution"] != "SUCCEEDED" for d in items):
        warnings.append("UNFINISHED_EVALUATION")
    reports = [d["metrics"] for d in items]
    if any(not r or r["origin"] != "summary" for r in reports):
        warnings.append("SUMMARY_REQUIRED")
    elif len({(r["source"], r["format"]) for r in reports}) > 1:
        warnings.append("DIFFERENT_REPORT")
    if any(r and r["warnings"] for r in reports):
        warnings.append("REPORT_CONFLICT")
    splits = {p.get("split") for p in points}
    if None in splits or len(splits) > 1:
        warnings.append("SPLIT_UNALIGNED")
    counts = [p.get("samples") for p in points]
    if len(set(counts)) != 1 or any(type(n) is not int or n <= 0 for n in counts):
        warnings.append("SAMPLE_COUNT_UNALIGNED")
    scopes = {
        tuple(sorted((r["name"], r["identity"]) for r in d["references"] if r["kind"] == "dataset"))
        for d in items
    }
    if len(scopes) > 1:
        warnings.append("DIFFERENT_DATASET")
    rows = []
    keys = {key for p in points for key, v in p.items() if measurement.finite(v)}
    for field in sorted(keys, key=lambda k: (k not in SCORES, k)):
        cells = [p.get(field) for p in points]
        numbers = [float(n) for n in cells if isinstance(n, (int, float)) and measurement.finite(n)]
        complete = len(numbers) == len(cells)
        ratio = field in measurement.RATES and all(n is None or 0 <= n <= 1 for n in cells)
        compatible = field not in measurement.RATES or ratio
        deltas = None
        if field in SCORES and complete and compatible and not warnings:
            deltas = [x - numbers[0] for x in numbers]
        rows.append(
            dict(
                field=field,
                values=cells,
                deltas=deltas,
                rate=ratio,
                same=len(set(cells)) == 1,
                score=field in SCORES,
                units_known=compatible,
            )
        )
    return dict(
        baseline=items[0]["run"],
        warnings=warnings,
        rows=rows,
        snapshots_match=len({d["snapshot"] for d in items}) == 1,
        environments_match=len({d["environment_sha256"] for d in items}) == 1,
    )


def select(home: Path, items: list[Record]) -> Record:
    require(type(items) is list and 2 <= len(items) <= 4, "INVALID_COMPARISON", 3)
    for item in items:
        codec.fields(item, "run metric")
        codec.uuid(item["run"])
        require(item["metric"] is None or type(item["metric"]) is str, "INVALID_COMPARISON", 3)
    require(len({item["run"] for item in items}) == len(items), "INVALID_COMPARISON", 3)
    cat = Catalog(home)
    with offline.view(home) as db:
        experiments = [views.detail_at(db, cat, it["run"], metric=it["metric"]) for it in items]
    return dict(experiments=experiments, comparison=summary(experiments))
