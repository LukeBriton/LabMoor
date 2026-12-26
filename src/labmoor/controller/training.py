"""Single-threaded, deterministic binary classification on a fixed synthetic split."""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from pathlib import Path

from ..private import Record, digest, require
from ..snapshot import policy

FORMAT = "local-classifier-1"
TRAIN_SIZE = 3072
VALIDATION_SIZE = 768
BATCH = 32
DIMENSIONS = 5
Example = tuple[tuple[float, ...], int]


def source() -> str:
    """Identify this exact program, independent of its installation directory."""
    return policy.hash_bytes(policy.stable(Path(__file__).absolute(), 128 * 1024))


def parameters(seed: int, rate: int, epochs: int) -> None:
    require(type(seed) is int and 0 <= seed <= 999999, "INVALID_SEED")
    require(type(rate) is int and 1 <= rate <= 1000, "INVALID_RATE")
    require(type(epochs) is int and 1 <= epochs <= 200, "INVALID_EPOCHS")


def _data() -> tuple[list[Example], list[Example]]:
    """Keep examples and split fixed across seeds, including the label noise."""
    rng = random.Random(17429)
    rows: list[Example] = []
    for _ in range(TRAIN_SIZE + VALIDATION_SIZE):
        x, y = rng.uniform(-1, 1), rng.uniform(-1, 1)
        cross, curve = x * y, x * x - y * y
        score = cross + 0.18 * x - 0.24 * y + 0.22 * curve + rng.uniform(-0.3, 0.3)
        rows.append(((1.0, x, y, cross, curve), int(score > 0.2)))
    return rows[:TRAIN_SIZE], rows[TRAIN_SIZE:]


def _score(weights: list[float], features: tuple[float, ...]) -> float:
    return sum(w * x for w, x in zip(weights, features, strict=True))


def _update(data: list[Example], weights: list[float], seed: int, epoch: int, lr: float) -> None:
    # The permutation depends on the absolute epoch, never on past generator state.
    order = list(range(len(data)))
    random.Random((seed << 8) | epoch).shuffle(order)
    for start in range(0, len(order), BATCH):
        gradient = [0.0] * DIMENSIONS
        for index in order[start : start + BATCH]:
            features, label = data[index]
            score = _score(weights, features)
            exp = math.exp(-abs(score))
            probability = (1.0 if score >= 0 else exp) / (1.0 + exp)
            for i, x in enumerate(features):
                gradient[i] += (probability - label) * x
        for i, value in enumerate(gradient):
            weights[i] -= lr * value / BATCH


def _loss(score: float, label: int) -> float:
    """Binary cross-entropy in nats, stable even at extreme logits."""
    return max(0.0, score) - label * score + math.log1p(math.exp(-abs(score)))


def _measure(
    train: list[Example], validation: list[Example], weights: list[float], epoch: int, lr: float
) -> Record:
    loss = sum(_loss(_score(weights, x), y) for x, y in train) / len(train)
    val_loss = 0.0
    counts = [[0, 0], [0, 0]]
    for features, label in validation:
        score = _score(weights, features)
        val_loss += _loss(score, label)
        counts[label][int(score >= 0)] += 1
    (tn, fp), (fn, tp) = counts
    return dict(
        epoch=epoch,
        samples=len(train) * epoch,
        lr=lr,
        loss=loss,
        val_loss=val_loss / len(validation),
        accuracy=(tp + tn) / len(validation),
        f1=tp / (2 * tp + fp + fn) + tn / (2 * tn + fp + fn),
        uar=(tp / (tp + fn) + tn / (tn + fp)) / 2,
    )


def verify(checkpoint: Record, seed: int, rate: int) -> int:
    """Check a local continuation frame. The caller must pin its ledger identity separately."""
    parameters(seed, rate, 1)
    error = "INVALID_CHECKPOINT"
    require(
        type(checkpoint) is dict
        and set(checkpoint) == {"format", "source", "seed", "rate", "epoch", "weights", "digest"}
        and checkpoint["format"] == FORMAT
        and checkpoint["source"] == source()
        and type(checkpoint["seed"]) is int
        and checkpoint["seed"] == seed
        and type(checkpoint["rate"]) is int
        and checkpoint["rate"] == rate,
        error,
        3,
    )
    epoch = checkpoint["epoch"]
    weights = checkpoint["weights"]
    require(type(epoch) is int and 1 <= epoch <= 200, error, 3)
    # Each coordinate changes by at most lr per mini-batch.
    bound = 1.0 + epoch * (TRAIN_SIZE // BATCH) * (rate / 1000)
    require(
        type(weights) is list
        and len(weights) == DIMENSIONS
        and all(type(w) is float and abs(w) <= bound for w in weights),
        error,
        3,
    )
    body = {key: value for key, value in checkpoint.items() if key != "digest"}
    require(checkpoint["digest"] == digest(body), error, 3)
    return int(epoch)


def train(
    seed: int, rate: int, epochs: int, *, checkpoint: Record | None = None
) -> Iterator[tuple[Record, Record]]:
    """Yield post-update metrics and independent JSON checkpoints up to a total epoch limit."""
    parameters(seed, rate, epochs)
    program = source()
    if checkpoint is None:
        start = 0
        rng = random.Random(seed)
        weights = [rng.uniform(-0.25, 0.25) for _ in range(DIMENSIONS)]
    else:
        start = verify(checkpoint, seed, rate)
        require(start < epochs, "CHECKPOINT_AT_LIMIT", 3)
        weights = list(checkpoint["weights"])
    training, validation = _data()
    lr = rate / 1000
    for epoch in range(start + 1, epochs + 1):
        _update(training, weights, seed, epoch, lr)
        point = _measure(training, validation, weights, epoch, lr)
        frame = dict(
            format=FORMAT,
            source=program,
            seed=seed,
            rate=rate,
            epoch=epoch,
            weights=weights.copy(),
        )
        yield point, dict(frame, digest=digest(frame))
