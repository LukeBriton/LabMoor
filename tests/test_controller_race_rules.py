"""Pure review, budgeting, and same-seed promotion decisions for the local classifier."""

from __future__ import annotations

import math
import statistics
import sys
from copy import deepcopy
from fractions import Fraction
from itertools import product

import pytest

from labmoor.controller import race_rules as rules
from labmoor.private import Problem, digest, encode

IDENTITY = dict(controller="a" * 32, source="b" * 64, runtime="c" * 64)


def inputs(**changes):
    return (
        dict(
            project="d" * 32,
            seeds=[0, 999999],
            rates=[1, 10, 30, 1000],
            epochs=[2, 10, 20],
            metric="accuracy",
            target=None,
        )
        | changes
    )


def review(**changes):
    return rules.preview(inputs(**changes), **IDENTITY)


def grid(plan, rates, index=1, samples=None):
    epoch = plan["input"]["epochs"][index - 1]
    rows = []
    for rate, seed in product(rates, plan["input"]["seeds"]):
        value = next(samples) if samples is not None else rate / 1000
        rows.append(
            dict(
                id=f"{len(rows) + 1:032x}",
                seed=seed,
                rate=rate,
                state="SUCCEEDED",
                epoch=epoch,
                value=value,
            )
        )
    return rows


def result(plan, index=1, rates=None, samples=None):
    if rates is None:
        rates = plan["input"]["rates"]
    rows = grid(plan, rates, index, None if samples is None else iter(samples))
    return rules.decide(plan, index, rates, rows)


def damaged(plan, index, rates, trials):
    with pytest.raises(Problem, match="^RACE_DAMAGED$") as caught:
        rules.decide(plan, index, rates, trials)
    assert caught.value.status == 5


def test_exact_restart_costs_and_no_aliases_in_the_review():
    spec = inputs(seeds=[0, 1, 2, 999999], epochs=[198, 199, 200], target=975)
    original = deepcopy(spec)
    plan = rules.preview(spec, **IDENTITY)
    expected = dict(
        format="local-race-1",
        **IDENTITY,
        input=original,
        direction="maximize",
        priority=5,
        seconds=300,
        stages=[
            dict(index=1, epochs=198, keep=2, trials=16, work=3168),
            dict(index=2, epochs=199, keep=1, trials=8, work=1592),
            dict(index=3, epochs=200, keep=0, trials=4, work=800),
        ],
        max_trials=28,
        max_work=5560,
    )
    assert plan == dict(expected, digest=digest(expected))
    assert spec == original
    for field in ("seeds", "rates", "epochs"):
        spec[field].clear()
    assert plan["input"] == original
    assert [
        result(plan, i, rates)["outcome"]
        for i, rates in enumerate(([1, 10, 30, 1000], [30, 1000], [1000]), 1)
    ] == ["TARGET_MET"] * 3


def test_all_allowed_dimensions_include_full_cost_of_every_stage():
    branches = {
        (2, 2): [2, 1],
        (3, 2): [3, 2],
        (4, 2): [4, 2],
        (3, 3): [3, 2, 1],
        (4, 3): [4, 2, 1],
    }
    for count, width, depth in product(range(2, 9), range(2, 5), (2, 3)):
        counts = branches.get((width, depth))
        epochs = [1, 4, 200][:depth]
        spec = dict(seeds=list(range(count)), rates=list(range(1, width + 1)), epochs=epochs)
        if not counts or width * count > 16 or sum(counts) * count > 28:
            with pytest.raises(Problem, match="^INVALID_GRID$"):
                review(**spec)
            continue
        plan = review(**spec)
        work = sum(n * limit for n, limit in zip(counts, epochs, strict=True)) * count
        assert plan["max_trials"] == sum(counts) * count <= 28
        assert plan["max_work"] == work <= 5600
        assert [s["keep"] for s in plan["stages"]] == counts[1:] + [0]
        assert [s["trials"] for s in plan["stages"]] == [n * count for n in counts]


@pytest.mark.parametrize(
    "field,value",
    [
        ("project", "F" * 32),
        ("project", "a" * 31),
        ("project", None),
        ("project", []),
        ("metric", "loss"),
        ("metric", []),
        ("metric", True),
        ("metric", "Accuracy"),
        ("target", -1),
        ("target", 1001),
        ("target", False),
        ("target", 0.5),
        ("target", math.nan),
        ("target", "125"),
        ("target", {}),
        ("after", None),
        ("priority", 5),
        ("seconds", 300),
        ("path", "../file"),
    ],
)
def test_input_is_closed_and_typed(field, value):
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        review(**{field: value})


