"""Operator review and bounded pages over two verified immutable measurement sources."""

from __future__ import annotations

from ..private import Problem, Record, digest, encode, require
from . import alignment, identity, series, series_codec, series_store, store
from .identity import fields, identifier, number
from .store import DB, Store

FORMAT = "local-alignment-1"
ACTIONS = ("series-compare", "series-compare-export")
SELECT = "baseline candidate baseline_segment candidate_segment split metric"


Snapshot = tuple[Record, bytes, Record | None]


def _capture(db: DB, ids: tuple[str, str]) -> tuple[Snapshot, Snapshot]:
    left, right = ids
    first = series_store.snapshot(db, left)
    return first, first if left == right else series_store.snapshot(db, right)


def _verified(snapshot: Snapshot) -> tuple[Record, list[Record], Record]:
    item, data, summary = snapshot
    if item["state"] != "READY" or summary is None:
        raise Problem("SERIES_NOT_READY", 3)
    try:
        points = series_codec.parse(data, item["format"])
        require(
            len(points) == item["rows"]
            and encode(series_codec.summarize(points)) == encode(summary)
            and item["receipt"] == series.receipt(item, summary),
            series.CHANGED,
            5,
        )
    except Problem as exc:
        raise Problem(series.CHANGED, 5) from exc
    return item, points, summary


def _side(item: Record, summary: Record, segment: int, split: str, metric: str) -> Record:
    for group in summary["groups"]:
        if group["segment"] == segment and group["split"] == split:
            specific = group["metrics"].get(metric)
            if specific:
                return dict(
                    id=item["id"],
                    label=item["label"],
                    format=item["format"],
                    sha256=item["sha256"],
                    receipt=item["receipt"],
                    segment=segment,
                    rows=group["rows"],
                    n=specific["n"],
                    first_step=group["first_step"],
                    last_step=group["last_step"],
                )
    raise Problem("SERIES_NO_DATA", 3)


def _validate(args: Record) -> tuple[str, str]:
    left, right = identifier(args["baseline"]), identifier(args["candidate"])
    a = number(args["baseline_segment"], 0, 63)
    b = number(args["candidate_segment"], 0, 63)
    require((left, a) != (right, b), "COMPARISON_SAME_SOURCE", 3)
    split, metric = args["split"], args["metric"]
    require(split in series_codec.SPLITS and metric in series_codec.METRICS, "INVALID_REQUEST")
    return left, right


def _prepare(
    sources: tuple[Snapshot, Snapshot], args: Record
) -> tuple[Record, list[Record], list[Record]]:
    first = _verified(sources[0])
    second = first if sources[0] is sources[1] else _verified(sources[1])
    split, metric = args["split"], args["metric"]
    a, b = args["baseline_segment"], args["candidate_segment"]
    preview = dict(
        format=FORMAT,
        direction="candidate_minus_baseline",
        split=split,
        metric=metric,
        baseline=_side(first[0], first[2], a, split, metric),
        candidate=_side(second[0], second[2], b, split, metric),
    )
    return dict(preview, digest=digest(preview)), first[1], second[1]


def _page(rows: list[Record], args: Record) -> Record:
    limit = number(args.get("limit", 20), 1, 100)
    start = 0
    require("after" not in args or "from_step" not in args, "INVALID_REQUEST")
    if "from_step" in args:
        first = number(args["from_step"], 0, 2**53 - 1)
        start = next((i for i, r in enumerate(rows) if r["step"] >= first), len(rows))
    if "after" in args:
        after = number(args["after"], 0, 2**53 - 1)
        start = next((r["index"] for r in rows if r["step"] == after), 0)
        require(start, "INVALID_REQUEST")
    end = start + limit
    return dict(items=rows[start:end], next=rows[end - 1]["step"] if end < len(rows) else None)


def read(service: Store, actor: str, action: str, args: Record) -> Record:
    require(actor == identity.OPERATOR, "PERMISSION_DENIED", 3)
    require(action in ACTIONS, "UNSUPPORTED_OPERATION")
    export = action == "series-compare-export"
    if export:
        fields(args, SELECT + " reviewed evidence")
    elif "reviewed" in args:
        fields(args, SELECT + " reviewed", "after from_step limit")
    else:
        fields(args, SELECT)
    ids = _validate(args)
    with service.analysis_lock:
        with service.transaction() as db:
            require(not service.stopping.is_set(), "SERVICE_STOPPING", 4)
            sources = _capture(db, ids)
        return _result(service, ids, sources, args, export)


def _result(
    service: Store,
    ids: tuple[str, str],
    sources: tuple[Snapshot, Snapshot],
    args: Record,
    export: bool,
) -> Record:
    preview, left, right = _prepare(sources, args)
    if "reviewed" not in args:
        return dict(preview=preview)
    require(args["reviewed"] == preview["digest"], "COMPARISON_REVIEW_REQUIRED", 3)
    comparison, rows = alignment.compare(preview, left, right)
    if export:
        from . import alignment_export

        require(args["evidence"] == comparison["evidence"], "COMPARISON_CHANGED", 3)
        with service.transaction() as db:
            require(not service.stopping.is_set(), "SERVICE_STOPPING", 4)
            store.check(db, service.root)
            require(_capture(db, ids) == sources, series.CHANGED, 5)
            return alignment_export.publish(service.root, preview, comparison, rows)
    return dict(preview=preview, comparison=comparison, **_page(rows, args))
