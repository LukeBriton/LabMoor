"""Check offline sparse CSV conversion and trace a separate local import back to source lines.

Run with python -I -B tools/check-lightning.py --source or --require-wheel.
Only generated data and a disposable local controller are used.
"""

from __future__ import annotations

import argparse
import csv
import json
import runpy
import secrets
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

COMMON = runpy.run_path(str(Path(__file__).with_name("check-controller-series.py")))
sha = COMMON["sha"]
Record = dict[str, Any]


class Case(Protocol):
    folder: Path
    home: Path
    stage: str

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


CSV = (
    'step,epoch,train_loss,lr,val/loss,val_acc,"PRIVATE,score",PRIVATE_note\r\n'
    '10,0,0.543210,,,,,"PRIVATE,稀疏"\r\n'
    "10,,,5e-4,0.417500,,,PRIVATE_b\r\n"
    "10,,,,0.4175,0.801234,0.701573,PRIVATE_c\r\n"
    "11,0,0.430225,-0.0,,,,PRIVATE_d\r\n"
    "11,0,,,0.385117,,0.720425,PRIVATE_e\r\n"
    "12,1,,,,,,PRIVATE_summary\r\n"
    "0,0,0.612783,3.0e-4,0.580118,0.654920,0.661122,PRIVATE_restart"
).encode("utf-8")

# The final score is a synthetic F1 value. The converter cannot infer it from the header.
COLUMNS = {
    ("train", "loss"): 3,
    ("train", "lr"): 4,
    ("val", "loss"): 5,
    ("val", "accuracy"): 6,
    ("val", "f1"): 7,
}
ORIGINS: list[tuple[int, str, int, dict[str, list[int]]]] = [
    (0, "train", 10, dict(epoch=[2], loss=[2], lr=[3])),
    (0, "val", 10, dict(loss=[3, 4], accuracy=[4], f1=[4])),
    (0, "train", 11, dict(epoch=[5], loss=[5])),
    (0, "val", 11, dict(epoch=[6], loss=[6], f1=[6])),
    (1, "train", 0, dict(epoch=[8], loss=[8], lr=[8])),
    (1, "val", 0, dict(epoch=[8], loss=[8], accuracy=[8], f1=[8])),
]


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def location(lines: list[bytes], line: int) -> Record:
    raw = lines[line - 1]
    return dict(
        line=line, offset=sum(map(len, lines[: line - 1])), length=len(raw), sha256=sha(raw)
    )


def trace(preview: Record, proof: bytes, raw: bytes) -> list[Record]:
    """Derive the expected index and each imported point independently of LabMoor."""
    original = CSV.splitlines(keepends=True)
    cells = list(csv.reader(CSV.decode("utf-8").splitlines(), strict=True))
    rows = raw.splitlines(keepends=True)
    assert len(rows) == len(ORIGINS) == preview["output"]["rows"]
    assert b"0.417500" in rows[1] and b"5e-4" in rows[0]
    assert b"PRIVATE" not in raw + proof + canonical(preview)
    index = {k: v for k, v in preview.items() if k not in ("digest", "provenance")}
    index["source_lines"] = [location(original, n) for n in (1, 2, 3, 4, 5, 6, 8)]
    index["lines"] = []
    points = []
    for line, (segment, split, step, fields) in enumerate(ORIGINS, 1):
        where = location(rows, line)
        index["lines"].append(dict(line=line, sha256=where["sha256"], fields=fields))
        values: dict[str, int | float] = {}
        for name, sources in fields.items():
            column = 2 if name == "epoch" else COLUMNS[split, name]
            tokens = [cells[n - 1][column - 1] for n in sources]
            assert all(int(cells[n - 1][0]) == step for n in sources)
            assert len(set(map(Decimal, tokens))) == 1
            values[name] = int(tokens[0]) if name == "epoch" else float(tokens[0])
        points.append(
            dict(**where, index=line, segment=segment, split=split, step=step, values=values)
        )
    assert proof == canonical(index)
    return points