def test_missing_required_fields_or_malformed_identity():
    for key in inputs():
        spec = inputs()
        del spec[key]
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            rules.preview(spec, **IDENTITY)
    for key, value in (("controller", "1" * 64), ("source", "F" * 64), ("runtime", None)):
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            rules.preview(inputs(), **(IDENTITY | {key: value}))
    for bad in (None, [], "", False):
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            rules.preview(bad, **IDENTITY)


@pytest.mark.parametrize(
    "field,value",
    [
        ("seeds", []),
        ("seeds", [1]),
        ("seeds", [1, 1]),
        ("seeds", [1, 0]),
        ("seeds", [0, True]),
        ("seeds", [0, 1.0]),
        ("seeds", [-1, 1]),
        ("seeds", [0, 1000000]),
        ("seeds", list(range(9))),
        ("seeds", (0, 1)),
        ("rates", [0, 1]),
        ("rates", [1, 1001]),
        ("rates", [1, 1]),
        ("rates", [2, 1]),
        ("rates", [1, 2, 3, 4, 5]),
        ("rates", [True, 2]),
        ("rates", [{}, 1]),
        ("rates", "12"),
        ("epochs", [1]),
        ("epochs", [2, 1]),
        ("epochs", [0, 2]),
        ("epochs", [1, 1]),
        ("epochs", [1, 201]),
        ("epochs", [True, 2]),
        ("epochs", [1, 2, 3, 4]),
        ("epochs", None),
    ],
)
def test_invalid_grids(field, value):
    with pytest.raises(Problem, match="^INVALID_GRID$"):
        review(**{field: value})


@pytest.mark.parametrize("metric", ["accuracy", "f1", "uar", "val_loss"])
def test_direction_and_round_to_round_advancement(metric):
    plan = review(metric=metric)
    first = result(plan)
    minimizing = metric == "val_loss"
    assert first["direction"] == ("minimize" if minimizing else "maximize")
    assert first["outcome"] == "PROMOTE"
    assert first["selected"] == ([1, 10] if minimizing else [30, 1000])
    second = result(plan, 2, first["selected"])
    assert second["outcome"] == "PROMOTE"
    assert second["selected"] == ([1] if minimizing else [1000])
    third = result(plan, 3, second["selected"])
    assert third["outcome"] == "COMPLETE" and third["selected"] == []
    assert third["groups"][0]["rank"] == 1


def test_sample_statistics_ties_and_cutoff_across_unsorted_trial_rows():
    plan = review()
    rates = plan["input"]["rates"]
    rows = grid(plan, rates, samples=iter([0.0, 0.5, 0.5, 1.0, 1.0, 0.5, 0.0, 0.0]))
    original = deepcopy((plan, rows))
    data = rules.decide(plan, 1, rates, rows[::-1])
    sd = math.sqrt(0.125)
    assert data == dict(
        outcome="PROMOTE",
        direction="maximize",
        selected=[10, 30],
        groups=[
            dict(rate=1, n=2, mean=0.25, stdev=sd, rank=3),
            dict(rate=10, n=2, mean=0.75, stdev=sd, rank=1),
            dict(rate=30, n=2, mean=0.75, stdev=sd, rank=1),
            dict(rate=1000, n=2, mean=0.0, stdev=0.0, rank=4),
        ],
    )
    assert rules.decide(plan, 1, rates, rows) == data
    assert (plan, rows) == original
    rows[0]["value"] = 1.0
    tied = rules.decide(plan, 1, rates, rows)
    assert tied["outcome"] == "TIED" and tied["selected"] == []
    assert [g["rank"] for g in tied["groups"]] == [1, 1, 1, 4]


@pytest.mark.parametrize(
    "metric,target,score,outcome",
    [
        ("accuracy", 300, 0.3, "TIED"),  # binary 0.3 is just below the exact decimal target
        ("uar", 100, 0.1, "TARGET_MET"),
        ("f1", 0, 0.0, "TARGET_MET"),
        ("accuracy", 1000, 1.0, "TARGET_MET"),
        ("val_loss", 100, 0.1, "TIED"),  # binary 0.1 exceeds 1/10
        ("val_loss", 300, 0.3, "TARGET_MET"),
        ("val_loss", 125, 0.125, "TARGET_MET"),
        ("val_loss", 1000000, 1000.0, "TARGET_MET"),
        ("val_loss", 0, 0.0, "TARGET_MET"),
    ],
)
def test_exact_integer_threshold_precedes_cutoff_tie_and_final_completion(
    metric, target, score, outcome
):
    plan = review(metric=metric, target=target, epochs=[1, 2])
    first = result(plan, samples=[score] * 8)
    assert first["outcome"] == outcome and first["selected"] == []
    last = result(plan, 2, [1, 30], samples=[score] * 4)
    assert last["outcome"] == ("COMPLETE" if outcome == "TIED" else outcome)
    assert last["selected"] == []


