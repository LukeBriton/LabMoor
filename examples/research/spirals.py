"""Small reproducible PyTorch classifier. One process, generated points, no downloads."""

import argparse
import json
import math
import os
import time
from pathlib import Path


def main() -> None:
    import torch

    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--steps", type=int, default=250)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--width", type=int, default=32)
    parser.add_argument("--checkpoint", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.steps <= 4000 or not 4 <= args.width <= 128:
        parser.error("Use 1–4000 steps and 4–128 hidden units.")
    if args.device == "cuda" and (not torch.cuda.is_available() or torch.cuda.device_count() != 1):
        raise RuntimeError("One visible CUDA device is required.")
    output = Path(os.environ["LABMOOR_OUTPUT_DIR"])
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    device = torch.device(args.device)
    size = 768
    y = torch.arange(size, device=device) % 3
    radius = torch.rand(size, device=device) * 0.95 + 0.05
    angle = radius * 5.5 + y * (2 * math.pi / 3) + torch.randn_like(radius) * 0.13
    x = torch.stack([radius * torch.sin(angle), radius * torch.cos(angle)], 1)
    net = torch.nn.Sequential(
        torch.nn.Linear(2, args.width),
        torch.nn.Tanh(),
        torch.nn.Linear(args.width, args.width),
        torch.nn.Tanh(),
        torch.nn.Linear(args.width, 3),
    ).to(device)
    if next(net.parameters()).device.type != args.device:
        raise RuntimeError("Device mismatch.")
    start = time.monotonic()
    print(
        json.dumps({"task": "synthetic_spirals", "device": args.device, "steps": args.steps}),
        flush=True,
    )
    history = []
    for step in range(1, args.steps + 1):
        net.zero_grad(set_to_none=True)
        loss = torch.nn.functional.cross_entropy(net(x[:600]), y[:600])
        loss.backward()
        with torch.no_grad():
            for parameter in net.parameters():
                parameter.add_(parameter.grad, alpha=-0.25)
            if step == 1 or step % max(1, args.steps // 20) == 0 or step == args.steps:
                logits = net(x[600:])
                accuracy = (logits.argmax(1) == y[600:]).float().mean().item()
                row = {"step": step, "loss": loss.item(), "accuracy": accuracy}
                history.append(row)
                print(json.dumps(row, allow_nan=False), flush=True)
    if args.device == "cuda":
        torch.cuda.synchronize()
    result = {
        "task": "synthetic_spirals",
        "device": args.device,
        "seed": args.seed,
        "width": args.width,
        "train_size": 600,
        "validation_size": size - 600,
        "elapsed_seconds": time.monotonic() - start,
        "history": history,
        **history[-1],
    }
    (output / "metrics.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    if args.checkpoint:
        torch.save(net.state_dict(), output / "epoch.pt")


if __name__ == "__main__":
    main()
