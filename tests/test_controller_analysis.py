"""Final-epoch, distinct-seed comparisons on the local-cpu task schema."""

import math
from copy import deepcopy

import pytest

from labmoor.controller import analysis, training
from labmoor.private import Problem, decode, encode


def task(number, *, seed=None, rate=100, epochs=4, accuracy=0.5):
    return dict(
        id=f"{number:032x}",
        project="a" * 32,
        plan="b" * 32,
        source="c" * 64,
        run=f"{1000 + number:032x}",
        attempt=f"{2000 + number:032x}",
        seed=number if seed is None else seed,
        rate=rate,
        epochs=epochs,
        epoch=epochs,
        state="SUCCEEDED",
        metrics=dict(
            epoch=epochs,
            samples=training.TRAIN_SIZE * epochs,
            lr=rate / 1000,
            loss=0.75,
            val_loss=0.625,
            accuracy=accuracy,
            f1=0.375,
            uar=0.25,
        ),
    )


def test_compare_real_tasks_preserves_evidence_and_input():
    rows = [
        task(number, seed=seed, rate=rate)
        for number, (seed, rate) in enumerate([(23, 50), (17, 50), (23, 100), (17, 100)])
    ]
    for row in rows:
        point, checkpoint = list(training.train(row["seed"], row["rate"], row["epochs"]))[-1]
        row.update(metrics=point, source=checkpoint["source"])
    original = deepcopy(rows)
    report = analysis.compare(rows)
    assert decode(encode(report)) == analysis.compare(rows[::-1])
    assert rows == original
    assert report["source"] == training.source()
    assert report["total"] == report["n"] == 4 and not report["missing"]
    assert report["training_samples"] == 3072 and report["validation_samples"] == 768
    assert report["format"] == "local-comparison-1" and not report["warnings"]
    assert [group["rate"] for group in report["groups"]] == [50, 100]
    for group in report["groups"]:
        assert group["n"] == 2 and group["missing"] == 0
        assert group["seeds"] == group["used_seeds"] == [17, 23]
        assert set(group["metrics"]) == {"loss", "val_loss", "accuracy", "f1", "uar"}
        for name, stats in group["metrics"].items():
            a, b = [row["metrics"][name] for row in rows if row["rate"] == group["rate"]]
            assert stats["mean"] == pytest.approx((a + b) / 2)
            assert stats["stdev"] == pytest.approx(abs(a - b) / math.sqrt(2))
    rows[0]["metrics"]["val_loss"] += 0.001
    assert report["evidence"] != analysis.compare(rows)["evidence"]


def test_no_pseudoreplication_no_implicit_zeroes_or_rankings():
    rows = [
        task(1, accuracy=0.25),
        task(2, accuracy=0.75),
        dict(task(3, accuracy=1.0), state="INTERRUPTED"),
        task(4, seed=1, rate=200),
        dict(task(5, rate=300), state="QUEUED", epoch=0, metrics=None),
        dict(task(6, rate=100, epochs=8), state="BLOCKED", epoch=0, metrics=None),
    ]
    report = analysis.compare(rows)
    assert report["source"] == "c" * 64
    assert report["total"] == 6 and report["n"] == 3 and report["missing"] == 3
    assert report["warnings"] == [
        "INCOMPLETE",
        "SINGLE_SEED",
        "DIFFERENT_EPOCHS",
        "UNPAIRED_SEEDS",
    ]
    group, single, empty, later = report["groups"]
    assert group["seeds"] == [1, 2, 3] and group["used_seeds"] == [1, 2]
    assert group["n"] == 2 and group["missing"] == 1
    assert group["metrics"]["accuracy"] == pytest.approx(dict(mean=0.5, stdev=math.sqrt(0.125)))
    assert single["metrics"]["accuracy"] == dict(mean=0.5, stdev=None)
    assert later["epochs"] == 8
    for item in [empty, later]:
        assert item["n"] == 0 and item["missing"] == 1
        assert item["used_seeds"] == []
        assert all(stats == dict(mean=None, stdev=None) for stats in item["metrics"].values())


def test_unavailable_results_are_explicit_and_private():
    rows = [
        dict(task(i), state=state, reason="private diagnostic", note="private annotation")
        for i, state in enumerate(
            ("CANCELLED", "FAILED", "CANCEL_REQUESTED", "INTERRUPTED", "RUNNING")
        )
    ]
    result = analysis.compare(rows)
    assert result["n"] == 0 and result["missing"] == len(rows)
    assert result["warnings"] == ["INCOMPLETE"]
    assert b"private" not in encode(result)
    rows[0]["note"] = "other"
    assert analysis.compare(rows) == result
    rows[0]["attempt"] = "e" * 32
    assert analysis.compare(rows)["evidence"] != result["evidence"]


@pytest.mark.parametrize(
    ("field", "code"),
    [
        ("id", "DUPLICATE_TASK"),
        ("attempt", "DUPLICATE_TASK"),
        ("run", "DUPLICATE_TASK"),
        ("seed", "DUPLICATE_TRIAL"),
        ("project", "DIFFERENT_PROJECT"),
        ("source", "INCOMPATIBLE_SOURCE"),
    ],
)
def test_ambiguous_identity_or_seed_refused(field, code):
    a, b = task(1), task(2)
    b[field] = "d" * 64 if field == "source" else "d" * 32 if field == "project" else a[field]
    with pytest.raises(Problem, match=code):
        analysis.compare([a, b])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("samples", 0),
        ("samples", 12288.0),
        ("epoch", True),
        ("lr", 0.101),
        ("loss", math.nan),
        ("loss", -0.1),
        ("val_loss", math.inf),
        ("val_loss", 10**400),
        ("accuracy", 82),
        ("f1", "0.3"),
        ("uar", False),
        ("extra", "unexpected"),
    ],
)
def test_metrics_fail_closed(field, value):
    row = task(1)
    row["metrics"][field] = value
    with pytest.raises(Problem, match="INVALID_COMPARISON"):
        analysis.compare([row])


def test_count_limits_and_status_consistency():
    rows = [task(i) for i in range(17)]
    assert analysis.compare(rows[:16])["n"] == 16
    for bad in [
        [],
        rows,
        [{}],
        [{k: v for k, v in task(1).items() if k != "source"}],
        [dict(task(1), source="unknown")],
        [dict(task(1), state="NEW_STATE")],
        [dict(task(1), state="QUEUED")],
        [dict(task(1), epoch=0, metrics=None)],
        [dict(task(1), epoch=3)],
        [dict(task(1), metrics=None)],
        [dict(task(1), seed=True)],
        [dict(task(1), rate=0)],
    ]:
        with pytest.raises(Problem):
            analysis.compare(bad)
