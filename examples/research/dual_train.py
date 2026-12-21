"""Generated data, one Python process. Explicit CPU smoke mode never substitutes for two GPUs."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def main() -> None:
    import torch
    from torch import nn

    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=("cuda", "cpu"), required=True)
    parser.add_argument("--steps", type=int, default=120)
    parser.add_argument("--seed", type=int, default=17)
    args = parser.parse_args()
    if not 1 <= args.steps <= 2000:
        parser.error("Use 1 to 2000 steps.")
    output = Path(os.environ["LABMOOR_OUTPUT_DIR"])
    dual = args.device == "cuda"
    if dual and (not torch.cuda.is_available() or torch.cuda.device_count() != 2):
        raise RuntimeError("Two visible CUDA devices are required.")
    device = torch.device("cuda:0" if dual else "cpu")
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)

    class Classifier(nn.Module):
        def __init__(self):
            super().__init__()
            self.net = nn.Sequential(nn.Linear(24, 64), nn.ReLU(), nn.Linear(64, 4))

        def forward(self, inputs):
            # The per-example ordinal travels through the same scatter and gather as logits.
            ordinal = inputs.device.index if inputs.is_cuda else -1
            markers = torch.full((inputs.size(0),), ordinal, dtype=torch.long, device=inputs.device)
            return self.net(inputs), markers

    base = Classifier().to(device)
    model = nn.DataParallel(base, device_ids=[0, 1], output_device=0) if dual else base
    x = torch.randn(1024, 24, device=device)
    y = (x @ torch.randn(24, 4, device=device)).argmax(1)
    history = []
    start = time.monotonic()

    def forward(batch):
        logits, ordinals = model(batch)
        if dual:
            first, second = ordinals.chunk(2)
            if not (bool((first == 0).all()) and bool((second == 1).all())):
                raise RuntimeError("Unexpected CUDA batch distribution.")
        return logits

    def evaluate(start_at, stop_at):
        model.eval()
        with torch.no_grad():
            pred = forward(x[start_at:stop_at])
            labels = y[start_at:stop_at]
            return dict(
                loss=nn.functional.cross_entropy(pred, labels).item(),
                accuracy=(pred.argmax(1) == labels).float().mean().item(),
            )

    print(json.dumps(dict(stage="start", device=args.device, steps=args.steps)), flush=True)
    for step in range(1, args.steps + 1):
        model.train()
        model.zero_grad(set_to_none=True)
        logits = forward(x[:768])
        loss = nn.functional.cross_entropy(logits, y[:768])
        loss.backward()
        with torch.no_grad():
            for weight in base.parameters():
                weight.add_(weight.grad, alpha=-0.18)
        if step == 1 or step == args.steps or step % max(1, args.steps // 40) == 0:
            valid = evaluate(768, 896)
            row = dict(
                stage="train",
                step=step,
                steps=args.steps,
                loss=loss.item(),
                validation_loss=valid["loss"],
                validation_accuracy=valid["accuracy"],
                elapsed_seconds=round(time.monotonic() - start, 4),
            )
            print(json.dumps(row, allow_nan=False), flush=True)
            history.append(row)
    test = evaluate(896, 1024)
    final = dict(
        stage="complete",
        split="test",
        step=args.steps,
        steps=args.steps,
        test_accuracy=test["accuracy"],
        test_loss=test["loss"],
        elapsed_seconds=round(time.monotonic() - start, 4),
    )
    print(json.dumps(final, allow_nan=False), flush=True)
    result = dict(
        **final,
        history=history,
        device=args.device,
        seed=args.seed,
        batch_per_device=[384, 384] if dual else [768],
    )
    with (output / "metrics.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, allow_nan=False)


if __name__ == "__main__":
    main()