@pytest.mark.parametrize("width,keep", [(2, 1), (3, 2), (4, 2)])
@pytest.mark.parametrize("metric", ["accuracy", "val_loss"])
def test_all_orderings_of_three_distinct_scores_and_their_cutoff_ties(width, keep, metric):
    rates = [1, 10, 100, 1000][:width]
    plan = review(rates=rates, epochs=[2, 10], metric=metric)
    for scores in product((1, 2, 3), repeat=width):
        samples = [score / 4 for score in scores for _ in range(2)]
        data = result(plan, samples=samples)
        adjusted = [-v if metric == "val_loss" else v for v in scores]
        ranks = [1 + sum(other > v for other in adjusted) for v in adjusted]
        assert [g["rank"] for g in data["groups"]] == ranks
        eligible = [r for r, k in zip(rates, ranks, strict=True) if k <= keep]
        if len(eligible) > keep:
            assert data["outcome"] == "TIED" and data["selected"] == []
        else:
            assert data["outcome"] == "PROMOTE" and data["selected"] == eligible


def test_float_display_rounding_cannot_distort_ranks_cutoff_or_target():
    below = math.nextafter(0.5, 0)
    above = math.nextafter(0.5, 1)
    assert statistics.mean([0.5, above]) == statistics.mean([0.5, 0.5])
    assert statistics.mean([0.5, below]) == 0.5
    for metric, point in (("f1", above), ("val_loss", below)):
        plan = review(metric=metric, rates=[1, 10], epochs=[2, 3])
        data = result(plan, samples=[0.5, 0.5, 0.5, point])
        assert data["outcome"] == "PROMOTE" and data["selected"] == [10]
        assert [g["mean"] for g in data["groups"]] == [0.5, 0.5]
        assert [g["rank"] for g in data["groups"]] == [2, 1]
        against = review(metric=metric, rates=[1, 10], epochs=[2, 3], target=500)
        # The inferior side of a rounded tie misses the target, even on the final round.
        losing = below if metric == "f1" else above
        last = result(against, 2, [10], [0.5, losing])
        assert last["groups"][0]["mean"] == 0.5 and last["outcome"] == "COMPLETE"


def test_loss_uses_the_full_finite_range_without_overflow_in_intermediate_sums():
    high = sys.float_info.max
    plan = review(metric="val_loss", rates=[1, 2], epochs=[1, 2])
    data = result(plan, samples=[high, high, high, 0.0])
    assert data["selected"] == [2]
    assert [g["mean"] for g in data["groups"]] == [high, high / 2]
    assert math.isfinite(data["groups"][1]["stdev"])
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        review(metric="val_loss", target=1000001)


@pytest.mark.parametrize(
    "state",
    ["QUEUED", "RUNNING", "CANCEL_REQUESTED", "FAILED", "BLOCKED", "CANCELLED", "INTERRUPTED"],
)
def test_pending_and_failed_rounds_only_count_successes(state):
    plan = review(target=0)
    rates = plan["input"]["rates"]
    rows = grid(plan, rates)
    rows[0].update(state="RUNNING", epoch=1, value=None)
    rows[6].update(state=state, epoch=0 if state in ("QUEUED", "BLOCKED") else 1, value=None)
    rows[7].update(state="QUEUED", epoch=0, value=None)
    expected = "WAIT" if state in ("QUEUED", "RUNNING", "CANCEL_REQUESTED") else "INCOMPLETE"
    for order in (rows, rows[::-1]):
        data = rules.decide(plan, 1, rates, order)
        assert data["outcome"] == expected and data["selected"] == []
        assert data["groups"] == [
            dict(rate=rate, n=n, mean=None, stdev=None, rank=None)
            for rate, n in zip(rates, [1, 2, 2, 0], strict=True)
        ]


