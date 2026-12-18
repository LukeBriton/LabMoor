"""CPU-only example. Fit a noisy line and evaluate an independent set using the stdlib."""

import argparse
import json
import os
import random
import time
from pathlib import Path


def samples(seed: int, n: int) -> list[tuple[float, float]]:
    rng = random.Random(seed)
    return [
        (x, 2.0 * x - 0.75 + rng.gauss(0, 0.05)) for x in (rng.uniform(-1, 1) for _ in range(n))
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=30)
    parser.add_argument("--seed", type=int, default=17)
    args = parser.parse_args()
    if not 1 <= args.steps <= 250 or not 0 <= args.seed <= 1_000_000:
        parser.error("Choose 1 to 250 steps and a seed from 0 to 1000000.")
    start = time.monotonic()
    training = samples(args.seed, 1200)
    held_out = samples(args.seed + 1, 300)
    weight = bias = 0.0
    history = []
    for step in range(1, args.steps + 1):
        dw = db = 0.0
        for x, y in training:
            error = weight * x + bias - y
            dw += error * x
            db += error
        weight -= 0.6 * dw / len(training)
        bias -= 0.6 * db / len(training)
        train_loss = sum((weight * x + bias - y) ** 2 for x, y in training) / len(training)
        val_loss = sum((weight * x + bias - y) ** 2 for x, y in held_out) / len(held_out)
        row = dict(step=step, loss=train_loss, validation_loss=val_loss)
        print(json.dumps(row, allow_nan=False), flush=True)
        history.append(row)
    output = Path(os.environ["LABMOOR_OUTPUT_DIR"])
    record = dict(
        task="regression",
        device="cpu",
        seed=args.seed,
        train_samples=len(training),
        validation_samples=len(held_out),
        history=history,
        elapsed_seconds=time.monotonic() - start,
        **history[-1],
    )
    with (output / "metrics.json").open("x", encoding="utf-8") as stream:
        json.dump(record, stream, allow_nan=False)


if __name__ == "__main__":
    main()
