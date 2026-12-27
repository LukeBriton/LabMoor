"""Screen a frozen grid on common seeds and preview a separate replication experiment."""

from __future__ import annotations

import statistics

from ..private import Record, digest, require
from . import continuation, paired, reports, training
from .identity import fields, identifier, number
from .records import Scope
from .store import DB

FORMAT = "report-screening-1"
METRICS = ("val_loss", "accuracy", "f1", "uar")


def _replication(args: Record) -> list[int]:
    if "seeds" not in args:
        return []
    seeds = args["seeds"]
    require(
        type(seeds) is list
        and 1 <= len(seeds) <= 8
        and all(type(seed) is int and 0 <= seed <= 999999 for seed in seeds)
        and len(set(seeds)) == len(seeds),
        "INVALID_GRID",
    )
    return list(seeds)


def _cell(seed: int, task: Record | None, metric: str) -> Record:
    if task is None:
        return dict(seed=seed, task=None, reason="ABSENT", value=None)
    reason = paired._reason(task)
    return dict(
        seed=seed,
        task=task["id"],
        reason=reason,
        value=task["metrics"][metric] if reason is None else None,
    )


def _matrix(tasks: list[Record], metric: str) -> tuple[list[Record], list[int], list[int]]:
    by_trial = {(t["rate"], t["seed"]): t for t in tasks}
    rates = sorted({t["rate"] for t in tasks})
    seeds = sorted({t["seed"] for t in tasks})
    groups = []
    common = set(seeds)
    for rate in rates:
        cells = [_cell(seed, by_trial.get((rate, seed)), metric) for seed in seeds]
        common.difference_update(c["seed"] for c in cells if c["reason"] is not None)
        groups.append(dict(rate=rate, values=cells, selected=False, rank=None))
    for group in groups:
        values = [v["value"] for v in group["values"] if v["seed"] in common]
        group["mean"] = statistics.fmean(values) if values else None
        group["stdev"] = statistics.stdev(values) if len(values) >= 2 else None
    return groups, seeds, sorted(common)


def _rank(groups: list[Record], top: int, direction: str) -> list[int]:
    # Stable sort retains ascending rate among equal means. Never break ties to fit a budget.
    groups.sort(key=lambda g: g["mean"], reverse=direction == "maximize")
    rank = 1
    for i, group in enumerate(groups):
        if i and groups[i - 1]["mean"] != group["mean"]:
            rank = i + 1
        group.update(rank=rank, selected=rank <= top)
    return [group["rate"] for group in groups if group["selected"]]


def _blocker(
    groups: list[Record],
    common: list[int],
    source: str,
    runtime: str | None,
    seeds: list[int],
    original: set[int],
    rates: list[int],
) -> str | None:
    if len(groups) < 2:
        return "SCREEN_GROUPS"
    if len(common) < 2:
        return "SCREEN_SEEDS"
    if source != training.source() or runtime != continuation.runtime():
        return "SCREEN_RUNTIME"
    if not seeds:
        return "SCREEN_NEW_SEEDS"
    if original.intersection(seeds):
        return "SCREEN_REUSED"
    if len(rates) > 4 or len(rates) * len(seeds) > 16:
        return "SCREEN_GRID"
    return None


def read(db: DB, scope: Scope, args: Record) -> Record:
    reports._operator(scope, args)
    fields(args, "report epochs metric top", "seeds")
    key = identifier(args["report"])
    metric = args["metric"]
    require(metric in METRICS, "INVALID_REQUEST")
    epochs = number(args["epochs"], 1, 200)
    top = number(args["top"], 1, 4)
    replication = _replication(args)
    summary, doc = paired._snapshot(db, key)
    source = doc["comparison"]["source"]
    tasks = doc["inputs"]["tasks"]
    selected = [task for task in tasks if task["epochs"] == epochs]
    runtimes = {task["runtime"] for task in selected if paired._reason(task) is None}
    require(len(runtimes) <= 1, "PAIRED_RUNTIME_MISMATCH", 3)
    runtime = next(iter(runtimes), None)
    direction = "minimize" if metric == "val_loss" else "maximize"
    groups, seeds, common = _matrix(selected, metric)
    rates = _rank(groups, top, direction) if len(groups) >= 2 and len(common) >= 2 else []
    ignored = len(tasks) - len(selected)
    missing = len(seeds) - len(common)
    warnings = []
    if missing:
        warnings.append("INCOMPLETE")
    if len(common) < 2:
        warnings.append("SINGLE_SEED" if common else "NO_PAIRS")
    if len(rates) > top:
        warnings.append("TIED_CUTOFF")
    if ignored:
        warnings.append("IGNORED_EPOCHS")
    if rates:
        warnings.append("SELECTION_BIAS")
    blocker = _blocker(
        groups, common, source, runtime, replication, {task["seed"] for task in tasks}, rates
    )
    proposal = None
    if blocker is None:
        proposal = dict(
            project=summary["project"], seeds=replication, rates=rates, epochs=epochs, priority=5
        )
    screen = dict(
        format=FORMAT,
        report=key,
        report_sha256=summary["sha256"],
        input_sha256=summary["input_sha256"],
        project=summary["project"],
        source=source,
        runtime=runtime,
        epochs=epochs,
        metric=metric,
        direction=direction,
        top=top,
        seeds=seeds,
        used_seeds=common,
        replication_seeds=replication,
        n=len(common),
        missing=missing,
        groups=groups,
        ignored=ignored,
        warnings=warnings,
        blocker=blocker,
        proposal=proposal,
    )
    return dict(screen=dict(screen, evidence=digest(screen)))
