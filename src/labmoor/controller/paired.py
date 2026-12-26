"""Operator-only final-epoch differences from the evidence of one frozen local report."""

from __future__ import annotations

import statistics

from ..execution import codec
from ..private import Problem, Record, digest, encode, require
from . import TARGET, analysis, records, reports
from .identity import fields, identifier, number
from .records import Scope
from .store import DB

FORMAT = "local-paired-1"


def _grid(plan: Record) -> None:
    seeds, rates = plan["seeds"], plan["rates"]
    require(
        type(seeds) is list
        and type(rates) is list
        and 1 <= len(seeds) <= 8
        and 1 <= len(rates) <= 4
        and len(seeds) * len(rates) <= 16
        and all(type(seed) is int and 0 <= seed <= 999999 for seed in seeds)
        and all(type(rate) is int and 1 <= rate <= 1000 for rate in rates)
        and len(set(seeds)) == len(seeds)
        and len(set(rates)) == len(rates),
        reports.CHANGED,
        5,
    )
    codec.sha(plan["digest"])
    if "runtime" in plan:
        codec.sha(plan["runtime"])


def _check_task(inputs: Record, task: Record) -> None:
    """Cross-check redundant fields in the snapshot without looking at a live task."""
    key = task["id"]
    plan = inputs["plans"][task["plan"]]
    points = inputs["history"][key]
    checkpoint = inputs["checkpoints"][key]
    require(
        task["state"] not in records.PENDING
        and (task["state"] == "SUCCEEDED") == (task["epoch"] == task["epochs"])
        and (task["state"] != "SUCCEEDED" or task["reason"] is None)
        and plan["state"] == "CONSUMED"
        and plan["target"] == TARGET
        and plan["id"] == task["plan"]
        and plan["digest"] == task["plan_sha256"]
        and plan.get("runtime") == task["runtime"]
        and plan["project"] == task["project"]
        and plan["source"] == task["source"]
        and type(plan["epochs"]) is int
        and plan["epochs"] == task["epochs"]
        and task["seed"] in plan["seeds"]
        and task["rate"] in plan["rates"]
        and encode(plan.get("continuation")) == encode(task["continuation"])
        and type(points) is list
        and digest(points) == task["history_sha256"],
        reports.CHANGED,
        5,
    )
    reports._check_points(task, points)
    if "continuation" in plan:
        parent = plan["continuation"]
        start = number(parent["epoch"], 1, task["epochs"] - 1)
        require(
            not points or (len(points) >= start and digest(points[:start]) == parent["series"]),
            reports.CHANGED,
            5,
        )
    if not points:
        require(checkpoint is None and task["checkpoint"] is None, reports.CHANGED, 5)
        return
    frame = reports._frame(encode(checkpoint))
    require(
        encode(points[-1]) == encode(task["metrics"])
        and digest(frame) == task["checkpoint"]
        and all(encode(frame[k]) == encode(task[k]) for k in ("source", "seed", "rate", "epoch")),
        reports.CHANGED,
        5,
    )


def _support(comparison: Record) -> bytes:
    # Historical reductions may depend on the writer's Python. Only recheck membership.
    groups = [{k: v for k, v in group.items() if k != "metrics"} for group in comparison["groups"]]
    return encode(dict(comparison, groups=groups))


def _snapshot(db: DB, key: str) -> tuple[Record, Record]:
    try:
        summary, doc = reports._load(db, key)
        inputs = doc["inputs"]
        tasks = inputs["tasks"]
        expected = analysis.compare(tasks)
        ids = [task["id"] for task in tasks]
        warnings = list(expected["warnings"])
        if any(t["runtime"] is None for t in tasks):
            warnings.append("LEGACY_EVIDENCE")
        require(
            ids == sorted(ids)
            and inputs["history"].keys() == inputs["checkpoints"].keys() == set(ids)
            and inputs["plans"].keys() == {t["plan"] for t in tasks}
            and doc["definitions"] == reports.DEFINITIONS
            and doc["warnings"] == warnings
            and _support(doc["comparison"]) == _support(expected),
            reports.CHANGED,
            5,
        )
        for plan in inputs["plans"].values():
            _grid(plan)
        for task in tasks:
            _check_task(inputs, task)
        return summary, doc
    except Problem as exc:
        if exc.code == "UNKNOWN_REPORT":
            raise
        raise Problem(reports.CHANGED, 5) from None
    except (TypeError, ValueError, AttributeError, KeyError, ArithmeticError, RecursionError):
        raise Problem(reports.CHANGED, 5) from None


