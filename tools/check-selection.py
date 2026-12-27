"""Verify validation-only checkpoint selection on a tiny synthetic CPU study.

Run python -I -B tools/check-selection.py --source (or --require-wheel). This is
a software check on synthetic data only. It cannot establish a blinded evaluation.
Only the standard library trains the classifiers. A fresh private controller receives
numeric logs through the same CLI an operator uses. No installed root is selected.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import sys
import time
import traceback
from copy import deepcopy
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any, NamedTuple, Protocol

HELPERS = runpy.run_path(str(Path(__file__).with_name("check-alignment.py")))
COMMON = HELPERS["COMMON"]
FORMAT = "local-selection-1"
# Freeze both analysis rules and the checkpoint budget before fitting any model.
RATES = (1 / 64, 1 / 8)
SEEDS = (41, 11, 67, 23)
STEPS = (0, 1, 2, 4, 8)
LOGGED = (0, 1, 2, 3, 4, 8, 12)  # The full log includes two unrequested checkpoints.
RULES = (("loss", "accuracy"), ("accuracy", "loss"))
Record = dict[str, Any]
Point = tuple[float, float, int]
Weights = tuple[float, float, float]
Trial = tuple[float, int]
Choices = dict[Trial, dict[str, tuple[int, int]]]


class Case(Protocol):
    folder: Path
    home: Path
    stage: str

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(value: object) -> str:
    return sha(canonical(value))


def data() -> tuple[list[Point], list[Point], list[Point]]:
    """Split 512 distinct locations once, independent of model, rate and shuffle seed."""
    points = []
    for i in sorted(range(512), key=lambda i: digest(["partition", i])):
        x, y = ((i % 32) * 2 - 31) / 32, ((i // 32) * 2 - 15) / 16
        flip = digest(["noise", i])[0] in "01"
        label = int((x + y / 2 + x * y / 4 >= 0) != flip)
        points.append((x, y, label))
    assert len({(x, y) for x, y, _ in points}) == len(points)
    return points[:256], points[256:384], points[384:]


def checkpoints(train: list[Point], rate: float, seed: int) -> dict[int, Weights]:
    """SGD on half squared error, class 1 at or above the fixed threshold 0.5."""
    a, b, bias = 0.0, 0.0, 0.5
    states = {0: (a, b, bias)}
    for step in range(1, LOGGED[-1] + 1):
        # Each seed pairs the two rates on exactly the same presentation order.
        order = sorted(range(len(train)), key=lambda i: digest([seed, step, i]))
        for i in order:
            x, y, label = train[i]
            update = rate * (label - (a * x + b * y + bias))
            a, b, bias = a + update * x, b + update * y, bias + update
        if step in LOGGED:
            states[step] = (a, b, bias)
    return states


def score(states: dict[int, Weights], split: str, points: list[Point]) -> list[Record]:
    rows = []
    for step, (a, b, bias) in states.items():
        total = 0.0
        hits = 0
        for x, y, label in points:
            prediction = a * x + b * y + bias
            error = prediction - label
            total += error * error
            hits += (prediction >= 0.5) == label
        rows.append(
            dict(step=step, split=split, loss=total / len(points), accuracy=hits / len(points))
        )
    return rows


def study() -> tuple[dict[Trial, list[Record]], Choices]:
    train, val, test = data()
    states, logs = {}, {}
    choices: Choices = {}
    for rate in RATES:
        for seed in SEEDS:
            run = rate, seed
            states[run] = checkpoints(train, rate, seed)
            validation = score(states[run], "val", val)
            logs[run] = score(states[run], "train", train) + validation
            choices[run] = {}
            for select, _ in RULES:
                values = [row[select] for row in validation if row["step"] in STEPS]
                best = min(values) if select == "loss" else max(values)
                choices[run][select] = STEPS[values.index(best)], values.count(best)
    # The disjoint test split is scored only after *all* validation choices are fixed.
    # Also log the unchosen steps to catch any test-driven fallback or disclosure.
    for run, weights in states.items():
        logs[run].extend(score(weights, "test", test))
    return logs, choices


class Log(NamedTuple):
    key: str
    label: str
    raw: bytes

    def source(self, select: str) -> Record:
        """Rebuild the complete receipt and the val projection from the JSONL bytes."""
        rows = [json.loads(line) for line in self.raw.splitlines()]
        groups, val = [], []
        for split in ("test", "train", "val"):
            part = [row for row in rows if row["split"] == split]
            if split == "val":
                val = part
            metrics = {}
            for name in ("loss", "accuracy"):
                values = [r[name] for r in part if name in r]
                metrics[name] = dict(
                    n=len(values), missing=len(part) - len(values), min=min(values), max=max(values)
                )
            groups.append(
                dict(
                    segment=0,
                    split=split,
                    rows=len(part),
                    metrics=metrics,
                    first_step=part[0]["step"],
                    last_step=part[-1]["step"],
                )
            )
        fields = dict(id=self.key, label=self.label, format="jsonl", sha256=sha(self.raw))
        meta = dict(fields, size=len(self.raw))
        receipt = digest(["local-measurements-1", meta, dict(rows=len(rows), groups=groups)])
        return dict(
            fields,
            receipt=receipt,
            segment=0,
            rows=len(val),
            n=sum(select in row for row in val),
            first_step=val[0]["step"],
            last_step=val[-1]["step"],
        )

    def reading(self, split: str, step: int, metric: str) -> Record:
        offset = 0
        for line, raw in enumerate(self.raw.splitlines(keepends=True), 1):
            row = json.loads(raw)
            if row["split"] == split and row["step"] == step:
                return dict(
                    step=step,
                    status="OK" if metric in row else "NO_VALUE",
                    value=row.get(metric),
                    line=line,
                    offset=offset,
                    length=len(raw),
                    sha256=sha(raw),
                )
            offset += len(raw)
        return dict(
            step=step,
            status="NO_STEP",
            value=None,
            line=None,
            offset=None,
            length=None,
            sha256=None,
        )


Files = dict[Trial, Log]


def ingest(
    case: Case, logs: dict[Trial, list[Record]], choices: Choices
) -> tuple[Files, Files, Files]:
    """Upload the eight actual runs and four synthetic perturbations as separate records."""
    receipts = {}

    def put(run: Trial, rows: list[Record], kind: str) -> Log:
        raw = b"\r\n".join(map(canonical, rows))  # no trailing newline
        label = f"{kind} 步长 {run[0]} 种子 {run[1]}"
        key = HELPERS["upload"](case, raw, "jsonl", label)
        item = Log(key, label, raw)
        receipts[key] = item.source("loss")["receipt"]
        return item

    clean = {run: put(run, rows, "训练") for run, rows in logs.items()}

    # Change only the held-out accuracy at a declared but unselected step.
    altered = clean.copy()
    target = (RATES[1], 41)
    rows = deepcopy(logs[target])
    assert choices[target]["loss"][0] != 8 and 8 in STEPS
    row = next(r for r in rows if r["split"] == "test" and r["step"] == 8)
    assert row["accuracy"] < 1
    row["accuracy"] = 1.0
    altered[target] = put(target, rows, "测试扰动")

    # Leave one fully paired seed. The real trials themselves are never edited.
    sparse = clean.copy()
    del sparse[RATES[1], 11]
    run = (RATES[0], 67)
    rows = [r.copy() for r in logs[run] if (r["split"], r["step"]) != ("val", 1)]
    row = next(r for r in rows if r["split"] == "val" and r["step"] == 2)
    del row["loss"]
    sparse[run] = put(run, rows, "验证缺测")
    for seed in (67, 23):
        run = (RATES[1], seed)
        step = choices[run]["loss"][0]
        rows = deepcopy(logs[run])
        row = next(r for r in rows if r["split"] == "test" and r["step"] == step)
        if seed == 67:
            rows.remove(row)
        else:
            del row["accuracy"]
        sparse[run] = put(run, rows, "测试缺测")

    assert len(receipts) == len(logs) + 4
    assert case.call("resume")["mode"] == "RUNNING"
    deadline = time.monotonic() + 45
    while True:
        page = case.call("series-list")
        items = {v["id"]: v for v in page["items"]}
        assert page["next"] is None and items.keys() == receipts.keys()
        states = {v["state"] for v in items.values()}
        if states == {"READY"}:
            break
        assert states <= {"QUEUED", "READY"} and time.monotonic() < deadline
        time.sleep(0.15)
    assert case.call("pause")["mode"] == "PAUSED"
    assert {k: v["receipt"] for k, v in items.items()} == receipts
    return clean, altered, sparse


def cell(
    log: Log | None, group: int, seed: int, choices: Choices, select: str, measure: str
) -> Record:
    entry: Record = dict(
        group=group,
        unit=seed,
        id=None,
        status="NO_MEMBER",
        checks=[],
        chosen=None,
        tied=0,
        test=None,
    )
    if log is None:
        return entry
    checks = [log.reading("val", step, select) for step in STEPS]
    entry.update(id=log.key, checks=checks, status="INCOMPLETE_VAL")
    if any(v["status"] != "OK" for v in checks):
        return entry
    # Expected choice was frozen from the fitted validation scores before scoring test.
    step, ties = choices[RATES[group], seed][select]
    test = log.reading("test", step, measure)
    status = {"OK": "OK", "NO_STEP": "NO_TEST_STEP", "NO_VALUE": "NO_TEST_VALUE"}
    return dict(entry, chosen=step, tied=ties, test=test, status=status[test["status"]])


def moments(values: list[Decimal]) -> tuple[float, float]:
    mean = sum(values, Decimal(0)) / len(values)
    variance = sum(((x - mean) ** 2 for x in values), Decimal(0)) / (len(values) - 1)
    return float(mean), float(variance.sqrt())


def paired(cells: list[Record], common: list[int], measure: str) -> list[Record]:
    """Descriptive statistics over matched test observations, never a ranking."""
    groups = []
    baseline: list[Decimal] = []
    with localcontext() as ctx:
        ctx.prec = 150
        for index in range(len(RATES)):
            available = {
                c["unit"]: Decimal.from_float(c["test"]["value"])
                for c in cells
                if c["group"] == index and c["status"] == "OK"
            }
            row: Record = dict(
                group=index,
                available=len(available),
                n=len(common),
                mean=None,
                stdev=None,
                delta_mean=None,
                delta_stdev=None,
                wins=0,
                ties=0,
                losses=0,
                rank=None,
            )
            groups.append(row)
            if len(common) < 2:
                continue
            values = [available[seed] for seed in common]
            row["mean"], row["stdev"] = moments(values)
            if index == 0:
                baseline = values
                continue
            changes = [x - y for x, y in zip(values, baseline, strict=True)]
            row["delta_mean"], row["delta_stdev"] = moments(changes)
            row["wins"] = sum(d < 0 if measure == "loss" else d > 0 for d in changes)
            row["ties"] = changes.count(Decimal(0))
            row["losses"] = len(values) - row["wins"] - row["ties"]
    return groups


def expected(files: Files, choices: Choices, select: str, measure: str) -> Record:
    units = sorted(SEEDS)
    groups, sources = [], []
    cells: list[Record] = []
    for i, rate in enumerate(RATES):
        members = []
        # Neither submitted order is sorted. Receipts follow input, cells follow seed.
        for seed in SEEDS[i:] + SEEDS[:i]:
            log = files.get((rate, seed))
            if log is not None:
                members.append(dict(id=log.key, segment=0, unit=seed))
                sources.append(log.source(select))
        groups.append(dict(label=f"步长 {rate}", members=members))
        cells.extend(cell(files.get((rate, s)), i, s, choices, select, measure) for s in units)
    assert len({s["sha256"] for s in sources}) == len(files)
    design = dict(axis="seed", select=select, measure=measure, steps=list(STEPS), groups=groups)
    preview: Record = dict(format=FORMAT, design=design, units=units, sources=sources)
    preview["digest"] = digest(preview)
    excluded = sorted({c["unit"] for c in cells if c["status"] != "OK"})
    common = [s for s in units if s not in excluded]
    result: Record = dict(
        selection_direction="minimize" if select == "loss" else "maximize",
        direction="minimize" if measure == "loss" else "maximize",
        verdict="DESCRIPTIVE" if len(common) >= 2 else "INSUFFICIENT",
        common=common,
        excluded=excluded,
        cells=cells,
        groups=paired(cells, common, measure),
    )
    packet = dict(preview=preview, result=result)
    result["evidence"] = digest(packet)
    return packet


def verify(case: Case, path: Path, packet: Record) -> None:
    preview = packet["preview"]
    result = packet["result"]
    summary = dict(
        ok=True,
        verified=True,
        digest=preview["digest"],
        evidence=result["evidence"],
        sources=len(preview["sources"]),
        common=len(result["common"]),
    )
    for contents in (canonical(packet), canonical(dict(ok=True, **packet)) + b"\n"):
        path.write_bytes(contents)
        assert canonical(case.call("series-select", "--verify", path)) == canonical(summary)
        assert path.read_bytes() == contents


def refuse_edits(case: Case, path: Path, packet: Record) -> None:
    for fault in ("evidence", "chosen", "test", "origin"):
        edited = deepcopy(packet)
        result = edited["result"]
        if fault == "evidence":
            result["evidence"] = "0" * 64
        else:
            # A matching checksum on edited content must not replace an independent replay.
            del result["evidence"]
            first = result["cells"][0]
            if fault == "chosen":
                first["chosen"] = 0
            elif fault == "test":
                first["test"]["value"] = 1.0
                result["groups"] = paired(result["cells"], result["common"], "accuracy")
            else:
                first["checks"][0]["offset"] += 1
            result["evidence"] = digest(edited)
        contents = canonical(edited)
        path.write_bytes(contents)
        assert case.call("series-select", "--verify", path, error="SELECTION_CHANGED") == dict(
            ok=False, error=dict(code="SELECTION_CHANGED")
        )
        assert path.read_bytes() == contents


def review(case: Case, packet: Record, stale: str | None = None) -> Record:
    path = case.folder / "private-input 选步 & 方案.json"
    preview = packet["preview"]
    design = (json.dumps(preview["design"], ensure_ascii=False, indent=2) + "\n").encode()
    path.write_bytes(design)
    args = ("series-select", "--design", path)
    assert canonical(case.call(*args)) == canonical(dict(ok=True, preview=preview))
    if stale is not None:
        assert stale != preview["digest"]
        case.call(*args, "--reviewed", stale, error="SELECTION_REVIEW_REQUIRED")
    actual = case.call(*args, "--reviewed", preview["digest"])
    assert actual.pop("ok") is True
    assert canonical(actual) == canonical(packet) and len(canonical(actual)) <= 120 * 1024
    assert path.read_bytes() == design
    return actual


def exercise(case: Case) -> Record:
    import labmoor
    from labmoor.controller import identity

    case.stage = "synthetic CPU fit"
    logs, choices = study()
    assert len(logs) == 8 and all(len(rows) == 3 * len(LOGGED) for rows in logs.values())
    # Hash the JSON array of raw run records in RATES, then SEEDS order, before import.
    fingerprint = digest(list(logs.values()))
    assert fingerprint == "dcafc0b94df11f7a3be0520866ccb02dbcb999ce74b160dae43022500ee4e67a"
    assert FORMAT in case.call("capabilities")["capabilities"]["operator_features"]
    case.call("init", "--capacity", 1)
    with HELPERS["serving"](case):
        health = case.call("health")
        assert health["build"] == identity.build() and health["version"] == labmoor.__version__
        assert health["target"] == "local-cpu" and FORMAT in health["features"]
        assert case.call("pause")["mode"] == "PAUSED"
        clean, altered, sparse = ingest(case, logs, choices)
        before = case.call("series-list")

        initial = review(case, expected(clean, choices, *RULES[0]))
        result = initial["result"]
        assert result["common"] == sorted(SEEDS)
        assert {c["chosen"] for c in result["cells"]} == {1, 2, 4, 8}
        assert [g["mean"] for g in result["groups"]] == [0.830078125, 0.8125]
        evidence = case.folder / "private-copy 选步 & 证据.json"
        verify(case, evidence, initial)
        refuse_edits(case, case.folder / "private-copy 变造.json", initial)

        stale = initial["preview"]["digest"]
        secondary = review(case, expected(clean, choices, *RULES[1]), stale)
        assert sum(c["tied"] > 1 for c in secondary["result"]["cells"]) == 2
        changed = review(case, expected(altered, choices, *RULES[0]), stale)
        assert changed["result"]["evidence"] != result["evidence"]
        # One source changes. Even a perfect unselected test score
        # cannot alter the chosen steps, selected test readings, or paired estimates.
        assert changed["result"]["groups"] == result["groups"]
        for a, b in zip(result["cells"], changed["result"]["cells"], strict=True):
            assert dict(a, id=b["id"]) == b

        # Omit one selected test value. The complete group must also exclude
        # this seed from its estimates, while still reporting it as available.
        partial = clean.copy()
        partial[RATES[1], 23] = sparse[RATES[1], 23]
        paired_only = review(case, expected(partial, choices, *RULES[0]))["result"]
        assert paired_only["common"] == [11, 41, 67] and paired_only["excluded"] == [23]
        assert [g["available"] for g in paired_only["groups"]] == [4, 3]
        assert paired_only["groups"][0]["mean"] == 0.828125

        missing = review(case, expected(sparse, choices, *RULES[0]))
        short = missing["result"]
        assert short["verdict"] == "INSUFFICIENT" and short["common"] == [41]
        assert {c["status"] for c in short["cells"]} == {
            "NO_MEMBER",
            "NO_TEST_STEP",
            "NO_TEST_VALUE",
            "INCOMPLETE_VAL",
            "OK",
        }
        assert {v["status"] for c in short["cells"] for v in c["checks"]} == {
            "OK",
            "NO_STEP",
            "NO_VALUE",
        }
        verify(case, case.folder / "private-copy 缺测.json", missing)
        assert case.call("series-list") == before
        assert not case.call("tasks", "--limit", 1)["items"]
        assert not case.call("plans", "--limit", 1)["items"]

    return dict(
        version=labmoor.__version__,
        synthetic=True,
        algorithm="least-squares SGD",
        train=256,
        val=128,
        test=128,
        rates=list(RATES),
        seeds=sorted(SEEDS),
        runs=len(logs),
        logs_sha256=fingerprint,
        steps=list(STEPS),
        select="val.loss",
        measure="test.accuracy",
        chosen=[
            [c["chosen"] for c in result["cells"] if c["group"] == i] for i in range(len(RATES))
        ],
        means=[g["mean"] for g in result["groups"]],
        paired_delta=result["groups"][1]["delta_mean"],
        verdict=result["verdict"],
        accuracy_ties=2,
        partial_common=paired_only["common"],
        missing_common=short["common"],
        unselected_test_invariant=True,
        altered_evidence_rejected=4,
    )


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
        with COMMON["disposable"]("lm-selection-") as folder:
            case = COMMON["Check"](entry, folder)
            report = exercise(case)
    except Exception as exc:
        stage = case.stage if case else "installation"
        frames = traceback.extract_tb(exc.__traceback__)
        line = next((t.lineno for t in reversed(frames) if t.filename == __file__), None)
        raise SystemExit(f"Selection check failed during {stage} (line {line})") from None
    print(json.dumps(dict(edition="source" if args.source else "wheel", **report)))


if __name__ == "__main__":
    main()
