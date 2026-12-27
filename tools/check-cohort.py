"""Run a synthetic local CPU grid and independently reproduce its grouped measurements.

Use python -I -B tools/check-cohort.py --source or --require-wheel. Both modes start
with an empty temporary root and end with an independently restored, paused controller.
No existing study, external dataset, remote host or third-party package is needed.
"""

from __future__ import annotations

import argparse
import json
import runpy
import sys
import time
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any, NamedTuple, Protocol

ALIGNMENT = runpy.run_path(str(Path(__file__).with_name("check-alignment.py")))
COMMON = ALIGNMENT["COMMON"]
canonical, sha = ALIGNMENT["canonical"], COMMON["sha"]
serving, upload = ALIGNMENT["serving"], ALIGNMENT["upload"]
RATES = (80, 180, 25)  # thousandths, baseline first
SEEDS = (41, 11, 23)
EPOCHS = 4
TRIALS = len(RATES) * len(SEEDS)
FORMAT = "local-cohort-1"


Record = dict[str, Any]
Files = dict[str, tuple[bytes, list[Record]]]
Bundle = tuple[Path, Path, Path]


class Case(Protocol):
    folder: Path
    home: Path
    stage: str

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


class Trial(NamedTuple):
    key: str
    points: list[Record]
    checkpoint: str


Runs = dict[tuple[int, int], Trial]


def wait_for(
    case: Case, query: list[str], keys: set[str], pending: set[str], done: str
) -> dict[str, Record]:
    deadline = time.monotonic() + 90
    while True:
        page = case.call(*query)
        items = {item["id"]: item for item in page["items"]}
        assert page["next"] is None and len(page["items"]) == TRIALS
        assert items.keys() == keys
        states = {item["state"] for item in items.values()}
        if states == {done}:
            return items
        assert states <= pending | {done} and time.monotonic() < deadline
        time.sleep(0.2)


def train(case: Case) -> Runs:
    project = case.call("register", "--name", "种子分组核对")["project"]
    plan = case.call(
        "draft",
        "--project",
        project["id"],
        "--rates",
        *RATES,
        "--seeds",
        *SEEDS,
        "--epochs",
        EPOCHS,
    )["plan"]
    body = {k: v for k, v in plan.items() if k not in ("digest", "state", "expires")}
    assert plan["state"] == "DRAFT" and plan["digest"] == sha(canonical(body))
    assert plan["project"] == project["id"] and plan["source"] == project["source"]
    assert plan["rates"] == list(RATES) and plan["seeds"] == list(SEEDS)
    assert plan["target"] == "local-cpu" and plan["epochs"] == EPOCHS
    ref = ["--plan", plan["id"], "--digest", plan["digest"]]
    approved = case.call("approve", *ref)["plan"]
    assert approved["state"] == "APPROVED" and approved["digest"] == plan["digest"]
    queued = case.call("enqueue", *ref)["tasks"]
    ids = {(t["rate"], t["seed"]): t["id"] for t in queued}
    assert len(queued) == len(set(ids.values())) == TRIALS
    assert ids.keys() == {(rate, seed) for rate in RATES for seed in SEEDS}
    assert all(t["state"] == "QUEUED" and t["plan"] == plan["id"] for t in queued)
    assert case.call("resume")["mode"] == "RUNNING"
    query = ["tasks", "--project", project["id"], "--plan", plan["id"]]
    wait_for(case, query, set(ids.values()), {"QUEUED", "RUNNING"}, "SUCCEEDED")
    assert case.call("pause")["mode"] == "PAUSED"
    runs = {}
    for (rate, seed), key in ids.items():
        detail = case.call("task", "--task", key)
        task, points = detail["task"], detail["points"]
        assert task["id"] == key and task["plan"] == plan["id"]
        assert (task["rate"], task["seed"], task["epochs"]) == (rate, seed, EPOCHS)
        assert task["state"] == "SUCCEEDED" and task["metrics"] == points[-1]
        assert detail["next"] is None and detail["checkpoint"]
        assert [p["epoch"] for p in points] == list(range(1, EPOCHS + 1))
        assert all(p["lr"] == rate / 1000 for p in points)
        runs[rate, seed] = Trial(key, points, detail["checkpoint"])
    return runs


