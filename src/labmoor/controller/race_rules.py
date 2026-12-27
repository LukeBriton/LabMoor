"""Pure budget and promotion rules for an operator-approved local learning-rate search."""

from __future__ import annotations

import math
import re
import statistics
from fractions import Fraction
from itertools import product

from ..private import Problem, Record, digest, encode, require
from .identity import fields, identifier, number

FORMAT = "local-race-1"
_METRICS = ("accuracy", "f1", "uar", "val_loss")
_WAITING = ("QUEUED", "RUNNING", "CANCEL_REQUESTED")
_FAILED = ("FAILED", "CANCELLED", "BLOCKED", "INTERRUPTED")
_DAMAGED = "RACE_DAMAGED"


def _axis(values: object, size: int, minimum: int, maximum: int) -> list[int]:
    if type(values) is not list or not 2 <= len(values) <= size:
        raise Problem("INVALID_GRID")
    require(
        all(type(v) is int and minimum <= v <= maximum for v in values)
        and values == sorted(set(values)),
        "INVALID_GRID",
    )
    return list(values)


def preview(args: Record, *, controller: str, source: str, runtime: str) -> Record:
    """Bind the exact grid, implementation and cumulative cost of restarting every trial."""
    require(type(args) is dict, "INVALID_REQUEST")
    fields(args, "project seeds rates epochs metric target")
    identifier(controller)
    require(
        all(type(v) is str and re.fullmatch("[0-9a-f]{64}", v) for v in (source, runtime)),
        "INVALID_REQUEST",
    )
    project = identifier(args["project"])
    metric, target = args["metric"], args["target"]
    require(type(metric) is str and metric in _METRICS, "INVALID_REQUEST")
    minimize = metric == "val_loss"
    if target is not None:
        number(target, 0, 1000000 if minimize else 1000)
    seeds = _axis(args["seeds"], 8, 0, 999999)
    rates = _axis(args["rates"], 4, 1, 1000)
    epochs = _axis(args["epochs"], 3, 1, 200)
    require(len(seeds) * len(rates) <= 16, "INVALID_GRID")
    stages = []
    count = len(rates)
    total = work = 0
    for index, limit in enumerate(epochs, 1):
        final = index == len(epochs)
        require(count > 1 or final, "INVALID_GRID")
        keep = 0 if final else (count + 1) // 2
        trials = count * len(seeds)
        stages.append(
            dict(index=index, epochs=limit, keep=keep, trials=trials, work=trials * limit)
        )
        total += trials
        work += trials * limit
        count = keep
    require(total <= 28 and work <= 5600, "INVALID_GRID")
    spec = dict(
        project=project, seeds=seeds, rates=rates, epochs=epochs, metric=metric, target=target
    )
    review = dict(
        format=FORMAT,
        controller=controller,
        source=source,
        runtime=runtime,
        input=spec,
        direction="minimize" if minimize else "maximize",
        priority=5,
        seconds=300,
        stages=stages,
        max_trials=total,
        max_work=work,
    )
    return dict(review, digest=digest(review))


def _reviewed(value: Record) -> Record:
    require(type(value) is dict, _DAMAGED, 5)
    fields(
        value,
        "format controller source runtime input direction priority seconds stages "
        "max_trials max_work digest",
    )
    original = preview(
        value["input"],
        controller=value["controller"],
        source=value["source"],
        runtime=value["runtime"],
    )
    # Equality alone permits bools and floats in the integer budget. Encoding alone accepts tuples.
    require(value == original and encode(value) == encode(original), _DAMAGED, 5)
    return original


def _collect(
    spec: Record, stage: Record, rates: list[int], trials: list[Record]
) -> tuple[dict[int, list[float]], str | None]:
    seeds = spec["seeds"]
    require(
        type(rates) is list
        and len(rates) * len(seeds) == stage["trials"]
        and all(type(rate) is int and rate in spec["rates"] for rate in rates)
        and rates == sorted(set(rates))
        and type(trials) is list
        and len(trials) == stage["trials"],
        _DAMAGED,
        5,
    )
    remaining = set(product(seeds, rates))
    seen: set[str] = set()
    values: dict[int, list[float]] = {rate: [] for rate in rates}
    failed = waiting = False
    for trial in trials:
        require(type(trial) is dict, _DAMAGED, 5)
        fields(trial, "id seed rate state epoch value")
        key = identifier(trial["id"])
        seed, rate = trial["seed"], trial["rate"]
        state, value = trial["state"], trial["value"]
        epoch = number(trial["epoch"], 0, stage["epochs"])
        require(
            key not in seen
            and type(seed) is int
            and type(rate) is int
            and (seed, rate) in remaining
            and type(state) is str
            and state in (*_WAITING, *_FAILED, "SUCCEEDED")
            and (state == "SUCCEEDED") == (epoch == stage["epochs"])
            and (not epoch or state not in ("QUEUED", "BLOCKED")),
            _DAMAGED,
            5,
        )
        seen.add(key)
        remaining.remove((seed, rate))
        if state == "SUCCEEDED":
            require(
                type(value) is float
                and math.isfinite(value)
                and value >= 0
                and (spec["metric"] == "val_loss" or value <= 1),
                _DAMAGED,
                5,
            )
            values[rate].append(value)
        else:
            require(value is None, _DAMAGED, 5)
            failed |= state in _FAILED
            waiting |= state in _WAITING
    return values, "INCOMPLETE" if failed else "WAIT" if waiting else None


def _rank(
    values: dict[int, list[float]],
    groups: list[Record],
    minimize: bool,
    target: int | None,
    keep: int,
) -> tuple[str, list[int]]:
    # Compare exact binary means with the declared integer ratio, even when displayed values tie.
    scores = {
        rate: sum(map(Fraction, sample), Fraction()) / len(sample)
        for rate, sample in values.items()
    }
    ordered = sorted(scores, key=scores.__getitem__, reverse=not minimize)
    means = [scores[rate] for rate in ordered]
    for group in groups:
        rate = group["rate"]
        group.update(
            mean=float(scores[rate]),
            stdev=statistics.stdev(values[rate]),
            rank=1 + means.index(scores[rate]),
        )
    if target is not None:
        goal = Fraction(target, 1000)
        reached = means[0] <= goal if minimize else means[0] >= goal
        if reached:
            return "TARGET_MET", []
    if not keep:
        return "COMPLETE", []
    if means[keep - 1] == means[keep]:
        return "TIED", []
    return "PROMOTE", sorted(ordered[:keep])


def decide(preview: Record, index: int, rates: list[int], trials: list[Record]) -> Record:
    """Replay one complete grid. Its caller checks the previous round's selected rates."""
    try:
        review = _reviewed(preview)
        stage = review["stages"][number(index, 1, len(review["stages"])) - 1]
        spec = review["input"]
        values, outcome = _collect(spec, stage, rates, trials)
    except (Problem, TypeError, ValueError, OverflowError, RecursionError):
        raise Problem(_DAMAGED, 5) from None
    groups = [
        dict(rate=rate, n=len(sample), mean=None, stdev=None, rank=None)
        for rate, sample in values.items()
    ]
    selected: list[int] = []
    direction = review["direction"]
    if outcome is None:
        outcome, selected = _rank(
            values, groups, direction == "minimize", spec["target"], stage["keep"]
        )
    return dict(outcome=outcome, direction=direction, groups=groups, selected=selected)
