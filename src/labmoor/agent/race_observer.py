"""Read-only MCP projection of one evolving search, without project or trial IDs."""

from __future__ import annotations

from datetime import datetime
from itertools import product

from ..controller import OBSERVER_SCHEMA, race_rules
from ..private import Record, digest, encode, require
from . import watch
from .contracts import TIME, array, choices, fields, integer, matches, maybe, tool
from .watch import EPOCH, ID, METRIC, RATE, SEED, SHA, STATES, VALUE

FORMAT = "race-observer-1"
BOUND = dict(search_ref=SHA, metric=METRIC, goal=maybe(integer(0, 1000000)))
PUBLIC: Record = dict(
    api=watch.PUBLIC["api"],
    target=watch.PUBLIC["target"],
    schema=integer(OBSERVER_SCHEMA, OBSERVER_SCHEMA),
    version=watch.PUBLIC["version"],
    role=choices(["race"]),
    **BOUND,
)
SCOPE = fields(**PUBLIC, controller=ID, instance=ID, build=SHA, at=TIME, expires=TIME)
INDEX = integer(1, 3)
DIRECTION = choices(["minimize", "maximize"])
_FINAL = ("TARGET_MET", "COMPLETE", "TIED", "INCOMPLETE")
TRIAL = fields(
    seed=SEED, rate=RATE, state=choices(STATES.split()), epoch=integer(0, 200), value=maybe(VALUE)
)
GROUP = fields(
    rate=RATE,
    n=integer(0, 8),
    mean=maybe(VALUE),
    stdev=maybe(VALUE),
    rank=maybe(integer(1, 4)),
)
DECISION = fields(
    outcome=choices(["WAIT", "PROMOTE", *_FINAL]),
    direction=DIRECTION,
    groups=array(GROUP, 4, 1),
    selected=array(RATE, 2),
)
ROUND = fields(
    index=INDEX,
    epochs=EPOCH,
    total=integer(1, 16),
    finished=integer(0, 16),
    completed_epochs=integer(0, 3200),
    trials=array(TRIAL, 16, 1),
    decision=DECISION,
)
STATUS = fields(
    format=choices([FORMAT]),
    **BOUND,
    state=choices(["ACTIVE", "CLOSED", "RETIRED", "EXPIRED", "INPUT_CHANGED", *_FINAL]),
    direction=DIRECTION,
    max_trials=integer(1, 28),
    max_work=integer(1, 5600),
    used_trials=integer(1, 28),
    used_work=integer(1, 5600),
    rounds=array(ROUND, 3, 1),
    evidence=SHA,
)
SELECTORS = dict(index=INDEX, seed=SEED, rate=RATE)
CURVE = fields(
    search_ref=SHA,
    metric=METRIC,
    **SELECTORS,
    points=array(fields(epoch=EPOCH, value=VALUE), 50),
    next=maybe(EPOCH),
)


def menu(schema: int) -> list[Record]:
    require(type(schema) is int and schema == OBSERVER_SCHEMA, "INCOMPATIBLE", 3)
    return [
        tool(
            "controller_health",
            "Check the reference, metric, optional goal in thousandths and grant expiry "
            "for this read-only local synthetic search. Grant expiry is independent of promotion.",
            fields(),
            **PUBLIC,
        ),
        tool(
            "controller_race_status",
            "Read this search's rounds and decisions. Rates and goals are in thousandths. "
            "Used work counts queued epoch budgets, completed_epochs counts recorded progress. "
            "Means and sample deviations require every trial in the round to succeed. "
            "PROMOTE does not guarantee another round. Closing a search leaves its tasks intact.",
            fields(),
            search=STATUS,
        ),
        tool(
            "controller_race_curve",
            "Read this search's metric for one round index, seed and rate (thousandths) "
            "from status. Use next as after. The last page may grow while training continues.",
            fields(("after", "limit"), **SELECTORS, after=integer(0, 200), limit=integer(1, 50)),
            curve=CURVE,
        ),
    ]


def validate_scope(health: Record) -> None:
    require(matches(SCOPE, health), "GRANT_DENIED", 3)
    remaining = datetime.fromisoformat(health["expires"]) - datetime.fromisoformat(health["at"])
    require(
        0 < remaining.total_seconds() <= 86400
        and (health["goal"] is None or health["metric"] == "val_loss" or health["goal"] <= 1000),
        "GRANT_DENIED",
        3,
    )


def _check(valid: bool) -> None:
    require(valid, "RACE_DAMAGED", 3)


def _fits(counts: list[int], after: int, work: int) -> bool:
    """At most two undisclosed rounds. Require a feasible increasing integer schedule."""
    if not counts:
        return work == 0
    if len(counts) == 1:
        epochs, remainder = divmod(work, counts[0])
        return remainder == 0 and after < epochs <= 200
    return any(_fits(counts[1:], n, work - n * counts[0]) for n in range(after + 1, 200))