@pytest.mark.parametrize(
    "rates,index",
    [
        ([1, 10, 30, 1000], 0),
        ([1, 10, 30, 1000], True),
        ([1, 10, 30, 1000], 1.0),
        ([1], 4),
        ([1], None),
        ([1, 10, 30], 1),
        ([1, 10, 30, 999], 1),
        ([1, 10, 1000, 30], 1),
        ([1, 1, 30, 1000], 1),
        ([True, 10], 2),
        ([1, 30.0], 2),
        ([1, 1001], 2),
        ([10, 1], 2),
        ([1, 10, 30], 2),
        ([1], 2),
        ([], 2),
        ([1, 10], 3),
        ([40], 3),
        (None, 1),
        ((1, 10), 2),
    ],
)
def test_rounds_only_accept_the_required_sorted_subset(rates, index):
    plan = review()
    # Match the caller's trial count where possible to isolate checks on the declared rates.
    available = rates if isinstance(rates, (list, tuple)) else []
    depth = index if type(index) is int and 1 <= index <= 3 else 1
    damaged(plan, index, rates, grid(plan, available, depth))


@pytest.mark.parametrize(
    "change",
    [
        dict(id=None),
        dict(id="A" * 32),
        dict(id="0" * 31),
        dict(id="0" * 31 + "2"),
        dict(seed=0.0),
        dict(seed=False),
        dict(seed=999999),
        dict(seed=4),
        dict(seed=[]),
        dict(rate=1.0),
        dict(rate=True),
        dict(rate=10),
        dict(rate=5),
        dict(rate={}),
        dict(state="SUCCEEDED", value=1),
        dict(epoch=True),
        dict(epoch=1),
        dict(epoch=2.0),
        dict(epoch=3),
        dict(state="QUEUED", epoch=1, value=None),
        dict(state="BLOCKED", epoch=1, value=None),
        dict(state="FAILED", epoch=0),
        dict(state="RUNNING", value=None),
        dict(state="CANCELLED", epoch=-1, value=None),
        dict(state="HELD", epoch=0, value=None),
        dict(state=[], epoch=0, value=None),
        dict(value=None),
        dict(value=False),
        dict(value="0.1"),
        dict(value=-0.1),
        dict(value=1.1),
        dict(value=math.nan),
        dict(value=math.inf),
        dict(value=-math.inf),
        dict(extra=None),
    ],
)
def test_replay_checks_every_cell_even_when_another_trial_already_failed(change):
    plan = review()
    rates = plan["input"]["rates"]
    rows = grid(plan, rates)
    rows[0].update(change)
    rows[-1].update(state="FAILED", epoch=0, value=None)
    damaged(plan, 1, rates, rows[::-1])


def test_incomplete_grids_and_trial_objects_are_corruption():
    plan = review()
    rates = plan["input"]["rates"]
    rows = grid(plan, rates)
    for bad in (None, [], tuple(rows), rows[:-1], rows + [rows[0]], rows[1:] + [None]):
        damaged(plan, 1, rates, bad)
    for key in rows[0]:
        altered = deepcopy(rows)
        del altered[0][key]
        damaged(plan, 1, rates, altered)


def test_replay_recomputes_even_a_resealed_preview_and_rejects_type_aliases():
    plan = review()
    rates = plan["input"]["rates"]
    rows = grid(plan, rates)
    for key in plan:
        stripped = deepcopy(plan)
        del stripped[key]
        damaged(stripped, 1, rates, rows)
    for key, value in (
        ("format", "local-race-2"),
        ("source", None),
        ("runtime", "x"),
        ("controller", "a" * 31),
        ("direction", "minimize"),
        ("priority", 6),
        ("seconds", 301),
        ("max_trials", 28),
        ("max_work", 0),
        ("input", {}),
        ("extra", True),
    ):
        altered = dict(plan)
        del altered["digest"]
        altered[key] = value
        damaged(dict(altered, digest=digest(altered)), 1, rates, rows)
    for bad in (
        None,
        [],
        dict(plan, digest="0" * 64),
        dict(plan, stages=tuple(plan["stages"])),
        dict(plan, priority=5.0),
        dict(plan, max_work=Fraction(plan["max_work"])),
    ):
        damaged(bad, 1, rates, rows)
    for key, value in (("index", True), ("keep", 2.0), ("trials", 9), ("work", 1), ("epochs", 3)):
        altered = deepcopy(plan)
        altered["stages"][0][key] = value
        damaged(altered, 1, rates, rows)
    assert encode(plan) == encode(review())
