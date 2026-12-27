"""Private one-search projections. Resolve every selector inside one verified search."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .. import __version__
from ..execution import codec
from ..private import Problem, Record, digest, require
from . import API, TARGET, identity, plan_watch, race_history
from .identity import fields, identifier, number
from .store import DB, Store

if TYPE_CHECKING:
    from .permits import WatchCache
    from .records import Scope

FORMAT = "race-observer-1"
READS = {"race-status", "race-curve"}


def _bound(db: DB, project: str, binding: Record) -> Record:
    fields(binding, "race digest")
    key = identifier(binding["race"])
    try:
        codec.sha(binding["digest"])
    except Problem:
        raise Problem("INVALID_REQUEST") from None
    result = race_history.detail(db, key)
    require(
        result["project"] == project and result["digest"] == binding["digest"],
        "RACE_REVIEW_REQUIRED",
        3,
    )
    return result


def validate(db: DB, service: Store, project: str, binding: Record) -> Record:
    data = _bound(db, project, binding)
    _current(service, data)
    return data


def _current(service: Store, data: Record) -> None:
    if data["state"] == "ACTIVE":
        require(data["preview"]["controller"] == service.root.id, "RACE_DAMAGED", 5)


def origin(
    db: DB, project: str, binding: Record, cache: WatchCache | None
) -> tuple[int, Record | None]:
    """Verify each distinct binding once per offline snapshot or grant listing."""
    key = ("race/" + project, binding["race"], binding["digest"])
    if cache is not None and key in cache:
        return cache[key], None
    try:
        data = _bound(db, project, binding)
    except Problem as exc:
        raise Problem("GRANT_DENIED", 3) from exc
    first = db.execute(
        "SELECT seq FROM race_rounds WHERE race=? AND stage=1", (data["id"],)
    ).fetchone()
    require(first and type(first[0]) is int, "GRANT_DENIED", 3)
    seq = int(first[0])
    if cache is not None:
        cache[key] = seq
    return seq, data


def _round(row: Record) -> Record:
    decision = row["decision"]
    return dict(
        index=row["index"],
        epochs=row["epochs"],
        total=row["total"],
        finished=row["finished"],
        completed_epochs=row["completed_epochs"],
        trials=[
            {key: trial[key] for key in ("seed", "rate", "state", "epoch", "value")}
            for trial in row["trials"]
        ],
        decision=dict(
            outcome=decision["outcome"],
            direction=decision["direction"],
            selected=decision["selected"],
            groups=[
                {key: group[key] for key in ("rate", "n", "mean", "stdev", "rank")}
                for group in decision["groups"]
            ],
        ),
    )


def read(db: DB, service: Store, scope: Scope, action: str, args: Record) -> Record:
    data = scope.observed
    if scope.role != "race" or data is None or scope.project is None:
        raise Problem("PERMISSION_DENIED", 3)
    require(action in READS or action == "health", "PERMISSION_DENIED", 3)
    if action == "race-curve":
        fields(args, "index seed rate", "after limit")
    else:
        fields(args)
    require(data["project"] == scope.project, "GRANT_DENIED", 3)
    _current(service, data)
    ref = digest([FORMAT, data["id"], data["digest"]])
    metric = data["metric"]
    if action == "health":
        return dict(
            api=API,
            schema=service.root.schema,
            version=__version__,
            build=identity.build(),
            controller=service.root.id,
            instance=service.instance,
            target=TARGET,
            at=codec.now(),
            role=scope.role,
            expires=scope.expires,
            search_ref=ref,
            metric=metric,
            goal=data["target"],
        )
    if action == "race-status":
        result = dict(
            format=FORMAT,
            search_ref=ref,
            metric=metric,
            goal=data["target"],
            state=data["state"],
            direction=data["preview"]["direction"],
            max_trials=data["max_trials"],
            max_work=data["max_work"],
            used_trials=data["used_trials"],
            used_work=data["used_work"],
            rounds=[_round(row) for row in data["rounds"]],
        )
        return dict(search=dict(result, evidence=digest(result)))

    index = number(args["index"], 1, len(data["rounds"]))
    stage = data["rounds"][index - 1]
    watch = dict(
        plan=stage["plan"], digest=stage["digest"], metric=metric, threshold=data["target"] or 0
    )
    selector = {k: value for k, value in args.items() if k != "index"}
    page = plan_watch.curve(db, scope.project, watch, selector)["curve"]
    return dict(
        curve=dict(
            search_ref=ref,
            index=index,
            metric=metric,
            seed=page["seed"],
            rate=page["rate"],
            points=page["points"],
            next=page["next"],
        )
    )