def _reason(task: Record) -> str | None:
    if task["state"] != "SUCCEEDED":
        return str(task["state"])
    if task["continuation"] is not None:
        return "CONTINUATION"
    if task["runtime"] is None:
        return "RUNTIME_UNVERIFIED"
    return None


def _side(task: Record | None) -> Record:
    if task is None:
        return dict(task=None, state=None, reason="ABSENT")
    return dict(task=task["id"], state=task["state"], reason=_reason(task))


def _pair(seed: int, left: Record, right: Record) -> Record:
    a, b = left["metrics"], right["metrics"]
    return dict(
        seed=seed,
        baseline=dict(task=left["id"], point=a),
        candidate=dict(task=right["id"], point=b),
        delta={name: b[name] - a[name] for name in analysis.MEASURES},
    )


def _statistics(pairs: list[Record]) -> Record:
    result = {}
    for name in analysis.MEASURES:
        values = [row["delta"][name] for row in pairs]
        result[name] = dict(
            mean=statistics.fmean(values) if values else None,
            stdev=statistics.stdev(values) if len(values) > 1 else None,
        )
    return result


def _selectors(args: Record) -> tuple[int, int, int]:
    epochs = number(args["epochs"], 1, 200)
    baseline = number(args["baseline"], 1, 1000)
    candidate = number(args["candidate"], 1, 1000)
    require(baseline != candidate, "INVALID_REQUEST")
    return epochs, baseline, candidate


def _compare(summary: Record, doc: Record, epochs: int, baseline: int, candidate: int) -> Record:
    """Use the union of recorded seeds, never the unselected remainder of a plan grid."""
    sides: dict[int, dict[int, Record]] = {baseline: {}, candidate: {}}
    runtimes = set()
    ignored = []
    for task in doc["inputs"]["tasks"]:
        rate, seed = task["rate"], task["seed"]
        if rate not in sides or task["epochs"] != epochs:
            ignored.append(dict(task=task["id"], seed=seed, rate=rate, epochs=task["epochs"]))
            continue
        sides[rate][seed] = task
        if _reason(task) is None:
            runtimes.add(task["runtime"])
    require(all(sides.values()), "PAIRED_GROUP_MISSING", 3)
    require(len(runtimes) <= 1, "PAIRED_RUNTIME_MISMATCH", 3)
    seeds = sorted(sides[baseline].keys() | sides[candidate].keys())
    pairs, excluded = [], []
    for seed in seeds:
        left, right = sides[baseline].get(seed), sides[candidate].get(seed)
        if left and right and _reason(left) is None and _reason(right) is None:
            pairs.append(_pair(seed, left, right))
        else:
            excluded.append(dict(seed=seed, baseline=_side(left), candidate=_side(right)))
    warnings = ["INCOMPLETE"] if excluded else []
    if len(pairs) < 2:
        warnings.append("SINGLE_SEED" if pairs else "NO_PAIRS")
    return dict(
        format=FORMAT,
        report=summary["id"],
        report_sha256=summary["sha256"],
        input_sha256=summary["input_sha256"],
        project=summary["project"],
        source=doc["comparison"]["source"],
        runtime=next(iter(runtimes), None),
        epochs=epochs,
        baseline=baseline,
        candidate=candidate,
        direction="candidate_minus_baseline",
        total=len(seeds),
        n=len(pairs),
        missing=len(excluded),
        pairs=pairs,
        excluded=excluded,
        ignored=ignored,
        metrics=_statistics(pairs),
        definitions=doc["definitions"],
        warnings=warnings,
    )


def read(db: DB, scope: Scope, args: Record) -> Record:
    reports._operator(scope, args)
    fields(args, "report epochs baseline candidate")
    key = identifier(args["report"])
    selectors = _selectors(args)
    summary, doc = _snapshot(db, key)
    result = _compare(summary, doc, *selectors)
    return dict(paired=dict(result, evidence=digest(result)))
