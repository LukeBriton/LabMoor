"""Read-only operator review of assignments across verified measurement files."""

from __future__ import annotations

import re
from collections.abc import Callable
from copy import deepcopy
from typing import TypeVar

from ..private import Problem, Record, digest, encode, require
from ..snapshot import policy
from . import alignment_view, cohort, identity, series, series_store
from .store import DB, Store

Choice = TypeVar("Choice")
StepMap = dict[int, Record]


def _snapshot(db: DB, key: str) -> alignment_view.Snapshot:
    try:
        return series_store.snapshot(db, key)
    except Problem as exc:
        if exc.code in ("UNKNOWN_SERIES", series.CHANGED):
            raise
        # Invalid labels, timestamps or chunk boundaries here came from the ledger.
        raise Problem(series.CHANGED, 5) from exc
    except (TypeError, ValueError, OverflowError, RecursionError, KeyError, IndexError) as exc:
        raise Problem(series.CHANGED, 5) from exc


def _capture(db: DB, keys: list[str]) -> dict[str, alignment_view.Snapshot]:
    series.budget(db)
    snapshots: dict[str, alignment_view.Snapshot] = {}
    seen: set[str] = set()
    total = 0
    for key in keys:
        snapshot = _snapshot(db, key)
        item, data, summary = snapshot
        require(item["state"] == "READY" and summary is not None, "SERIES_NOT_READY", 3)
        total += len(data)
        require(
            total <= series.MAX_TOTAL and item["id"] == key and item["sha256"] not in seen,
            series.CHANGED,
            5,
        )
        seen.add(item["sha256"])
        snapshots[key] = snapshot
    return snapshots


def _parse(
    snapshot: alignment_view.Snapshot, segment: int, split: str, metric: str
) -> tuple[Record, list[Record]]:
    """Recompute every row and the source summary for the specified slice."""
    item, data, _ = snapshot
    require(
        len(data) == item["size"] and policy.hash_bytes(data) == item["sha256"],
        series.CHANGED,
        5,
    )
    item, points, summary = alignment_view._verified(snapshot)
    source = {k: item[k] for k in ("id", "label", "format", "sha256", "receipt")}
    source.update(segment=segment, rows=0, n=0, first_step=None, last_step=None)
    for group in summary["groups"]:
        if group["segment"] == segment and group["split"] == split:
            source.update(
                rows=group["rows"],
                n=group["metrics"].get(metric, {}).get("n", 0),
                first_step=group["first_step"],
                last_step=group["last_step"],
            )
            break
    return source, points


def _fixed(
    snapshot: alignment_view.Snapshot, design: Record, segment: int
) -> tuple[Record, Record | None]:
    split, metric, step = design["split"], design["metric"], design["step"]
    source, points = _parse(snapshot, segment, split, metric)
    for point in points:
        if point["segment"] == segment and point["split"] == split and point["step"] == step:
            return source, point
    return source, None


def _candidates(
    snapshot: alignment_view.Snapshot, design: Record, segment: int
) -> tuple[Record, tuple[StepMap, StepMap]]:
    source, points = _parse(snapshot, segment, "val", design["select"])
    steps = set(design["steps"])
    val: StepMap = {}
    test: StepMap = {}
    for point in points:
        if point["segment"] == segment and point["step"] in steps:
            if point["split"] == "val":
                val[point["step"]] = point
            elif point["split"] == "test":
                test[point["step"]] = point
    return source, (val, test)


def _review(
    service: Store,
    actor: str,
    args: Record,
    *,
    fmt: str,
    changed: str,
    validate: Callable[[object], list[str]],
    project: Callable[[alignment_view.Snapshot, Record, int], tuple[Record, Choice]],
    compute: Callable[[Record, dict[str, Choice]], Record],
) -> Record:
    """Bind one explicit comparison to fully replayed inputs under the shared memory bound."""
    require(type(actor) is str and actor == identity.OPERATOR, "PERMISSION_DENIED", 3)
    require(type(args) is dict, "INVALID_REQUEST")
    identity.fields(args, "design", "reviewed")
    reviewed = args.get("reviewed")
    if "reviewed" in args:
        require(type(reviewed) is str and re.fullmatch("[0-9a-f]{64}", reviewed), "INVALID_REQUEST")

    keys = validate(args["design"])
    design = deepcopy(args["design"])
    with service.analysis_lock:
        with service.transaction() as db:
            require(not service.stopping.is_set(), "SERVICE_STOPPING", 4)
            snapshots = _capture(db, keys)
        sources = []
        units: set[int] = set()
        selected: dict[str, Choice] = {}
        for group in design["groups"]:
            for member in group["members"]:
                key = member["id"]
                source, row = project(snapshots.pop(key), design, member["segment"])
                sources.append(source)
                units.add(member["unit"])
                selected[key] = row
        preview = dict(format=fmt, design=design, units=sorted(units), sources=sources)
        preview["digest"] = digest(preview)
        response: Record = dict(preview=preview)
        if reviewed is not None:
            require(reviewed == preview["digest"], changed, 3)
            response["result"] = compute(preview, selected)
        require(len(encode(response)) <= 120 * 1024, "RESPONSE_LIMIT", 5)
        return response


def read(service: Store, actor: str, args: Record) -> Record:
    return _review(
        service,
        actor,
        args,
        fmt=cohort.FORMAT,
        changed="COHORT_REVIEW_REQUIRED",
        validate=cohort.design,
        project=_fixed,
        compute=cohort.compute,
    )


def select(service: Store, actor: str, args: Record) -> Record:
    from . import selection

    return _review(
        service,
        actor,
        args,
        fmt=selection.FORMAT,
        changed="SELECTION_REVIEW_REQUIRED",
        validate=selection.design,
        project=_candidates,
        compute=selection.compute,
    )