def _budget(data: Record, seeds: int, rates: int) -> int:
    """Recover the number of approved stages, not the private future epoch choices."""
    _check(2 <= seeds <= 8 and 2 <= rates <= 4 and seeds * rates <= 16)
    counts = [seeds * rates]
    while rates > 1 and sum(counts) < data["max_trials"]:
        rates = (rates + 1) // 2
        counts.append(seeds * rates)
    rounds = data["rounds"]
    _check(2 <= len(counts) <= 3 and sum(counts) == data["max_trials"])
    _check([r["total"] for r in rounds] == counts[: len(rounds)])
    epochs = [r["epochs"] for r in rounds]
    work = sum(r["total"] * r["epochs"] for r in rounds)
    _check(
        epochs == sorted(set(epochs))
        and data["used_trials"] == sum(counts[: len(rounds)])
        and data["used_work"] == work
        and _fits(counts[len(rounds) :], epochs[-1], data["max_work"] - work)
    )
    return len(counts)


def _round(
    data: Record, stage: Record, seeds: list[int], rates: list[int], final: bool
) -> list[int]:
    rows = stage["trials"]
    _check(
        [(r["seed"], r["rate"]) for r in rows] == list(product(seeds, rates))
        and len(rows) == stage["total"]
        and sum(r["epoch"] for r in rows) == stage["completed_epochs"]
    )
    samples: dict[int, list[float]] = {rate: [] for rate in rates}
    finished = 0
    failed = False
    for row in rows:
        state, epoch, value = row["state"], row["epoch"], row["value"]
        _check(
            epoch <= stage["epochs"]
            and (state == "SUCCEEDED") == (epoch == stage["epochs"])
            and (epoch == 0 or state not in ("QUEUED", "BLOCKED"))
        )
        if state not in ("QUEUED", "RUNNING", "CANCEL_REQUESTED"):
            finished += 1
            failed |= state != "SUCCEEDED"
        if state == "SUCCEEDED":
            _check(type(value) is float and (data["metric"] == "val_loss" or value <= 1))
            samples[row["rate"]].append(value)
        else:
            _check(value is None)
    _check(finished == stage["finished"])
    groups = [
        dict(rate=rate, n=len(values), mean=None, stdev=None, rank=None)
        for rate, values in samples.items()
    ]
    selected: list[int] = []
    if failed or finished < len(rows):
        outcome = "INCOMPLETE" if failed else "WAIT"
    else:
        # Reuse the controller's exact ranking rule without inventing private task identities.
        keep = 0 if final else (len(rates) + 1) // 2
        outcome, selected = race_rules._rank(
            samples, groups, data["direction"] == "minimize", data["goal"], keep
        )
    expected = dict(outcome=outcome, direction=data["direction"], groups=groups, selected=selected)
    _check(encode(stage["decision"]) == encode(expected))
    return selected


def _status(data: Record) -> None:
    _check(data["evidence"] == digest({k: v for k, v in data.items() if k != "evidence"}))
    _check(data["direction"] == ("minimize" if data["metric"] == "val_loss" else "maximize"))
    rounds = data["rounds"]
    initial = rounds[0]["trials"]
    seeds = sorted({row["seed"] for row in initial})
    rates = sorted({row["rate"] for row in initial})
    count = _budget(data, len(seeds), len(rates))
    for index, stage in enumerate(rounds, 1):
        _check(stage["index"] == index and bool(rates))
        rates = _round(data, stage, seeds, rates, index == count)
    # Administrative endings leave queued work live. Only result-based endings freeze a round.
    if data["state"] in _FINAL:
        last = rounds[-1]
        _check(last["finished"] == last["total"] and last["decision"]["outcome"] == data["state"])


def validate(action: str, args: Record, raw: Record, scope: Record) -> None:
    status = action == "race_status"
    key = "search" if status else "curve"
    require(
        action in ("race_status", "race_curve")
        and type(raw) is dict
        and set(raw) == {key}
        and matches(STATUS if status else CURVE, raw[key]),
        "INCOMPATIBLE",
        3,
    )
    data = raw[key]
    require(
        data["search_ref"] == scope["search_ref"] and data["metric"] == scope["metric"],
        "NOT_SHARED",
        3,
    )
    if status:
        require(data["goal"] == scope["goal"], "NOT_SHARED", 3)
        _status(data)
        return
    require(all(data[k] == args[k] for k in SELECTORS), "NOT_SHARED", 3)
    after, limit = args.get("after", 0), args.get("limit", 20)
    points, cursor = data["points"], data["next"]
    require(
        len(points) <= limit
        and all(p["epoch"] == after + i for i, p in enumerate(points, 1))
        and (data["metric"] == "val_loss" or all(p["value"] <= 1 for p in points))
        and (cursor is None or (len(points) == limit and cursor == after + limit < 200)),
        "INCOMPATIBLE",
        3,
    )
