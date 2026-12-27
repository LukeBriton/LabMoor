"""Check an offline TensorBoard conversion and an independently approved local import.

Run python -I -B tools/check-event-import.py --source or --require-wheel.
Use synthetic LabMoor scalar frames only. No TensorBoard installation is required.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import secrets
import struct
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Protocol

COMMON = runpy.run_path(str(Path(__file__).with_name("check-controller-series.py")))
Record = dict[str, Any]
TAGS = (
    "step/split_train/loss",
    "step/split_train/lr",
    "step/split_validation/accuracy",
    "step/split_validation/precision",
)
ROWS: list[Record] = [
    dict(step=0, split="train", loss=0.125, lr=0.03125),
    dict(step=17, split="validation", accuracy=0.7, precision=0.81),
    dict(step=128, split="train", loss=0.3413, lr=0.0),
    dict(step=4294967297, split="validation", accuracy=0.9, precision=0.73),
    dict(step=0, split="train", loss=0.875, lr=0.003),
    dict(step=5, split="validation", accuracy=0.125, precision=0.75),
]
ORIGINS = ((2, 3), (4,), (5,), (6,), (7,), (8,))


class Case(Protocol):
    folder: Path
    home: Path
    stage: str

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def frames(rows: list[Record], clock: float) -> list[bytes]:
    """Locate frame boundaries independently of the importer."""
    from labmoor.research import scalars

    meta, data = scalars.file(rows, clock)
    assert meta["axis"] == "step" and meta["events"] == len(rows)
    assert set(meta["tags"]) == set(TAGS)
    result = []
    offset = 0
    while offset < len(data):
        size = struct.unpack_from("<Q", data, offset)[0] + 16
        result.append(data[offset : offset + size])
        offset += size
    assert offset == len(data) and len(result) == len(rows) + 1
    return result


def fixture(clock: float = 1735689600.0) -> list[bytes]:
    first, second = frames(ROWS[:4], clock), frames(ROWS[4:], clock)
    assert first[0] == second[0]
    # Duplicate one complete event, then restart the step counter without a second header.
    return [first[0], first[1], *first[1:], *second[1:]]


def catalog(source: bytes) -> Record:
    tags = [
        dict(
            tag=n,
            sha256=sha(tag.encode()),
            name=tag if n < 4 else None,
            count=4 if n < 3 else 3,
            first=2 if n < 3 else 4,
            last=7 if n < 3 else 8,
        )
        for n, tag in enumerate(TAGS, 1)
    ]
    body = dict(
        format="tensorboard-catalog-1",
        source=dict(size=len(source), sha256=sha(source), tags=4, records=8),
        tags=tags,
        ignored=dict(events=0, values=0),
    )
    return dict(body, digest=sha(canonical(body)))


def trace(parts: list[bytes], preview: Record, raw: bytes, proof: bytes) -> list[Record]:
    """Reconstruct both files from the synthetic values and their physical frame locations."""
    origins, lines, points = [], [], []
    for number, part in enumerate(parts, 1):
        if number > 1:
            origins.append(
                dict(
                    frame=number,
                    offset=sum(map(len, parts[: number - 1])),
                    length=len(part),
                    sha256=sha(part),
                )
            )
    output = bytearray()
    for line, (row, numbers) in enumerate(zip(ROWS, ORIGINS, strict=True), 1):
        segment, split = int(line >= 5), "val" if row["split"] == "validation" else "train"
        step = row["step"]
        fields, values = {}, {}
        for tag, name in enumerate(("loss", "lr", "accuracy"), 1):
            if name not in row or name == "lr" and row[name] == 0:
                continue
            # The real writer serializes Summary.simple_value at binary32 precision.
            values[name] = struct.unpack("<f", struct.pack("<f", row[name]))[0]
            fields[name] = [
                dict(frame=frame, index=2 if name == "lr" else 1, tag=tag, encoding="simple32")
                for frame in numbers
            ]
        data = canonical(dict(segment=segment, split=split, step=step, **values)) + b"\n"
        lines.append(dict(line=line, sha256=sha(data), fields=fields))
        points.append(
            dict(
                line=line,
                index=line,
                offset=len(output),
                length=len(data),
                segment=segment,
                split=split,
                step=step,
                values=values,
                sha256=sha(data),
            )
        )
        output.extend(data)
    assert raw == output
    index = {k: v for k, v in preview.items() if k not in ("digest", "provenance")}
    assert proof == canonical(dict(index, lines=lines, source_frames=origins))
    assert TAGS[-1].encode() not in raw + proof + canonical(preview)
    assert b"private-" not in raw + proof
    return points


def convert(case: Case) -> tuple[Path, str, list[Record]]:
    assert "tensorboard-scalars-1" in case.call("capabilities")["capabilities"]["operator_features"]
    source = case.folder / "events.out.tfevents.private-input 训练 & 样本"
    target = case.folder / "private-copy 记录 & 证明"
    parts = fixture()
    data = b"".join(parts)
    source.write_bytes(data)
    base = ["tensorboard-convert", "--file", str(source)]
    expected = catalog(data)
    actual = case.call(*base, "--catalog")
    assert actual == dict(ok=True, catalog=expected)
    case.call(*base, "--catalog", "--omit-zero-lr", error="INVALID_REQUEST")
    case.call(*base, error="SERIES_ORDER")
    restart = [*base, "--restart-at", "7"]
    case.call(*restart, error="SERIES_NUMBER")
    command = [*restart, "--omit-zero-lr"]
    preview = case.call(*command)["preview"]
    assert preview["format"] == "tensorboard-scalars-1" and preview["source"] == expected["source"]
    assert preview["restart_at"] == [7] and preview["duplicates"] == 2 and preview["merged"] == 1
    assert preview["ignored"] == dict(events=0, values=0, unmapped=3, zero_lr=1)
    mapping = [
        dict(tag=n, sha256=sha(TAGS[n - 1].encode()), split=s, metric=m)
        for n, (s, m) in enumerate((("train", "loss"), ("train", "lr"), ("val", "accuracy")), 1)
    ]
    assert preview["mapping"] == dict(tags=mapping, omit_zero_lr=True)
    assert preview["groups"] == [
        dict(segment=0, split="train", rows=2, counts=dict(loss=2, lr=1)),
        dict(segment=0, split="val", rows=2, counts=dict(accuracy=2)),
        dict(segment=1, split="train", rows=1, counts=dict(loss=1, lr=1)),
        dict(segment=1, split="val", rows=1, counts=dict(accuracy=1)),
    ]
    selected = case.call(*restart, "--map", "3:val:accuracy", "--map", "1:train:loss")["preview"]
    assert selected["mapping"] == dict(tags=mapping[::2], omit_zero_lr=False)
    assert selected["ignored"]["unmapped"] == 7
    accepted = preview["digest"]
    assert accepted == sha(canonical({k: v for k, v in preview.items() if k != "digest"}))
    save = [*command, "--out", str(target), "--accept"]
    for rejected in (expected["digest"], selected["digest"]):
        case.call(*save, rejected, error="TENSORBOARD_CHANGED")
    source.write_bytes(b"".join(fixture(1735689601.0)))
    case.call(*save, accepted, error="TENSORBOARD_CHANGED")
    source.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    case.call(*base, "--catalog", error="TENSORBOARD_CRC")
    assert not target.exists() and not case.home.exists()
    source.write_bytes(data)
    assert case.call(*save, accepted) == dict(ok=True, preview=preview, written=True)
    case.call(*save, accepted, error="OUTPUT_EXISTS")
    rows, index = target / "measurements.jsonl", target / "provenance.json"
    raw, proof = rows.read_bytes(), index.read_bytes()
    assert preview["output"] == dict(file=rows.name, rows=len(ROWS), size=len(raw), sha256=sha(raw))
    assert preview["provenance"] == dict(file=index.name, size=len(proof), sha256=sha(proof))
    points = trace(parts, preview, raw, proof)
    check = [*command, "--verify", str(target), "--accept", accepted]
    altered = proof.replace(b'"frame":2,', b'"frame":9,', 1)
    assert altered != proof and len(altered) == len(proof)
    index.write_bytes(altered)
    case.call(*check, error="TENSORBOARD_VERIFY")
    assert index.read_bytes() == altered
    index.write_bytes(proof)
    assert case.call(*check) == dict(ok=True, preview=preview, verified=True)
    assert source.read_bytes() == data and not case.home.exists()
    return rows, accepted, points


def readback(case: Case, key: str, raw: bytes, points: list[Record]) -> None:
    select = ["--series", key]
    deadline = time.monotonic() + 30
    while True:
        info = case.call("series-info", *select)["series"]
        if info["state"] == "READY":
            break
        assert info["state"] == "QUEUED" and time.monotonic() < deadline
        time.sleep(0.15)
    assert info["sha256"] == sha(raw) and len(info["receipt"]) == 64
    response = case.call("series-data", *select)
    assert response["next"] is None and canonical(response["items"]) == canonical(points)
    for segment, split, metric in (
        (0, "train", "loss"),
        (0, "train", "lr"),
        (0, "val", "accuracy"),
        (1, "val", "accuracy"),
    ):
        group = [p for p in points if (p["segment"], p["split"]) == (segment, split)]
        samples = [
            dict(index=p["index"], line=p["line"], step=p["step"], value=p["values"][metric])
            for p in group
            if metric in p["values"]
        ]
        curve = case.call(
            "series-curve", *select, "--segment", segment, "--split", split, "--metric", metric
        )["curve"]
        assert curve["samples"] == samples and curve["method"] == "all"
        assert curve["n"] == len(samples) and curve["missing"] == len(group) - len(samples)
    export = case.folder / "private-copy 验证.jsonl"
    assert case.call("series-export", *select, "--out", export)["verified"]
    assert export.read_bytes() == raw
    assert (
        not case.call("tasks", "--limit", 1)["items"]
        and not case.call("plans", "--limit", 1)["items"]
    )


def exercise(case: Case) -> None:
    rows, accepted, points = convert(case)
    raw = rows.read_bytes()
    upload = ["series-import", "--file", str(rows), "--format", "jsonl", "--label", "事件记录"]
    review = case.call(*upload)["preview"]
    assert review["sha256"] == sha(raw) and review["summary"]["rows"] == len(ROWS)
    assert not case.home.exists()
    case.call("init")
    try:
        case.call("start")
        case.call(
            *upload, "--accept", accepted, "--request", secrets.token_hex(16), error="SERIES_DIGEST"
        )
        assert case.call("series-list")["budget"]["count"] == 0
        item = case.call(*upload, "--accept", review["sha256"], "--request", secrets.token_hex(16))[
            "series"
        ]
        readback(case, item["id"], raw, points)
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
        with COMMON["disposable"]("lm-events-") as folder:
            case = COMMON["Check"](entry, folder)
            exercise(case)
    except Exception as exc:
        stage = case.stage if case else "installation"
        frames = traceback.extract_tb(exc.__traceback__)
        line = next((t.lineno for t in reversed(frames) if t.filename == __file__), None)
        raise SystemExit(f"Event import failed during {stage} (line {line})") from None
    print(
        json.dumps(
            dict(
                edition="source" if args.source else "wheel",
                synthetic=True,
                frames=8,
                tags=4,
                segments=2,
                points=len(ROWS),
                curves=4,
                verified_export=True,
            )
        )
    )


if __name__ == "__main__":
    main()