def convert(case: Case) -> tuple[Path, str, list[Record]]:
    capabilities = case.call("capabilities")["capabilities"]
    assert "lightning-csv-1" in capabilities["operator_features"]
    source = case.folder / "private-input 稀疏 & 指标.csv"
    output = case.folder / "private-copy 数字 & 索引"
    source.write_bytes(CSV)
    command = ["lightning-convert", "--file", str(source), "--restart-at", "8"]
    case.call(*command, error="SERIES_NUMBER")
    command.append("--omit-zero-lr")
    default = case.call(*command)["preview"]
    assert default["ignored"]["columns"] == 2
    for (split, name), column in COLUMNS.items():
        command.extend(["--map", f"{column}:{split}:{name}"])
    preview = case.call(*command)["preview"]
    assert preview["format"] == "lightning-csv-1" and preview["restart_at"] == [8]
    assert preview["source"] == dict(size=len(CSV), records=7, columns=8, sha256=sha(CSV))
    assert preview["mapping"] == dict(
        step=1,
        epoch=2,
        omit_zero_lr=True,
        columns=[dict(column=n, split=s, metric=m) for (s, m), n in COLUMNS.items()],
    )
    assert preview["ignored"] == dict(records=1, columns=1, cells=7, zero_lr=1)
    assert preview["merged"] == 2 and preview["duplicates"] == 1
    digest = preview["digest"]
    assert digest == sha(canonical({k: v for k, v in preview.items() if k != "digest"}))
    save = [*command, "--out", str(output), "--accept"]
    case.call(*save, default["digest"], error="LIGHTNING_CHANGED")
    source.write_bytes(CSV.replace(b"PRIVATE_summary", b"PRIVATE_changed"))
    case.call(*save, digest, error="LIGHTNING_CHANGED")
    source.write_bytes(CSV.replace(b"0.4175,", b"0.417500000000000001,"))
    case.call(*save, digest, error="LIGHTNING_CONFLICT")
    assert not output.exists()
    source.write_bytes(CSV)
    saved = case.call(*save, digest)
    assert saved["preview"] == preview and saved["written"] is True
    case.call(*save, digest, error="OUTPUT_EXISTS")
    rows = output / "measurements.jsonl"
    index = output / "provenance.json"
    raw, proof = rows.read_bytes(), index.read_bytes()
    assert sha(raw) == preview["output"]["sha256"] and sha(proof) == preview["provenance"]["sha256"]
    points = trace(preview, proof, raw)
    check = [*command, "--verify", str(output), "--accept", digest]
    altered = proof.replace(b'"line":2,', b'"line":9,', 1)
    assert altered != proof and len(altered) == len(proof)
    index.write_bytes(altered)
    case.call(*check, error="LIGHTNING_VERIFY")
    assert index.read_bytes() == altered
    index.write_bytes(proof)
    verified = case.call(*check)
    assert verified["preview"] == preview and verified["verified"] is True
    assert source.read_bytes() == CSV and not case.home.exists()
    return rows, digest, points


def readback(case: Case, key: str, points: list[Record], raw: bytes) -> None:
    select = ["--series", key]
    deadline = time.monotonic() + 30
    while True:
        info = case.call("series-info", *select)["series"]
        if info["state"] == "READY":
            break
        assert info["state"] == "QUEUED" and time.monotonic() < deadline
        time.sleep(0.15)
    assert info["sha256"] == sha(raw) and len(info["receipt"]) == 64
    data = case.call("series-data", *select)
    assert data["next"] is None and canonical(data["items"]) == canonical(points)
    for segment, split, metric in ((0, "val", "f1"), (0, "train", "lr"), (1, "val", "accuracy")):
        curve = case.call(
            "series-curve", *select, "--segment", segment, "--split", split, "--metric", metric
        )["curve"]
        group = [p for p in points if (p["segment"], p["split"]) == (segment, split)]
        samples = [
            dict(index=p["index"], line=p["line"], step=p["step"], value=p["values"][metric])
            for p in group
            if metric in p["values"]
        ]
        assert curve["method"] == "all" and curve["samples"] == samples
        assert curve["n"] == len(samples) and curve["missing"] == len(group) - len(samples)
    copy = case.folder / "private-copy 独立回读.jsonl"
    assert case.call("series-export", *select, "--out", copy)["verified"]
    assert copy.read_bytes() == raw
    assert not case.call("tasks", "--limit", 1)["items"]
    assert not case.call("plans", "--limit", 1)["items"]


def exercise(case: Case) -> None:
    rows, digest, points = convert(case)
    raw = rows.read_bytes()
    upload = ["series-import", "--file", str(rows), "--format", "jsonl", "--label", "稀疏记录"]
    review = case.call(*upload)["preview"]
    assert review["sha256"] == sha(raw) and review["summary"]["rows"] == len(points)
    assert not case.home.exists()
    case.call("init")
    try:
        case.call("start")
        assert case.call("pause")["mode"] == "PAUSED"
        case.call(
            *upload, "--accept", digest, "--request", secrets.token_hex(16), error="SERIES_DIGEST"
        )
        assert case.call("series-list")["budget"]["count"] == 0
        upload.extend(["--accept", review["sha256"], "--request", secrets.token_hex(16)])
        item = case.call(*upload)["series"]
        assert item["state"] == "QUEUED" and case.call(*upload)["series"] == item
        case.call("restart")
        assert case.call("series-info", "--series", item["id"])["series"] == item
        assert case.call("resume")["mode"] == "RUNNING"
        readback(case, item["id"], points, raw)
    finally:
        stage = case.stage
        if (case.home / "runtime.json").exists():
            assert case.call("stop")["service"] == "STOPPED"
        case.stage = stage


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true")
    mode.add_argument("--require-wheel", action="store_true")
    args = parser.parse_args()
    case = None
    try:
        entry = COMMON["app"](args.require_wheel)
        with COMMON["disposable"]("lm-lightning-") as folder:
            case = COMMON["Check"](entry, folder)
            exercise(case)
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"Lightning CSV check failed during {stage}") from None
    edition = "source" if args.source else "wheel"
    print(
        f"{edition} passed sparse CSV conversion, evidence, two approvals, restart, "
        "six points, three curves and byte-identical export"
    )


if __name__ == "__main__":
    main()