def measurements(points: list[Record], fmt: str) -> tuple[bytes, list[Record]]:
    """Preserve every point, with training and validation loss on separate lines."""
    rows = []
    for p in points:
        step = p["epoch"]
        train = {k: p[k] for k in ("epoch", "samples", "lr", "loss")}
        val = {k: p[k] for k in ("epoch", "accuracy", "f1", "uar")}
        rows.append(dict(step=step, split="train", **train))
        rows.append(dict(step=step, split="val", loss=p["val_loss"], **val))
    if fmt == "csv":
        names = ("step", "split", "epoch", "samples", "lr", "loss", "accuracy", "f1", "uar")
        lines = [",".join(names), *(",".join(str(r.get(k, "")) for k in names) for r in rows)]
        raw = ("\r\n".join(lines) + "\r\n").encode("ascii")
    else:
        raw = b"\n".join(map(canonical, rows))
    return raw, rows


def summary(rows: list[Record]) -> Record:
    """Independent receipt input from the measurements before serialization."""
    groups = []
    for split in ("train", "val"):
        subset = [row for row in rows if row["split"] == split]
        metrics = {}
        for key in subset[0].keys() - {"step", "split"}:
            values = [row[key] for row in subset]
            metrics[key] = dict(n=EPOCHS, missing=0, min=min(values), max=max(values))
        groups.append(
            dict(
                segment=0, split=split, rows=EPOCHS, first_step=1, last_step=EPOCHS, metrics=metrics
            )
        )
    return dict(rows=len(rows), groups=groups)


def coordinates(raw: bytes, fmt: str, index: int) -> dict[str, int]:
    line = index + int(fmt == "csv")
    parts = raw.splitlines(keepends=True)
    return dict(line=line, offset=sum(map(len, parts[: line - 1])), length=len(parts[line - 1]))


def check_rows(case: Case, source: Record, raw: bytes, rows: list[Record]) -> None:
    page = case.call("series-data", "--series", source["id"])
    expected = []
    for index, row in enumerate(rows, 1):
        loc = coordinates(raw, source["format"], index)
        start = loc["offset"]
        values = {k: v for k, v in row.items() if k not in ("split", "step")}
        expected.append(
            dict(
                **loc,
                index=index,
                step=row["step"],
                segment=0,
                split=row["split"],
                values=values,
                sha256=sha(raw[start : start + loc["length"]]),
            )
        )
    assert page["next"] is None and canonical(page["items"]) == canonical(expected)


def ingest(case: Case, runs: Runs) -> tuple[list[Record], list[Record], Files]:
    sources: list[Record] = []
    files: Files = {}
    groups: list[Record] = []
    for i, rate in enumerate(RATES):
        members = []
        # Member order deliberately differs by group and from the sorted result units.
        for seed in SEEDS[i:] + SEEDS[:i]:
            fmt = "csv" if len(sources) % 2 == 0 else "jsonl"
            raw, rows = measurements(runs[rate, seed].points, fmt)
            label = f"学习率 {rate / 1000} 种子 {seed}"
            key = upload(case, raw, fmt, label)
            fields = dict(id=key, format=fmt, label=label, sha256=sha(raw))
            meta = dict(fields, size=len(raw))
            receipt = sha(canonical(["local-measurements-1", meta, summary(rows)]))
            sources.append(
                dict(
                    **fields,
                    receipt=receipt,
                    segment=0,
                    rows=EPOCHS,
                    n=EPOCHS,
                    first_step=1,
                    last_step=EPOCHS,
                )
            )
            files[key] = (raw, rows)
            members.append(dict(id=key, segment=0, unit=seed))
        groups.append(dict(label=f"学习率 {rate / 1000}", members=members))
    assert len(files) == TRIALS
    assert case.call("resume")["mode"] == "RUNNING"
    ready = wait_for(case, ["series-list"], set(files), {"QUEUED"}, "READY")
    assert case.call("pause")["mode"] == "PAUSED"
    for source in sources:
        key = source["id"]
        assert ready[key]["receipt"] == source["receipt"]
        check_rows(case, source, *files[key])
    return groups, sources, files


def sample(values: list[Decimal]) -> tuple[float, float]:
    mean = sum(values, Decimal(0)) / len(values)
    variance = sum(((v - mean) ** 2 for v in values), Decimal(0)) / (len(values) - 1)
    return float(mean), float(variance.sqrt())


