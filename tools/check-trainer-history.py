"""Check a local Trainer history with a real CLI, service, durable import and readback."""

from __future__ import annotations

import argparse
import json
import runpy
import secrets
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARED = runpy.run_path(str(HERE / "check-controller-series.py"))
sha = SHARED["sha"]


def exercise(case):
    data = (HERE.parent / "examples" / "trainer.synthetic.json").read_bytes()
    source = case.folder / "private-input 训练 & history.json"
    source.write_bytes(data)
    out = case.folder / "private-copy 数据 & 曲线"
    chosen = ["trainer-convert", "--file", source]
    preview = case.call(*chosen)["preview"]
    assert preview["source"]["sha256"] == sha(data)
    assert preview["output"]["rows"] == 6 and preview["ignored"]["records"] == 1
    assert not case.home.exists()
    save = [*chosen, "--out", out, "--accept", preview["digest"]]
    source.write_bytes(data + b" ")
    case.call(*save, error="TRAINER_CHANGED")
    assert not out.exists()
    source.write_bytes(data)
    saved = case.call(*save)
    assert saved["written"] and saved["preview"] == preview
    case.call(*save, error="OUTPUT_EXISTS")
    proof = (out / "provenance.json").read_bytes()
    rows = out / "measurements.jsonl"
    raw = rows.read_bytes()
    check = [*chosen, "--verify", out, "--accept", preview["digest"]]
    assert case.call(*check)["verified"]
    altered = raw.replace(b"0.70", b"0.80")
    assert altered != raw and len(altered) == len(raw)
    rows.write_bytes(altered)
    case.call(*check, error="TRAINER_VERIFY")
    assert rows.read_bytes() == altered
    rows.write_bytes(raw)
    assert case.call(*check)["verified"]
    source.write_bytes(data.replace(b"1e-5", b"-0.0"))
    case.call(*chosen, error="SERIES_NUMBER")
    zero = case.call(*chosen, "--omit-zero-lr")["preview"]
    assert zero["ignored"]["zero_lr"] == 1 and zero["digest"] != preview["digest"]
    assert zero["output"]["rows"] == 6 and not case.home.exists()
    source.write_bytes(data)
    assert sha(raw) == preview["output"]["sha256"]
    assert sha(proof) == preview["provenance"]["sha256"]
    assert json.loads(proof)["source"] == preview["source"]
    lines = json.loads(proof)["lines"]
    assert [entry["record"] for entry in lines] == list(range(1, 7))
    upload = ["series-import", "--file", rows, "--format", "jsonl", "--label", "核对历史"]
    review = case.call(*upload)["preview"]
    assert review["sha256"] == sha(raw) and review["summary"]["rows"] == 6
    assert not case.home.exists()
    case.call("init")
    try:
        case.call("start")
        case.call("pause")
        case.call(
            *upload,
            "--accept",
            preview["digest"],
            "--request",
            secrets.token_hex(16),
            error="SERIES_DIGEST",
        )
        upload += ["--accept", sha(raw), "--request", secrets.token_hex(16)]
        item = case.call(*upload)["series"]
        assert item["state"] == "QUEUED" and case.call(*upload)["series"] == item
        select = ["--series", item["id"]]
        case.call("restart")
        assert case.call("series-info", *select)["series"]["state"] == "QUEUED"
        case.call("resume")
        deadline = time.monotonic() + 30
        while case.call("series-info", *select)["series"]["state"] != "READY":
            assert time.monotonic() < deadline
            time.sleep(0.1)
        page = case.call("series-data", *select, "--after", 0, "--limit", 6)["items"]
        history = json.loads(data)["log_history"]
        for point, line in zip(page, lines, strict=True):
            assert point["line"] == line["line"] and point["sha256"] == line["sha256"]
            assert point["step"] == history[line["record"] - 1]["step"]
        for split, metric, original in (("val", "f1", "eval_f1"), ("train", "lr", "learning_rate")):
            curve = case.call(
                "series-curve", *select, "--segment", 0, "--split", split, "--metric", metric
            )["curve"]
            assert curve["n"] == 3 and curve["missing"] == 0
            for sample in curve["samples"]:
                record = lines[sample["line"] - 1]["record"]
                assert sample["value"] == history[record - 1][original]
        assert not case.call("tasks", "--limit", 1)["items"]
        assert not case.call("plans", "--limit", 1)["items"]
        copy = case.folder / "private-copy 验证.jsonl"
        assert case.call("series-export", *select, "--out", copy)["verified"]
        assert copy.read_bytes() == raw
    finally:
        stage = case.stage
        if (case.home / "runtime.json").exists():
            assert case.call("stop")["service"] == "STOPPED"
        case.stage = stage


def main():
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--require-wheel", action="store_true")
    args = parser.parse_args()
    case = None
    try:
        entry = SHARED["app"](args.require_wheel)
        with tempfile.TemporaryDirectory(prefix="lm-trainer-") as folder:
            case = SHARED["Check"](entry, Path(folder).resolve())
            exercise(case)
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"Trainer conversion check failed during {stage}") from None
    source = "wheel" if args.require_wheel else "source"
    print(
        f"{source}: Trainer history, changed source, two approvals, restart, six rows, "
        "two curves and verified export passed"
    )


if __name__ == "__main__":
    main()
