"""Descriptive, final-epoch statistics for reviewed local classifier tasks."""

from __future__ import annotations

import re
import statistics
from collections import defaultdict

from ..private import Record, digest, require
from . import records, training

FORMAT = "local-comparison-1"
MEASURES = ("loss", "val_loss", "accuracy", "f1", "uar")
FIELDS = (
    "id",
    "project",
    "plan",
    "run",
    "attempt",
    "seed",
    "rate",
    "epochs",
    "state",
    "epoch",
    "metrics",
)
INVALID = "INVALID_COMPARISON"


def _validate(task: Record) -> None:
    require(type(task) is dict and all(key in task for key in FIELDS), INVALID)
    for key in ("id", "project", "plan", "run", "attempt"):
        value = task[key]
        require(type(value) is str and re.fullmatch("[a-f0-9]{32}", value), INVALID)
    source = task.get("source")
    require(type(source) is str and re.fullmatch("[a-f0-9]{64}", source), INVALID)
    training.parameters(task["seed"], task["rate"], task["epochs"])
    epoch, state, point = task["epoch"], task["state"], task["metrics"]
    require(
        type(epoch) is int and 0 <= epoch <= task["epochs"] and state in records.STATES, INVALID
    )
    if state == "SUCCEEDED":
        require(epoch == task["epochs"], INVALID)
    if state in ("QUEUED", "BLOCKED"):
        require(epoch == 0, INVALID)
    if epoch == 0:
        require(point is None, INVALID)
        return
    require(
        type(point) is dict
        and set(point) == {"epoch", "lr", "samples", *MEASURES}
        and type(point["epoch"]) is int
        and point["epoch"] == epoch
        and type(point["samples"]) is int
        and point["samples"] == epoch * training.TRAIN_SIZE
        and type(point["lr"]) in (int, float)
        and point["lr"] == task["rate"] / 1000,
        INVALID,
    )
    # Unit features, at most one unit of change per batch, stable cross-entropy.
    max_loss = training.DIMENSIONS * (1 + epoch * (training.TRAIN_SIZE // training.BATCH)) + 1
    for name in MEASURES:
        value = point[name]
        bound = max_loss if name in ("loss", "val_loss") else 1
        require(type(value) in (int, float) and 0 <= value <= bound, INVALID)


def _group(rate: int, epochs: int, rows: list[Record]) -> Record:
    complete = [row for row in rows if row["state"] == "SUCCEEDED"]
    metrics: Record = {}
    for name in MEASURES:
        values = [row["metrics"][name] for row in complete]
        metrics[name] = dict(
            mean=statistics.fmean(values) if values else None,
            stdev=statistics.stdev(values) if len(values) >= 2 else None,
        )
    return dict(
        rate=rate,
        epochs=epochs,
        seeds=sorted(row["seed"] for row in rows),
        used_seeds=sorted(row["seed"] for row in complete),
        n=len(complete),
        missing=len(rows) - len(complete),
        metrics=metrics,
    )


def compare(tasks: list[Record]) -> Record:
    """Only count distinct seeds. Preserve missing runs and never infer a winner."""
    require(type(tasks) is list and 1 <= len(tasks) <= 16, INVALID)
    for task in tasks:
        _validate(task)
    require(len({row["project"] for row in tasks}) == 1, "DIFFERENT_PROJECT", 3)
    require(len({row["source"] for row in tasks}) == 1, "INCOMPATIBLE_SOURCE", 3)
    for key in ("id", "run", "attempt"):
        require(len({row[key] for row in tasks}) == len(tasks), "DUPLICATE_TASK", 3)
    trials = {(row["epochs"], row["rate"], row["seed"]) for row in tasks}
    require(len(trials) == len(tasks), "DUPLICATE_TRIAL", 3)

    grouped: dict[tuple[int, int], list[Record]] = defaultdict(list)
    inputs = []
    for task in sorted(tasks, key=lambda row: row["id"]):
        grouped[task["epochs"], task["rate"]].append(task)
        inputs.append({key: task[key] for key in FIELDS})
    groups = [_group(rate, epochs, rows) for (epochs, rate), rows in sorted(grouped.items())]
    n = sum(group["n"] for group in groups)
    warnings = []
    if n != len(tasks):
        warnings.append("INCOMPLETE")
    if any(group["n"] == 1 for group in groups):
        warnings.append("SINGLE_SEED")
    if len({group["epochs"] for group in groups}) > 1:
        warnings.append("DIFFERENT_EPOCHS")
    if len({tuple(group["used_seeds"]) for group in groups}) > 1:
        warnings.append("UNPAIRED_SEEDS")
    source = tasks[0]["source"]
    return dict(
        format=FORMAT,
        project=tasks[0]["project"],
        source=source,
        evidence=digest([FORMAT, source, inputs]),
        training_samples=training.TRAIN_SIZE,
        validation_samples=training.VALIDATION_SIZE,
        total=len(tasks),
        n=n,
        missing=len(tasks) - n,
        groups=groups,
        warnings=warnings,
    )