def reference(
    runs: Runs, groups: list[Record], sources: list[Record], files: Files, metric: str, step: int
) -> Record:
    """Derive all expected values from task records, never the controller's result."""
    units = sorted(SEEDS)
    design = dict(axis="seed", split="val", metric=metric, step=step, groups=groups)
    preview: Record = dict(format=FORMAT, design=design, units=units, sources=sources)
    preview["digest"] = sha(canonical(preview))
    minimize = metric == "loss"
    field = "val_loss" if minimize else metric
    cells: list[Record] = []
    samples: list[list[Decimal]] = []
    formats = {source["id"]: source["format"] for source in sources}
    for i, rate in enumerate(RATES):
        by_seed = {m["unit"]: m["id"] for m in groups[i]["members"]}
        sample_values = []
        for seed in units:
            key = by_seed[seed]
            raw, rows = files[key]
            row = rows[2 * step - 1]
            value = runs[rate, seed].points[step - 1][field]
            assert row["split"] == "val" and row["step"] == step and row[metric] == value
            loc = coordinates(raw, formats[key], 2 * step)
            cells.append(dict(group=i, unit=seed, id=key, status="OK", value=value, **loc))
            sample_values.append(Decimal.from_float(value))
        samples.append(sample_values)
    # Independent high-precision arithmetic over the original binary64 observations.
    summaries = []
    with localcontext() as ctx:
        ctx.prec = 120
        totals = [sum(group) * (-1 if minimize else 1) for group in samples]
        for i, values in enumerate(samples):
            mean, spread = sample(values)
            rank = 1 + sum(total > totals[i] for total in totals)
            change = deviation = None
            wins = ties = losses = 0
            if i:
                diffs = [x - y for x, y in zip(values, samples[0], strict=True)]
                change, deviation = sample(diffs)
                wins = sum(x < 0 if minimize else x > 0 for x in diffs)
                ties = diffs.count(Decimal(0))
                losses = len(values) - wins - ties
            summaries.append(
                dict(
                    group=i,
                    available=len(units),
                    n=len(units),
                    rank=rank,
                    mean=mean,
                    stdev=spread,
                    delta_mean=change,
                    delta_stdev=deviation,
                    wins=wins,
                    ties=ties,
                    losses=losses,
                )
            )
    result: Record = dict(
        direction="minimize" if minimize else "maximize",
        verdict="RANKED",
        common=units,
        excluded=[],
        groups=summaries,
        cells=cells,
    )
    packet = dict(preview=preview, result=result)
    result["evidence"] = sha(canonical(packet))
    return packet


def compare(case: Case, design: Path, packet: Record) -> Record:
    args = ("series-cohort", "--design", design)
    preview = packet["preview"]
    assert canonical(case.call(*args)) == canonical(dict(ok=True, preview=preview))
    actual = case.call(*args, "--reviewed", preview["digest"])
    assert canonical(actual) == canonical(dict(ok=True, **packet))
    return actual


def save(case: Case, packet: Record) -> Bundle:
    metric = packet["preview"]["design"]["metric"]
    folder = case.folder / ("private-copy 分组 & " + metric)
    folder.mkdir(mode=0o700)
    design = folder / "cohort-design.json"
    design.write_bytes(
        (json.dumps(packet["preview"]["design"], ensure_ascii=False, indent=2) + "\n").encode()
    )
    reply = compare(case, design, packet)
    cli, gui = folder / "cli.json", folder / "cohort-evidence.json"
    cli.write_bytes(canonical(reply) + b"\n")
    gui.write_bytes(canonical(dict(preview=reply["preview"], result=reply["result"])))
    return design, cli, gui


def verify(case: Case, paths: Bundle, packet: Record) -> None:
    design, cli, gui = paths
    preview, result = packet["preview"], packet["result"]
    assert json.loads(design.read_bytes()) == preview["design"]
    expected = dict(
        ok=True,
        verified=True,
        digest=preview["digest"],
        evidence=result["evidence"],
        sources=TRIALS,
        common=len(SEEDS),
    )
    for path, original in [
        (gui, canonical(packet)),
        (cli, canonical(dict(ok=True, **packet)) + b"\n"),
    ]:
        assert path.read_bytes() == original
        assert canonical(case.call("series-cohort", "--verify", path)) == canonical(expected)
        assert path.read_bytes() == original


def refuse_changes(case: Case, paths: Bundle) -> int:
    design, _, gui = paths
    altered = design.parent / "private-copy 变造.json"
    faults = ("digest", "position", "value", "rank", "receipt")
    for fault in faults:
        packet = json.loads(gui.read_bytes())
        preview, result = packet["preview"], packet["result"]
        del result["evidence"]
        error = "COHORT_CHANGED"
        if fault == "digest":
            result["evidence"] = "0" * 64
        else:
            if fault == "position":
                result["cells"][0]["offset"] += 1
            elif fault == "value":
                result["cells"][0]["value"] += 0.125
            elif fault == "rank":
                result["groups"][0]["rank"] = 1 + result["groups"][0]["rank"] % len(RATES)
            else:
                preview["sources"][0]["receipt"] = "0" * 64
                del preview["digest"]
                preview["digest"] = sha(canonical(preview))
                error = "COHORT_REVIEW_REQUIRED"
            # A self-consistent download must still agree with a fresh controller replay.
            result["evidence"] = sha(canonical(packet))
        content = canonical(packet)
        altered.write_bytes(content)
        denied = case.call("series-cohort", "--verify", altered, error=error)
        assert denied == dict(ok=False, error=dict(code=error))
        assert altered.read_bytes() == content
    return len(faults)


