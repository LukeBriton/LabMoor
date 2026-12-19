"""One explicitly selected scalar from verified JSON. Never project free text or logs."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..private import Record, require
from ..research import measurement, offline, onboarding, results, telemetry
from ..snapshot import policy
from . import briefs, study, trial

MAX_POINTS = 64


def curve(db: sqlite3.Connection, entry: Record, metric: str) -> tuple[Record, tuple[object, ...]]:
    source = results.content(db, entry, "metrics.json")
    report = telemetry.metric(source)
    require(report and metric in report["values"], "METRIC_UNAVAILABLE", 3)
    assert report
    values = report["values"]
    score = values[metric]
    rate = metric in briefs.RATES
    require(measurement.finite(score) and (not rate or 0 <= score <= 1), "METRIC_UNAVAILABLE", 3)
    points: list[Record] = []
    for row in report["history"]:
        x, y = row.get("step"), row.get(metric)
        if (
            type(x) is not int
            or not 0 <= x < 10**12
            or not measurement.finite(y)
            or (rate and not 0 <= y <= 1)
        ):
            continue
        require(not points or x > points[-1]["step"], "METRIC_AXIS", 3)
        points.append(dict(step=x, value=y))
    if not points:
        step = values.get("step")
        require(type(step) is int and 0 <= step < 10**12, "METRIC_AXIS", 3)
        points = [dict(step=step, value=score)]
    require(
        points[-1]["value"] == score
        and values.get("step", points[-1]["step"]) == points[-1]["step"],
        "METRIC_SUMMARY_CONFLICT",
        3,
    )
    best = (max if rate else min)(points, key=lambda p: p["value"])
    total = len(points)
    if total > MAX_POINTS:
        indices = [round(i * (total - 1) / (MAX_POINTS - 1)) for i in range(MAX_POINTS)]
        important = points.index(best)
        if important not in indices:
            nearest = min(range(1, MAX_POINTS - 1), key=lambda k: abs(indices[k] - important))
            indices[nearest] = important
        points = [points[i] for i in sorted(indices)]
    samples = values.get("validation_samples", values.get("validation_size"))
    seed = values.get("seed")
    comparable = type(seed) is int and type(samples) is int and 0 < samples <= 10**9
    context = tuple(
        values.get(k)
        for k in (
            "task",
            "seed",
            "split",
            "train_samples",
            "train_size",
            "validation_samples",
            "validation_size",
        )
    )
    return dict(
        score=score,
        best=best,
        points=points,
        limited=report["limited"] or total > MAX_POINTS,
        samples=samples if comparable else None,
    ), context


def analyze(home: Path, key: str, data: Record) -> Record:
    metric = data["metric"]
    rows = []
    evidence = []
    with offline.view(home) as db:
        study.authorize(db, key, data)
        for index in range(1, len(data["trials"]) + 1):
            state, entry = trial.current(db, key, data, index)
            if state["next"] != "ANALYZE":
                continue
            assert entry
            result, context = curve(db, entry, metric)
            rows.append(dict(trial=index, value=state["value"], **result))
            evidence.append(context)
    require(rows, "METRIC_UNAVAILABLE", 3)
    rate = metric in briefs.RATES
    goal = "MAX" if rate else "MIN"
    comparable = (
        data["example"] and len(set(evidence)) == 1 and all(r["samples"] is not None for r in rows)
    )
    ranked = comparable and len(rows) > 1
    optimum = (max if rate else min)(r["score"] for r in rows)
    winners = [r["trial"] for r in rows if optimum == r["score"]]
    for row in rows:
        row["difference"] = row["score"] - rows[0]["score"] if ranked else None
    return dict(
        metric=metric,
        goal=goal,
        series=rows,
        reported=len(rows),
        planned=len(data["values"]),
        strongest=winners[0] if ranked and len(winners) == 1 else None,
        comparison="SYNTHETIC_ONLY" if comparable else "NO_DATASET_EVIDENCE",
        significance="NOT_TESTED",
    )


def example(plan: Record, option: str) -> bool:
    settings = plan["settings"]
    entry = settings["entry"]
    if (
        entry not in onboarding.SCRIPTS
        or settings["files"] != [entry]
        or option not in ("--steps", "--width")
    ):
        return False
    manifest = plan["contract"]["inputs"]["manifest"]
    return bool(manifest["files"][0]["sha256"] == policy.hash_bytes(onboarding.read()[entry]))
