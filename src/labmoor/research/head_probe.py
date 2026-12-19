"""Run a trusted project head on synthetic features. No dataset or pretrained weights."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
from typing import Any


def ensure(value: object) -> None:
    if not value:
        raise RuntimeError("HEAD_CHECK_FAILED")


def run(device: str) -> dict[str, Any]:
    torch = importlib.import_module("torch")
    head = importlib.import_module("project_head").SuperbBaseModel
    torch.set_num_threads(1)
    torch.manual_seed(749)
    if device == "cuda":
        ensure(torch.cuda.is_available() and torch.cuda.device_count() == 1)
    target = torch.device(device)
    out = Path(os.environ["LABMOOR_OUTPUT_DIR"])
    ensure(out.is_absolute() and out.is_dir() and not out.is_symlink())
    features = torch.randn(8, 7, 16, device=target)
    labels = torch.arange(8, device=target) % 4
    model = head(input_size=16, output_size=4, hidden_size=8).to(target)
    model.train()
    predictions = model(features)
    ensure(predictions.shape == (8, 4) and predictions.device.type == device)
    loss = torch.nn.functional.cross_entropy(predictions, labels)
    ensure(bool(torch.isfinite(loss)))
    before = float(loss.detach())
    print(json.dumps(dict(step=0, loss=before)), flush=True)
    loss.backward()
    updated = 0
    with torch.no_grad():
        for param in model.parameters():
            if param.grad is not None:
                ensure(bool(torch.isfinite(param.grad).all()))
                if bool(torch.count_nonzero(param.grad)):
                    param.add_(param.grad, alpha=-0.01)
                    updated += 1
    ensure(updated > 0)
    model.eval()
    with torch.no_grad():
        expected = model(features)
        final = torch.nn.functional.cross_entropy(expected, labels)
        ensure(bool(torch.isfinite(final)))
    buffer = io.BytesIO()
    torch.save(model.state_dict(), buffer)
    generated = buffer.getvalue()
    ensure(0 < len(generated) <= 1048576)
    path = out / "head.pt"
    with path.open("xb") as saved:
        ensure(saved.write(generated) == len(generated))
        saved.flush()
        os.fsync(saved.fileno())
    with path.open("rb") as saved:
        checked = saved.read(len(generated) + 1)
    ensure(generated == checked)
    # Only deserialize the exact bounded bytes just generated in this process.
    state = torch.load(io.BytesIO(checked), map_location="cpu", weights_only=True)
    restored = head(input_size=16, output_size=4, hidden_size=8)
    restored.load_state_dict(state, strict=True)
    restored.to(target).eval()
    with torch.no_grad():
        delta = float((restored(features) - expected).abs().max())
    ensure(delta <= 1e-6)
    after = float(final)
    print(json.dumps(dict(step=1, loss=after, reload_max_error=delta)), flush=True)
    return dict(
        validation="synthetic-head-v1",
        device=device,
        seed=749,
        loss_before=before,
        loss_after=after,
        updated_tensors=updated,
        reload_max_error=delta,
        checkpoint_bytes=len(checked),
        checkpoint_sha256=hashlib.sha256(checked).hexdigest(),
        history=[dict(step=0, loss=before), dict(step=1, loss=after)],
    )


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    args = parser.parse_args()
    result = run(args.device)
    out = Path(os.environ["LABMOOR_OUTPUT_DIR"])
    with (out / "metrics.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, sort_keys=True, allow_nan=False)


if __name__ == "__main__":
    main()