def restore(case: Case, original: Record, size: int, packets: list[Record]) -> str:
    archive = case.folder / "private-copy 备份 & 合成.lmb"
    saved = case.call("backup", "--output", archive)
    raw = archive.read_bytes()
    assert saved["sha256"] == sha(raw)
    counts = saved["counts"]
    assert counts["projects"] == counts["plans"] == counts["consumed"] == 1
    assert counts["tasks"] == counts["series"] == counts["series_ready"] == TRIALS
    assert counts["points"] == TRIALS * EPOCHS and counts["series_bytes"] == size
    assert not any(
        counts[k] for k in ("approved", "queued", "grants", "series_reserved", "series_queued")
    )
    assert all(p["result"]["evidence"].encode() not in raw for p in packets)
    params = ["--file", archive, "--sha256", sha(raw)]
    assert case.call("verify-backup", *params) == saved
    case.home = case.folder / "恢复 & 分组"
    dry = case.call("restore", *params, "--dry-run")
    assert dry["dry_run"] and not dry["restored"] and not case.home.exists()
    result = case.call("restore", *params)
    assert result["restored"] and result["mode"] == "PAUSED" and result["service"] == "STOPPED"
    assert result["controller"] != original["controller"] and result["counts"] == dry["counts"]
    assert result["counts"]["series_ready"] == TRIALS and archive.read_bytes() == raw
    assert isinstance(result["controller"], str)
    return result["controller"]


def exercise(case: Case) -> Record:
    import labmoor
    from labmoor.controller import identity

    case.call("init", "--capacity", 2)
    with serving(case):
        health = case.call("health")
        assert health["build"] == identity.build() and health["version"] == labmoor.__version__
        assert health["target"] == "local-cpu" and FORMAT in health["features"]
        assert case.call("pause")["mode"] == "PAUSED"
        runs = train(case)
        groups, sources, files = ingest(case, runs)
        case.stage = "independent comparison"
        packets = [
            reference(runs, groups, sources, files, metric, step)
            for metric, step in (("loss", EPOCHS - 1), ("f1", EPOCHS))
        ]
        paths = [save(case, packet) for packet in packets]
        case.call(
            "series-cohort",
            "--design",
            paths[1][0],
            "--reviewed",
            packets[0]["preview"]["digest"],
            error="COHORT_REVIEW_REQUIRED",
        )
        for bundle, packet in zip(paths, packets, strict=True):
            verify(case, bundle, packet)
        rejected = refuse_changes(case, paths[0])
        case.call("restart")
        restarted = case.call("health")
        assert restarted["controller"] == health["controller"]
        assert restarted["instance"] != health["instance"] and restarted["mode"] == "PAUSED"
        for bundle, packet in zip(paths, packets, strict=True):
            compare(case, bundle[0], packet)
            verify(case, bundle, packet)
    size = sum(len(raw) for raw, _ in files.values())
    restored = restore(case, health, size, packets)
    with serving(case):
        current = case.call("health")
        assert current["controller"] == restored and current["mode"] == "PAUSED"
        assert current["counts"]["SUCCEEDED"] == TRIALS
        for trial in runs.values():
            history = case.call("task", "--task", trial.key)
            assert history["next"] is None and history["checkpoint"] == trial.checkpoint
            assert canonical(history["points"]) == canonical(trial.points)
        for bundle, packet in zip(paths, packets, strict=True):
            compare(case, bundle[0], packet)
            verify(case, bundle, packet)
    return dict(
        version=labmoor.__version__,
        trials=TRIALS,
        points=EPOCHS * TRIALS,
        rows=2 * EPOCHS * TRIALS,
        sources=len(files),
        common=len(SEEDS),
        comparisons=len(packets),
        verified_files=2 * len(packets),
        tampering_rejected=rejected,
        restarted=True,
        restored=True,
    )


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true", help="Use this checkout")
    mode.add_argument("--require-wheel", action="store_true", help="Use the installed wheel")
    args = parser.parse_args()
    case = None
    try:
        entry = COMMON["app"](args.require_wheel)
        with COMMON["disposable"]("lm-cohort-") as folder:
            case = COMMON["Check"](entry, folder)
            outcome = exercise(case)
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"Cohort check failed during {stage}") from None
    print(json.dumps(dict(edition="wheel" if args.require_wheel else "source", **outcome)))


if __name__ == "__main__":
    main()
