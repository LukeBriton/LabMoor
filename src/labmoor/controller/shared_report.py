"""Numeric views of one verified local report bound by a report grant."""

from __future__ import annotations

import re

from ..private import Problem, Record, require
from . import analysis, paired, reports
from .identity import fields, identifier, number
from .store import DB

# Keep this disclosure boundary independent of future operator-only additions.
_METRICS = ("loss", "val_loss", "accuracy", "f1", "uar")
_POINT = ("epoch", "lr", "samples", *_METRICS)


def _bound(db: DB, project: str, snapshot: Record) -> tuple[Record, Record]:
    require(type(snapshot) is dict, "INVALID_REQUEST")
    fields(snapshot, "report sha256")
    stamp = snapshot["sha256"]
    require(type(stamp) is str and re.fullmatch("[0-9a-f]{64}", stamp), "INVALID_REQUEST")
    summary, doc = paired._snapshot(db, identifier(snapshot["report"]))
    require(summary["project"] == project, "PERMISSION_DENIED", 3)
    require(summary["sha256"] == stamp, reports.CHANGED, 5)
    return summary, doc


def validate(db: DB, project: str, snapshot: Record) -> None:
    """Check the operator's exact selection before the grant is issued."""
    _bound(db, project, snapshot)


def _statistics(values: Record) -> Record:
    return {k: dict(mean=values[k]["mean"], stdev=values[k]["stdev"]) for k in _METRICS}


def _summary(summary: Record, doc: Record) -> Record:
    tasks = doc["inputs"]["tasks"]
    comparison = analysis.compare(tasks)
    samples = []
    for ordinal, task in enumerate(tasks, 1):
        point = task["metrics"]
        samples.append(
            dict(
                sample=ordinal,
                seed=task["seed"],
                rate=task["rate"],
                epochs=task["epochs"],
                state=task["state"],
                epoch=task["epoch"],
                metrics={k: point[k] for k in _POINT} if point is not None else None,
            )
        )
    groups = [
        dict(
            rate=row["rate"],
            epochs=row["epochs"],
            seeds=row["seeds"],
            used_seeds=row["used_seeds"],
            n=row["n"],
            missing=row["missing"],
            metrics=_statistics(row["metrics"]),
        )
        for row in comparison["groups"]
    ]
    return dict(
        report_sha256=summary["sha256"],
        created=summary["created"],
        total=comparison["total"],
        n=comparison["n"],
        missing=comparison["missing"],
        warnings=summary["warnings"],
        samples=samples,
        groups=groups,
    )


def _paired(result: Record) -> Record:
    return dict(
        report_sha256=result["report_sha256"],
        epochs=result["epochs"],
        baseline=result["baseline"],
        candidate=result["candidate"],
        direction=result["direction"],
        total=result["total"],
        n=result["n"],
        missing=result["missing"],
        pairs=[
            dict(seed=row["seed"], delta={k: row["delta"][k] for k in _METRICS})
            for row in result["pairs"]
        ],
        excluded=[
            dict(
                seed=row["seed"],
                baseline=row["baseline"]["reason"],
                candidate=row["candidate"]["reason"],
            )
            for row in result["excluded"]
        ],
        ignored=len(result["ignored"]),
        metrics=_statistics(result["metrics"]),
        warnings=result["warnings"],
    )


def read(db: DB, project: str, snapshot: Record, action: str, args: Record) -> Record:
    """The caller supplies an authenticated binding. No selector can replace it."""
    require(type(args) is dict, "INVALID_REQUEST")
    if action == "shared-summary":
        fields(args)
        return _summary(*_bound(db, project, snapshot))
    if action == "shared-series":
        fields(args, "sample", "after limit")
        ordinal = number(args["sample"], 1, 16)
        after = number(args.get("after", 0), 0, 200)
        limit = number(args.get("limit", 20), 1, 20)
        summary, doc = _bound(db, project, snapshot)
        inputs = doc["inputs"]
        require(ordinal <= len(inputs["tasks"]), "INVALID_REQUEST")
        key = inputs["tasks"][ordinal - 1]["id"]
        points = inputs["history"][key]
        require(after <= len(points), "INVALID_REQUEST")
        end = after + limit
        return dict(
            report_sha256=summary["sha256"],
            sample=ordinal,
            points=[{k: point[k] for k in _POINT} for point in points[after:end]],
            next=end if end < len(points) else None,
        )
    if action == "shared-paired":
        fields(args, "epochs baseline candidate")
        selectors = paired._selectors(args)
        summary, doc = _bound(db, project, snapshot)
        return _paired(paired._compare(summary, doc, *selectors))
    raise Problem("UNSUPPORTED_OPERATION")
