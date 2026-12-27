"""Closed MCP contract for one consumed grid. Never expose project or task selectors."""

from __future__ import annotations

from ..controller import SCHEMA, WATCH_SCHEMA
from ..private import Record, digest, require
from .contracts import FLAG, TIME, array, choices, fields, integer, matches, maybe, tool

SHA: Record = dict(type="string", pattern="^[a-f0-9]{64}$", maxLength=64)
ID: Record = dict(type="string", pattern="^[a-f0-9]{32}$", maxLength=32)
METRIC = choices(["accuracy", "f1", "uar", "val_loss"])
BOUND = dict(plan_digest=SHA, metric=METRIC, threshold=integer(0, 1000000))
PUBLIC: Record = dict(
    api=choices(["controller/1"]),
    target=choices(["local-cpu"]),
    schema=integer(WATCH_SCHEMA, SCHEMA),
    version=dict(type="string", pattern=r"^[0-9]+(\.[0-9]+){2}(\.dev[0-9]+)?$", maxLength=32),
    role=choices(["watch"]),
    **BOUND,
)
SCOPE = fields(**PUBLIC, controller=ID, instance=ID, build=SHA, at=TIME, expires=TIME)
SEED = integer(0, 999999)
RATE = integer(1, 1000)
EPOCH = integer(1, 200)
COUNT = integer(0, 16)
VALUE: Record = dict(type="number", minimum=0, maximum=1e16)
STATES = "QUEUED RUNNING CANCEL_REQUESTED CANCELLED SUCCEEDED FAILED INTERRUPTED BLOCKED"
TRIAL = fields(
    seed=SEED,
    rate=RATE,
    state=choices(STATES.split()),
    epoch=integer(0, 200),
    held=FLAG,
    value=maybe(VALUE),
)
GROUP = fields(
    rate=RATE, n=integer(0, 8), mean=maybe(VALUE), stdev=maybe(VALUE), reached=maybe(FLAG)
)
STATUS = fields(
    format=choices(["plan-watch-1"]),
    **BOUND,
    direction=choices(["maximize", "minimize"]),
    epochs=EPOCH,
    total=integer(1, 16),
    finished=COUNT,
    succeeded=COUNT,
    held=COUNT,
    completed_epochs=integer(0, 3200),
    total_epochs=integer(1, 3200),
    verdict=choices(
        ["IN_PROGRESS", "INCOMPLETE", "UNVERIFIED", "INSUFFICIENT_SEEDS", "MET", "MISSED"]
    ),
    next_step=choices(
        [
            "WAIT",
            "REVIEW_HOLDS",
            "CHECK_TRIALS",
            "CHECK_RUNTIME",
            "ADD_SEEDS",
            "REVIEW_RESULTS",
            "REVISIT_GRID",
        ]
    ),
    groups=array(GROUP, 4, 1),
    trials=array(TRIAL, 16, 1),
    evidence=SHA,
)
CURVE = fields(
    plan_digest=SHA,
    metric=METRIC,
    seed=SEED,
    rate=RATE,
    points=array(fields(epoch=EPOCH, value=VALUE), 50),
    next=maybe(EPOCH),
)


def menu(schema: int) -> list[Record]:
    require(type(schema) is int and WATCH_SCHEMA <= schema <= SCHEMA, "INCOMPATIBLE", 3)
    return [
        tool(
            "controller_health",
            "Check the plan digest, metric, threshold in thousandths and expiry for this "
            "read-only synthetic grid. No project or task identifiers are shared.",
            fields(),
            **PUBLIC,
        ),
        tool(
            "controller_watch_status",
            "Read this grid's latest metric and completion counts. Rate and threshold are "
            "in thousandths. Mean and sample deviation require all direct trials to succeed "
            "with runtime evidence and at least two seeds. A verdict never stops a task.",
            fields(),
            watch=STATUS,
        ),
        tool(
            "controller_watch_curve",
            "Read only the authorized metric for one seed and rate (thousandths) from status. "
            "Use next as after. The last page can grow until the trial finishes.",
            fields(
                ("after", "limit"),
                seed=SEED,
                rate=RATE,
                after=integer(0, 200),
                limit=integer(1, 50),
            ),
            curve=CURVE,
        ),
    ]


def validate_scope(health: Record) -> None:
    require(
        matches(SCOPE, health)
        and health["at"] < health["expires"]
        and (health["metric"] == "val_loss" or health["threshold"] <= 1000),
        "GRANT_DENIED",
        3,
    )


def validate(action: str, args: Record, raw: Record, scope: Record) -> None:
    """Bind both the selected metric and the returned page before copying any result."""
    status = action == "watch_status"
    key = "watch" if status else "curve"
    require(
        action in ("watch_status", "watch_curve")
        and set(raw) == {key}
        and matches(STATUS if status else CURVE, raw[key]),
        "INCOMPATIBLE",
        3,
    )
    data = raw[key]
    require(
        data["plan_digest"] == scope["plan_digest"] and data["metric"] == scope["metric"],
        "NOT_SHARED",
        3,
    )
    if status:
        require(data["threshold"] == scope["threshold"], "NOT_SHARED", 3)
        require(
            data["total"] == len(data["trials"])
            and data["total_epochs"] == data["total"] * data["epochs"]
            and data["succeeded"] <= data["finished"] <= data["total"]
            and data["completed_epochs"] <= data["total_epochs"]
            and data["evidence"] == digest({k: v for k, v in data.items() if k != "evidence"}),
            "WATCH_CHANGED",
            3,
        )
        return
    after, limit = args.get("after", 0), args.get("limit", 20)
    points, cursor = data["points"], data["next"]
    require(data["seed"] == args["seed"] and data["rate"] == args["rate"], "NOT_SHARED", 3)
    require(
        len(points) <= limit
        and all(point["epoch"] == after + i for i, point in enumerate(points, 1))
        and (cursor is None or (len(points) == limit and cursor == after + limit < 200)),
        "INCOMPATIBLE",
        3,
    )
