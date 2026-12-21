"""Examples work with the v3 environment and a local, empty output directory."""

import json
import os
import subprocess
import sys
from pathlib import Path

from labmoor.research import protocol
from labmoor.snapshot import policy


def test_stdlib_fit(tmp_path):
    script = Path(__file__).resolve().parents[1] / "examples" / "research" / "linear_fit.py"
    for name in ("linear_fit.py", "spirals.py", "dual_train.py"):
        protocol.paths([name])
        policy.clean(script.with_name(name).read_bytes())
    argv = [sys.executable, "-I", "-B", "-S", str(script), "--steps", "30"]
    env = dict(os.environ, LABMOOR_OUTPUT_DIR=str(tmp_path))
    result = subprocess.run(argv, cwd=tmp_path, env=env, capture_output=True, timeout=15)
    assert result.returncode == 0 and not result.stderr
    expected = [json.loads(row) for row in result.stdout.splitlines()]
    key = tmp_path / "metrics.json"
    original = key.read_bytes()
    data = json.loads(original)
    assert data["history"] == expected and len(expected) == 30
    assert data["loss"] < 0.005 and data["validation_loss"] < 0.005
    assert data["device"] == "cpu" and data["train_samples"] == 1200
    blocked = subprocess.run(argv, cwd=tmp_path, env=env, capture_output=True, timeout=15)
    assert blocked.returncode and key.read_bytes() == original
