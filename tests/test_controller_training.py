"""Real, bounded CPU training, continuation and integrity checks."""

import hashlib
import math
import random
from copy import deepcopy
from pathlib import Path

import pytest

from labmoor.controller import training
from labmoor.private import Problem, decode, digest, encode


def test_exact_source_in_unicode_location(tmp_path, monkeypatch):
    program = Path(training.__file__).read_bytes()
    expected = hashlib.sha256(program).hexdigest()
    assert training.source() == expected
    path = tmp_path / "试验 & a.py"
    path.write_bytes(program)
    monkeypatch.setattr(training, "__file__", str(path))
    assert training.source() == expected
    checkpoint = next(training.train(0, 1, 1))[1]
    path.write_bytes(program + b"\n")
    assert training.source() != expected
    with pytest.raises(Problem, match="INVALID_CHECKPOINT"):
        training.verify(checkpoint, 0, 1)


def test_same_seed_same_curve_and_fixed_split():
    state = random.getstate()
    rows = list(training.train(17, 50, 10))
    assert rows == list(training.train(17, 50, 10))
    assert rows[0] != next(training.train(18, 50, 10))
    assert rows[0] != next(training.train(17, 49, 10))
    assert random.getstate() == state
    assert rows[-1][0]["val_loss"] < rows[0][0]["val_loss"]
    assert rows[-1][0]["loss"] < rows[0][0]["loss"]
    training_set, validation_set = training._data()
    assert (len(training_set), len(validation_set)) == (3072, 768)
    assert not set(training_set).intersection(validation_set)
    assert sum(y for x, y in training_set) == 990
    assert sum(y for x, y in validation_set) == 252
    assert training._data() == (training_set, validation_set)


def test_recompute_metrics_from_saved_weights():
    point, frame = list(training.train(23, 120, 4))[-1]
    train, validation = training._data()

    def probability(x):
        score = sum(a * b for a, b in zip(x, frame["weights"], strict=True))
        return 1 / (1 + math.exp(-score))

    def loss(rows):
        return -sum(math.log(probability(x) if y else 1 - probability(x)) for x, y in rows) / len(
            rows
        )

    pairs = [(int(probability(x) >= 0.5), y) for x, y in validation]
    f1, recall = [], []
    for label in (0, 1):
        hits = pairs.count((label, label))
        predicted = sum(p == label for p, y in pairs)
        actual = sum(y == label for p, y in pairs)
        f1.append(2 * hits / (actual + predicted))
        recall.append(hits / actual)
    assert point == pytest.approx(
        dict(
            epoch=4,
            samples=4 * len(train),
            lr=0.12,
            loss=loss(train),
            val_loss=loss(validation),
            accuracy=sum(p == y for p, y in pairs) / len(pairs),
            f1=sum(f1) / 2,
            uar=sum(recall) / 2,
        ),
        abs=1e-12,
    )


def test_resume_matches_uninterrupted_at_every_cut():
    rows = list(training.train(999999, 1000, 6))
    for count, (point, checkpoint) in enumerate(rows, 1):
        raw = encode(checkpoint)
        assert len(raw) < 4096
        frame = decode(raw)
        assert decode(encode(point)) == point
        assert frame["source"] == training.source()
        assert training.verify(frame, 999999, 1000) == count == point["epoch"]
        if count < len(rows):
            assert list(training.train(999999, 1000, 6, checkpoint=frame)) == rows[count:]
        else:
            with pytest.raises(Problem, match="CHECKPOINT_AT_LIMIT"):
                next(training.train(999999, 1000, count, checkpoint=frame))
        assert encode(frame) == raw


def test_caller_cannot_change_live_training_by_mutating_a_yield():
    stream = training.train(0, 1, 2)
    point, checkpoint = next(stream)
    point["loss"] = 0
    checkpoint["weights"][0] = 20
    assert next(stream) == list(training.train(0, 1, 2))[1]


def test_checkpoint_rejects_corruption_and_mismatched_parameters():
    frame = next(training.train(1, 10, 2))[1]
    for seed, rate in [(2, 10), (1, 20)]:
        with pytest.raises(Problem, match="INVALID_CHECKPOINT"):
            next(training.train(seed, rate, 2, checkpoint=frame))
    modified = deepcopy(frame)
    modified["weights"][0] += 0.01
    with pytest.raises(Problem, match="INVALID_CHECKPOINT"):
        next(training.train(1, 10, 2, checkpoint=modified))
    for edit in (
        dict(secret="unexpected"),
        dict(format="future"),
        dict(source="f" * 64),
        dict(epoch=0),
        dict(epoch=True),
        dict(epoch=201),
        dict(seed=True),
        dict(rate=10.0),
        dict(weights=[1.0]),
        dict(weights=[True] * 5),
        dict(weights=[10.0] * 5),
    ):
        altered = dict(frame, **edit)
        del altered["digest"]
        altered["digest"] = digest(altered)
        with pytest.raises(Problem, match="INVALID_CHECKPOINT"):
            next(training.train(1, 10, 2, checkpoint=altered))
    for bad in (math.inf, -math.inf, math.nan):
        with pytest.raises(Problem, match="INVALID_CHECKPOINT"):
            training.verify(dict(frame, weights=[bad] * 5), 1, 10)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("seed", -1),
        ("seed", 1000000),
        ("seed", False),
        ("rate", 0),
        ("rate", 1.0),
        ("rate", 1001),
        ("epochs", 0),
        ("epochs", True),
        ("epochs", 201),
    ],
)
def test_invalid_parameters_do_no_work(key, bad, monkeypatch):
    monkeypatch.setattr(training, "_data", lambda: pytest.fail("unexpected CPU work"))
    options = dict(seed=1, rate=2, epochs=3)
    options[key] = bad
    with pytest.raises(Problem, match=f"INVALID_{key.upper()}"):
        next(training.train(**options))


def test_full_epoch_budget_stays_finite():
    latest = None
    for point, frame in training.train(999999, 1000, 200):
        assert all(math.isfinite(value) for value in point.values())
        assert all(0 <= point[key] <= 1 for key in ("accuracy", "f1", "uar"))
        assert point["epoch"] == frame["epoch"]
        latest = frame
    assert latest and training.verify(latest, 999999, 1000) == 200
