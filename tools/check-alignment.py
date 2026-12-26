"""Reproduce local measurement comparison using one isolated Python, two fresh roots.

Run with python -I -B tools/check-alignment.py --source (or --require-wheel).
No existing controller, user file, external service or third-party dependency is needed.
"""

from __future__ import annotations

import argparse
import json
import os
import runpy
import secrets
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

COMMON = runpy.run_path(str(Path(__file__).with_name("check-controller-series.py")))
sha = COMMON["sha"]
MAX_STEP = 2**53 - 1
CSV = (
    b"segment,step,split,f1,samples\r\n"
    b"0,5,val,0.75,2\n"
    b"1,0,val,0.25,0\r\n"
    b"1,0,train,0.875,3\n"
    b"1,1,val,,1\n"
    b"1,3,val,,3\r\n"
    b"1,7,val,0.5,7\n"
    b"1,8,val,0.5,8\n"
    b"1,9,val,0.75,9\r\n"
    b"1,9007199254740991,val,0.125,9007199254740991"
)
JSONL = (
    b'{"segment":0,"step":0,"split":"val","f1":1}\n'
    b'{"segment":63,"step":0,"split":"val","f1":5e-1}\r\n'
    b'{"segment":63,"step":1,"split":"val","f1":0.625}\n'
    b'{"segment":63,"step":2,"split":"val","f1":0}\r\n'
    b'{"segment":63,"step":3,"split":"val","f1":null,"samples":3}\n'
    b'{"segment":63,"step":8,"split":"val","samples":8}\r\n'
    b'{"segment":63,"step":9,"split":"val","f1":0.375}\n'
    b'{"segment":63,"step":9007199254740991,"split":"val","f1":0.375}'
)
# Hand-checked union: step, physical lines, values, candidate minus baseline.
EXPECTED = (
    (0, 3, 2, 0.25, 0.5, 0.25),
    (1, 5, 3, None, 0.625, None),
    (2, None, 4, None, 0.0, None),
    (3, 6, 5, None, None, None),
    (7, 7, None, 0.5, None, None),
    (8, 8, 6, 0.5, None, None),
    (9, 9, 7, 0.75, 0.375, -0.375),
    (MAX_STEP, 10, 8, 0.125, 0.375, 0.25),
)
HEADER = (
    "index,step,baseline_line,baseline_offset,baseline_length,baseline,"
    "candidate_line,candidate_offset,candidate_length,candidate,delta\r\n"
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def trace(raw, line, value):
    if line is None:
        return None
    parts = raw.splitlines(keepends=True)
    return dict(
        line=line, offset=sum(map(len, parts[: line - 1])), length=len(parts[line - 1]), value=value
    )


def reference(preview):
    """Compute expected JSON, CSV and evidence independently of the product parser."""
    rows, samples, table = [], [], [HEADER]
    for i, (step, a, b, x, y, delta) in enumerate(EXPECTED, 1):
        left, right = trace(CSV, a, x), trace(JSONL, b, y)
        point = dict(index=i, step=step, baseline=x, candidate=y, delta=delta)
        samples.append(point)
        rows.append(dict(point, baseline=left, candidate=right))
        fields = [i, step]
        for side in (left, right):
            fields.extend(side.values() if side else [None] * 4)
        fields.append(delta)
        table.append(",".join("" if v is None else str(v) for v in fields) + "\r\n")
    comparison = dict(
        total=8,
        n=3,
        baseline_only=2,
        candidate_only=2,
        neither=1,
        low=samples[6],
        high=samples[0],
        last=samples[7],
        sampling="all",
        samples=samples,
    )
    data = canonical(dict(preview=preview, comparison=comparison, rows=rows))
    files = {"comparison.json": data, "aligned.csv": "".join(table).encode("ascii")}
    return rows, dict(comparison, evidence=sha(data)), files


@contextmanager
def serving(case):
    try:
        case.call("start")
        yield
    finally:
        stage = case.stage
        if (case.home / "runtime.json").exists():
            assert case.call("stop")["service"] == "STOPPED"
        case.stage = stage


def upload(case, raw, fmt, label):
    file = case.folder / ("private-input 样本 & " + fmt + "." + fmt)
    file.write_bytes(raw)
    args = ["series-import", "--file", file, "--format", fmt, "--label", label]
    preview = case.call(*args)["preview"]
    assert preview["sha256"] == sha(raw) and preview["size"] == len(raw)
    item = case.call(*args, "--accept", sha(raw), "--request", secrets.token_hex(16))["series"]
    assert item["state"] == "QUEUED" and item["receipt"] is None
    return item["id"]


def side(case, key, segment, raw):
    result = case.call("series-info", "--series", key)
    item = result["series"]
    selected = {k: item[k] for k in ("id", "label", "format", "size", "sha256")}
    proof = sha(canonical(["local-measurements-1", selected, result["summary"]]))
    assert item["receipt"] == proof and item["sha256"] == sha(raw)
    selected.pop("size")
    return dict(
        **selected, receipt=proof, segment=segment, rows=7, n=5, first_step=0, last_step=MAX_STEP
    )


def ingest(case):
    case.call("pause")
    left = upload(case, CSV, "csv", "基线 A")
    right = upload(case, JSONL, "jsonl", "候选 B")
    selectors = dict(
        baseline=left,
        baseline_segment=1,
        candidate=right,
        candidate_segment=63,
        split="val",
        metric="f1",
    )
    args = ["series-compare"]
    for k, v in selectors.items():
        args.extend(("--" + k.replace("_", "-"), v))
    case.call(*args, error="SERIES_NOT_READY")
    case.call("resume")
    deadline = time.monotonic() + 30
    while True:
        items = case.call("series-list")["items"]
        assert {i["id"] for i in items} == {left, right}
        if all(i["state"] == "READY" for i in items):
            break
        assert time.monotonic() < deadline
        time.sleep(0.1)
    preview = dict(
        format="local-alignment-1",
        baseline=side(case, left, 1, CSV),
        candidate=side(case, right, 63, JSONL),
        direction="candidate_minus_baseline",
        split="val",
        metric="f1",
    )
    return args, selectors, dict(preview, digest=sha(canonical(preview)))


def no_delegation(case, selectors, reviewed, evidence):
    from labmoor.agent import controller
    from labmoor.controller import client
    from labmoor.private import Problem

    project = case.call("register", "--name", "只读项目")["project"]["id"]
    grant = case.call("grant", "--role", "read", "--project", project, "--seconds", 600)["grant"][
        "id"
    ]
    assert "features" not in client.call(case.home, "health", {}, grant=grant)
    for action, extra in (
        ("series-compare", {}),
        ("series-compare-export", dict(evidence=evidence)),
    ):
        params = dict(selectors, reviewed=reviewed, **extra)
        try:
            client.call(case.home, action, params, grant=grant)
        except Problem as exc:
            assert exc.code == "PERMISSION_DENIED"
        else:
            raise AssertionError("Unexpected delegated measurement access")
        name = controller.PREFIX + action.replace("-", "_")
        blocked = controller.invoke(case.home, grant, name, params, True)
        assert blocked["isError"] and blocked["content"][0]["text"] == "NOT_SHARED"


def publish(case, call, evidence, files):
    directory = "comparisons/" + evidence
    expected = dict(ok=True, evidence=evidence, directory=directory)
    for field, name in (("json", "comparison.json"), ("csv", "aligned.csv")):
        raw = files[name]
        expected[field] = dict(file=name, bytes=len(raw), sha256=sha(raw))
    assert case.call(*call) == expected
    folder = case.home / directory
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == files
    if os.name != "nt":
        assert not any(p.stat().st_mode & 0o077 for p in [folder, *folder.iterdir()])
    return folder


def exercise(case):
    import labmoor
    from labmoor.controller import identity

    case.call("init")
    with serving(case):
        health = case.call("health")
        assert health["build"] == identity.build() and health["version"] == labmoor.__version__
        assert "local-alignment-1" in health["features"]
        args, selectors, preview = ingest(case)
        assert case.call(*args) == dict(ok=True, preview=preview)
        rows, comparison, files = reference(preview)
        evidence = comparison["evidence"]
        review = [*args, "--reviewed", preview["digest"]]
        export = [*review, "--export", evidence]
        case.call(*args, "--limit", 1, error="INVALID_REQUEST")
        case.call(*args, "--from-step", 0, error="INVALID_REQUEST")
        case.call(*args, "--export", evidence, error="INVALID_REQUEST")
        case.call(*args, "--reviewed", evidence, error="COMPARISON_REVIEW_REQUIRED")
        case.call(*review, "--export", preview["digest"], error="COMPARISON_CHANGED")
        case.call(*export, "--limit", 1, error="INVALID_REQUEST")
        case.call(*review, "--from-step", 0, "--after", 0, error="INVALID_REQUEST")
        no_delegation(case, selectors, preview["digest"], evidence)
        for start, end in [(0, 1), (1, 5), (5, 8), (8, 8)]:
            after = ["--after", rows[start - 1]["step"]] if start else []
            page = case.call(*review, *after, "--limit", max(1, end - start))
            cursor = rows[end - 1]["step"] if end < len(rows) else None
            assert canonical(page) == canonical(
                dict(
                    ok=True,
                    preview=preview,
                    comparison=comparison,
                    items=rows[start:end],
                    next=cursor,
                )
            )
        jump = case.call(*review, "--from-step", 4, "--limit", 1)
        assert jump["items"] == [rows[4]] and jump["next"] == 7
        assert jump["comparison"] == comparison
        assert not any((case.home / "comparisons").glob("*"))
        original = publish(case, export, evidence, files)
        case.call("pause")
        case.call("restart")
        restarted = case.call("health")
        assert restarted["instance"] != health["instance"] and restarted["mode"] == "PAUSED"
        assert {p.name: p.read_bytes() for p in original.iterdir()} == files
        publish(case, export, evidence, files)
    archive = case.folder / "停机备份 & 历史.lmb"
    saved = case.call("backup", "--output", archive)
    history = archive.read_bytes()
    assert saved["sha256"] == sha(history) and evidence.encode() not in history
    counts = saved["counts"]
    assert counts["series"] == counts["series_ready"] == 2 and counts["shared"] == 1
    assert counts["series_bytes"] == len(CSV) + len(JSONL)
    assert counts["series_reserved"] == counts["series_queued"] == 0
    params = ["--file", archive, "--sha256", sha(history)]
    assert case.call("verify-backup", *params) == saved
    case.home = case.folder / "恢复 & 比较"
    dry = case.call("restore", *params, "--dry-run")
    assert dry["dry_run"] and not dry["restored"] and not case.home.exists()
    result = case.call("restore", *params)
    assert result["restored"] and result["mode"] == "PAUSED" and result["service"] == "STOPPED"
    assert result["controller"] != health["controller"] and result["revoked"] == 1
    assert result["counts"] == dry["counts"] and result["counts"]["series_ready"] == 2
    assert not any((case.home / "comparisons").glob("*"))
    with serving(case):
        assert case.call("health")["mode"] == "PAUSED"
        assert case.call(*args) == dict(ok=True, preview=preview)
        assert case.call(*review) == dict(
            ok=True, preview=preview, comparison=comparison, items=rows, next=None
        )
        rebuilt = publish(case, export, evidence, files)
        conflict = rebuilt / "aligned.csv"
        changed = files["aligned.csv"].replace(b"0.25", b"0.24", 1)
        assert changed != conflict.read_bytes()
        conflict.write_bytes(changed)
        case.call(*export, error="REPORT_FILE_CHANGED")
        assert conflict.read_bytes() == changed
        assert (rebuilt / "comparison.json").read_bytes() == files["comparison.json"]
        assert {p.name: p.read_bytes() for p in original.iterdir()} == files


def main():
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true", help="Use this checkout")
    mode.add_argument(
        "--require-wheel", action="store_true", help="Use the current environment's wheel"
    )
    args = parser.parse_args()
    case = None
    try:
        entry = COMMON["app"](args.require_wheel)
        with tempfile.TemporaryDirectory(prefix="lm-alignment-") as temp:
            case = COMMON["Check"](entry, Path(temp).resolve())
            exercise(case)
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"Alignment check failed during {stage}") from None
    print(
        json.dumps(
            dict(
                edition="wheel" if args.require_wheel else "source",
                ready=2,
                total=8,
                matched=3,
                restored=True,
                verified_exports=2,
            )
        )
    )


if __name__ == "__main__":
    main()
