"""Verify an offline report-to-series transfer with two independent disposable roots.

Run python -I -B tools/check-report-series.py --source or --require-wheel.
The standard library fits eight tiny synthetic classifiers. An in-memory peer
supplies their metrics and synthetic terminal receipts, without SSH or remote
execution. Fresh operator CLI processes drive the report, conversion and local
CPU service. The test compares measurements, provenance and paired estimates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import secrets
import sys
import time
import traceback
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import patch

LIBRARY = runpy.run_path(str(Path(__file__).with_name("check-report-library.py")))
STUDY = runpy.run_path(str(Path(__file__).with_name("check-selection.py")))
OFFLINE, COMMON = LIBRARY["OFFLINE"], STUDY["COMMON"]
FORMAT = "research-report-series-1"
OUTPUT, INDEX = "measurements.jsonl", "provenance.json"
SPLITS = ("train", "val", "test")
LONG = ("loss=recorded", "accuracy=recorded")
WIDE = tuple(f"{s}_{m}={s}" for s in SPLITS for m in ("loss", "accuracy"))
Record = dict[str, Any]
Trial = tuple[float, int]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class Export(NamedTuple):
    folder: Path
    preview: Record
    data: bytes
    points: list[Record]


def source(trial: Trial, scores: list[Record], wide: bool, *, pad: bool = False) -> Any:
    """Record explicit splits in long form or three sets of columns on one source line."""
    from labmoor.research import protocol

    rate, seed = trial
    # The first row has no requested metric. The summary repeats the last test step.
    history: list[Record] = [dict(step=0, seed=seed, perplexity=9173.125)]
    if wide:
        lookup = {(row["split"], row["step"]): row for row in scores}
        for step in STUDY["LOGGED"]:
            row: Record = dict(step=step)
            for split in SPLITS:
                for metric in ("loss", "accuracy"):
                    row[f"{split}_{metric}"] = lookup[split, step][metric]
            history.append(row)
    else:
        for score in scores:
            row = score.copy()
            if row["split"] == "val":
                row.pop("split")
                row["part"] = "valid"
            history.append(row)
    summary = dict(scores[-1], task="classification", samples=128, seed=seed, lr=rate)
    raw = canonical(dict(summary, history=history, metadata="private-marker"))
    assert len(raw) < protocol.CHUNK
    if pad:
        raw = raw[:-1].ljust(protocol.CHUNK + 16, b" ") + b"}"
    return LIBRARY["Input"](raw, history, summary, False)


def command(
    saved: Any, experiment: int, columns: tuple[str, ...] = (), axis: str = "step"
) -> list[str]:
    args = ["--report", saved.key, "--experiment", str(experiment)]
    if columns:
        args.extend(["--axis", axis])
        for field in columns:
            args.extend(["--column", field])
    return args


def series(case: Any, args: list[str], *extra: object, error: str = "", status: int = 3) -> Record:
    reply: Record = case.call(
        "report-series", *args, *extra, error=error or None, status=status if error else 0
    )
    assert b"private-copy" not in canonical(reply) and b"9173.125" not in canonical(reply)
    if error:
        assert reply.keys().isdisjoint({"series", "written", "verified"})
        return {}
    flags: Record = {}
    if "--output" in extra:
        flags = {"written": True}
    elif "--check" in extra:
        flags = {"verified": True}
    info: Record = reply["series"]
    assert reply == dict(ok=True, schema_version=1, series=info, **flags)
    assert info["format"] == FORMAT
    return info


def origin(saved: Any, position: int) -> Record:
    doc = saved.document
    item = doc["experiments"][position - 1]
    runner = doc if doc["schema"] == LIBRARY["V1"] else item
    metric = item["metrics"]
    assert metric["sha256"] == sha(saved.inputs[position - 1].raw)
    return dict(
        schema=doc["schema"],
        run=item["run"],
        attempt=item["attempt"],
        snapshot=item["snapshot"],
        environment_sha256=item["environment_sha256"],
        runner_version=runner["runner_version"],
        runner_sha256=runner["runner_sha256"],
        csv_sha256=sha(saved.table),
        metrics_sha256=metric["sha256"],
        file_index=metric["file_index"],
    )


def locate(saved: Any, position: int) -> dict[int, Record]:
    """Count CRLF bytes in the original, including other experiments and summaries."""
    history = saved.inputs[position - 1].history
    result: dict[int, Record] = {}
    offset = 0
    for line, raw in enumerate(saved.table.splitlines(keepends=True), 1):
        assert raw.endswith(b"\r\n")
        cells = raw[:-2].decode("ascii").split(",")
        if line == 1:
            fields = cells[3:]
        elif cells[:2] == [str(position), "history"]:
            row = len(result) + 1
            assert cells[2] == str(row)
            assert cells[3:] == [str(history[row - 1].get(k, "")) for k in fields]
            result[row] = dict(
                history_row=row, csv_line=line, offset=offset, length=len(raw), csv_sha256=sha(raw)
            )
        offset += len(raw)
    assert len(history) == len(result) and offset == len(saved.table)
    return result


def rows(saved: Any, position: int, columns: tuple[str, ...]) -> list[tuple[int, Record]]:
    result = []
    for n, item in enumerate(saved.inputs[position - 1].history, 1):
        if columns == WIDE:
            if "train_loss" not in item:
                continue
            for split in SPLITS:
                values = {k: item[f"{split}_{k}"] for k in ("loss", "accuracy")}
                result.append((n, dict(step=item["step"], split=split, **values)))
        elif "loss" in item:
            row = dict(step=item["step"], split="val", loss=item["loss"])
            if columns == LONG:
                row.update(split=item.get("split", "val"), accuracy=item["accuracy"])
            result.append((n, row))
    return result


def summary(points: list[Record]) -> Record:
    groups = []
    for split in sorted({p["split"] for p in points}):
        part = [p for p in points if p["split"] == split]
        metrics = {}
        for name in part[0]["values"]:
            values = [p["values"][name] for p in part]
            metrics[name] = dict(n=len(values), missing=0, min=min(values), max=max(values))
        groups.append(
            dict(
                segment=0,
                split=split,
                rows=len(part),
                first_step=part[0]["step"],
                last_step=part[-1]["step"],
                metrics=metrics,
            )
        )
    return dict(rows=len(points), groups=groups)


def warnings(sample: Any) -> list[str]:
    return ["MATRIX_SIZE_MISMATCH"] if sample.limited else []


def descriptor(name: str, data: bytes) -> Record:
    return dict(file=name, bytes=len(data), sha256=sha(data))


def check_files(
    saved: Any, position: int, columns: tuple[str, ...], folder: Path, preview: Record
) -> Export:
    """Independently reconstruct both sides of every provenance link and the whole index."""
    assert {p.name for p in folder.iterdir()} == {OUTPUT, INDEX}
    data = (folder / OUTPUT).read_bytes()
    index = (folder / INDEX).read_bytes()
    expected = rows(saved, position, columns)
    csv = locate(saved, position)
    lines = []
    points = []
    offset = 0
    for i, ((n, value), raw) in enumerate(
        zip(expected, data.splitlines(keepends=True), strict=True), 1
    ):
        actual = json.loads(raw)
        assert canonical(actual.pop("segment", 0)) == b"0" and canonical(actual) == canonical(value)
        lines.append(dict(line=i, sha256=sha(raw), **csv[n]))
        points.append(
            dict(
                index=i,
                line=i,
                offset=offset,
                length=len(raw),
                sha256=sha(raw),
                segment=0,
                step=value["step"],
                split=value["split"],
                values={k: v for k, v in value.items() if k not in ("step", "split")},
            )
        )
        offset += len(raw)
    mapping = []
    for arg in columns:
        field, split = arg.split("=")
        mapping.append(dict(field=field, split=split, metric=field.split("_")[-1]))
    count = len(csv)
    used = len({n for n, _ in expected})
    info: Record = dict(
        format=FORMAT,
        report=saved.key,
        experiment=position,
        axis="step",
        columns=mapping,
        limited=saved.inputs[position - 1].limited,
        warnings=warnings(saved.inputs[position - 1]),
        source_rows=count,
        used_rows=used,
        skipped_rows=count - used,
        summary=summary(points),
        output=descriptor(OUTPUT, data),
    )
    assert index == canonical(dict(info, source=origin(saved, position), lines=lines))
    info["index"] = descriptor(INDEX, index)
    info["digest"] = sha(canonical(info))
    assert canonical(info) == canonical(preview)
    return Export(folder, preview, data, points)


def export(case: Any, saved: Any, position: int, columns: tuple[str, ...], name: str) -> Export:
    folder = case.home.parent / ("private-copy 数值 & " + name)
    material = saved.inputs[position - 1]
    catalog = series(case, command(saved, position))
    assert catalog["experiment"] == position and catalog["report"] == saved.key
    assert catalog["rows"] == len(material.history) and "step" in catalog["axes"]
    assert catalog["limited"] is material.limited and catalog["warnings"] == warnings(material)
    fields = {entry["field"]: entry for entry in catalog["fields"]}
    for arg in columns:
        field, split = arg.split("=")
        assert split in fields[field]["splits"]
        assert fields[field]["metric"] == field.split("_")[-1]
        assert fields[field]["n"] == sum(field in row for row in material.history)
    args = command(saved, position, columns)
    if material.limited:
        series(case, args, error="REPORT_SERIES_LIMITED")
        args.append("--allow-limited")
    preview = series(case, args)
    assert (
        not folder.exists()
        and sha(canonical({k: v for k, v in preview.items() if k != "digest"})) == preview["digest"]
    )
    confirm = ["--expect", preview["digest"]]
    assert series(case, args, *confirm, "--output", folder) == preview
    bundle = check_files(saved, position, columns, folder, preview)
    before = OFFLINE["fingerprint"](folder)
    assert series(case, args, *confirm, "--check", folder) == preview
    assert before == OFFLINE["fingerprint"](folder)
    return bundle


def reports(case: Any, logs: dict[Trial, list[Record]]) -> tuple[Any, list[Any]]:
    """Keep an older two-run snapshot made while one input lacked its final 17 bytes."""
    from labmoor.research import protocol

    full = []
    for group, rate in enumerate(STUDY["RATES"]):
        runs: list[str] = []
        materials: list[Any] = []
        for seed in STUDY["SEEDS"]:
            trial = (rate, seed)
            partial = group == 0 and len(runs) == 1
            sample = source(trial, logs[trial], group == 1, pad=partial)
            run = case.second(sample) if runs or group else case.first(sample)
            runs.append(run)
            materials.append(sample)
            if partial:
                case.collect(protocol.CHUNK, pause=True)
                older, _ = case.save(runs, materials[0], None)
                prefix = older.document["experiments"][1]["files"][2]
                assert not prefix["verified"] and prefix["observed_bytes"] == protocol.CHUNK + 17
                original = case.call("report-show", "--report", older.key)
                case.collect(17)
            else:
                case.collect(len(sample.raw))
        current, _ = case.save(runs, *materials)
        assert current.document["schema"] == LIBRARY["V3"]
        full.append(current)
    assert older.document["schema"] == LIBRARY["V1"]
    assert case.call("report-show", "--report", older.key) == original
    assert full[0].document["experiments"][1]["files"][2]["verified"]
    return older, full


def transfer(case: Any, old: Any, full: list[Any]) -> dict[Trial, Export]:
    blank = series(case, command(old, 2))
    assert not blank["rows"] and not blank["axes"] and not blank["fields"]
    series(case, command(old, 2, LONG), error="REPORT_NO_DATA")
    series(case, command(old, 3), error="UNKNOWN_EXPERIMENT")
    series(case, command(old, 5), error="INVALID_REQUEST", status=2)
    extra = ("f1=recorded", "uar=recorded", "lr=train", "samples=train", "elapsed_seconds=train")
    nine = LONG + extra + ("val_loss=val", "test_loss=test")
    series(case, command(old, 1, nine), error="INVALID_REQUEST", status=2)
    result: dict[Trial, Export] = {}
    for group, rate in enumerate(STUDY["RATES"]):
        for position, seed in enumerate(STUDY["SEEDS"], 1):
            trial = (rate, seed)
            saved = old if not result else full[group]
            columns = WIDE if group else LONG
            metric = saved.document["experiments"][position - 1]["metrics"]["values"]
            assert (metric["lr"], metric["seed"]) == trial
            bundle = export(case, saved, position, columns, str(len(result)))
            result[trial] = bundle
            if saved is old:
                # Same first input, new report. The numeric bytes match but the review cannot.
                args = command(full[0], 1, LONG)
                live = series(case, args)
                assert live["output"] == bundle.preview["output"]
                assert live["index"] != bundle.preview["index"]
                target = case.home.parent / "private-copy stale"
                series(
                    case,
                    args,
                    "--expect",
                    bundle.preview["digest"],
                    "--output",
                    target,
                    error="REPORT_SERIES_CHANGED",
                )
                assert not target.exists()
    assert len({sha(value.data) for value in result.values()}) == 8
    return result


def faults(case: Any) -> int:
    """A separate, deliberately unsuitable input never enters the seed comparison."""
    history = [
        dict(
            step=i,
            epoch=i + 0.5,
            iteration=i // 2,
            split="eval",
            loss=1 / (i + 1),
            accuracy=1.25,
        )
        for i in range(1027)
    ]
    summary_row = dict(task="classification", samples=8)
    raw = canonical(dict(summary_row, history=history, confusion_matrix=[[1, 0], [0, 1]]))
    sample = LIBRARY["Input"](raw, history[-1024:], summary_row, True)
    run = case.second(sample)
    case.collect(len(raw))
    saved, _ = case.save([run], sample)
    columns = ("loss=val",)
    out = export(case, saved, 1, columns, "limited")
    assert len(out.points) == 1024 and out.points[0]["step"] == 3
    assert len(out.data) > 49152 and out.preview["index"]["bytes"] > 49152
    for column, axis, error, status in (
        ("accuracy=val", "step", "SERIES_NUMBER", 2),
        ("loss=val", "iteration", "SERIES_ORDER", 2),
        ("loss=val", "epoch", "REPORT_SERIES_AXIS", 3),
        ("loss=recorded", "step", "REPORT_SERIES_SPLIT", 3),
        ("uar=val", "step", "REPORT_SERIES_MAPPING", 3),
    ):
        args = command(saved, 1, (column,), axis)
        series(case, args, "--allow-limited", error=error, status=status)
    base = command(saved, 1, columns)
    check = ("--allow-limited", "--expect", out.preview["digest"], "--check", out.folder)
    for name in (OUTPUT, INDEX):
        path = out.folder / name
        original = path.read_bytes()
        changed = original + b" "
        path.write_bytes(changed)
        series(case, base, *check, error="REPORT_SERIES_CHANGED")
        assert path.read_bytes() == changed
        path.write_bytes(original)
    assert series(case, base, *check) == out.preview
    # Mutate only this synthetic report, preserving the length of the original CSV.
    table = saved.folder / "measurements.csv"
    damaged = saved.table.replace(b"0.25,", b"0.35,", 1)
    assert len(damaged) == len(saved.table) and damaged != saved.table
    table.write_bytes(damaged)
    series(case, command(saved, 1), error="REPORT_FILE_CHANGED")
    series(case, base, *check, error="REPORT_FILE_CHANGED")
    assert table.read_bytes() == damaged
    return len(out.points)


def approve(cpu: Any, files: dict[Trial, Export]) -> dict[Trial, Any]:
    """The historical preview digest must not count as a CPU import approval."""
    logs: dict[Trial, Any] = {}
    assert cpu.call("pause")["mode"] == "PAUSED"
    for trial, export in files.items():
        label = f"步长 {trial[0]} 种子 {trial[1]}"
        path = export.folder / OUTPUT
        args = ["series-import", "--format", "jsonl", "--file", path, "--label", label]
        preview = cpu.call(*args)["preview"]
        assert preview["sha256"] == sha(export.data) and preview["size"] == len(export.data)
        assert canonical(preview["summary"]) == canonical(export.preview["summary"])
        if not logs:
            cpu.call(
                *args,
                "--accept",
                export.preview["digest"],
                "--request",
                secrets.token_hex(16),
                error="SERIES_DIGEST",
            )
            assert not cpu.call("series-list")["items"]
        item = cpu.call(*args, "--accept", sha(export.data), "--request", secrets.token_hex(16))
        queued = item["series"]
        assert queued["state"] == "QUEUED" and queued["receipt"] is None
        logs[trial] = STUDY["Log"](queued["id"], label, export.data)
    assert cpu.call("resume")["mode"] == "RUNNING"
    deadline = time.monotonic() + 45
    while True:
        page = cpu.call("series-list")
        items = {item["id"]: item for item in page["items"]}
        assert page["next"] is None and items.keys() == {log.key for log in logs.values()}
        states = {v["state"] for v in items.values()}
        if states == {"READY"}:
            break
        assert states <= {"QUEUED", "READY"} and time.monotonic() < deadline
        time.sleep(0.15)
    assert cpu.call("pause")["mode"] == "PAUSED"
    for trial, log in logs.items():
        assert items[log.key]["receipt"] == log.source("loss")["receipt"]
        records = cpu.call("series-data", "--series", log.key, "--limit", 100)
        assert records["next"] is None
        assert canonical(records["items"]) == canonical(files[trial].points)
    return logs


def analyze(cpu: Any, files: dict[Trial, Export], choices: Any) -> Record:
    from labmoor.controller import identity

    first = next(iter(files.values()))
    assert not cpu.home.exists()
    cpu.call("init", "--capacity", 1)
    with STUDY["HELPERS"]["serving"](cpu):
        health = cpu.call("health")
        assert health["target"] == "local-cpu" and health["build"] == identity.build()
        logs = approve(cpu, files)
        before = cpu.call("series-list")
        # Recompute all receipts, row links and moments with the independent study oracle.
        expected = STUDY["expected"](logs, choices, "loss", "accuracy")
        packet = STUDY["review"](cpu, expected)
        result: Record = packet["result"]
        assert result["common"] == sorted(STUDY["SEEDS"]) and result["verdict"] == "DESCRIPTIVE"
        assert [g["mean"] for g in result["groups"]] == [0.830078125, 0.8125]
        evidence = cpu.folder / "private-copy 选步结果.json"
        evidence.write_bytes(canonical(dict(ok=True, **packet)))
        restarted = cpu.call("restart")
        assert restarted["controller"] == health["controller"]
        assert restarted["instance"] != health["instance"] and restarted["build"] == health["build"]
        assert cpu.call("series-list") == before
        checked = cpu.call("series-select", "--verify", evidence)
        assert checked["verified"] and checked["evidence"] == result["evidence"]
        assert checked["common"] == 4 and checked["sources"] == 8
        assert STUDY["review"](cpu, expected) == packet
        select = ("--series", next(iter(logs.values())).key)
        output = cpu.folder / "private-copy 数值回读.jsonl"
        cpu.call("series-export", *select, "--out", output)
        assert output.read_bytes() == first.data
        assert not cpu.call("tasks", "--limit", 1)["items"]
        assert not cpu.call("plans", "--limit", 1)["items"]
        return result


def exercise(case: Any, cpu: Any) -> Record:
    import labmoor

    case.stage = "synthetic CPU fit"
    logs, choices = STUDY["study"]()
    assert sha(canonical(list(logs.values()))) == (
        "dcafc0b94df11f7a3be0520866ccb02dbcb999ce74b160dae43022500ee4e67a"
    )
    old, full = reports(case, logs)
    assert case.call("capabilities")["capabilities"]["research"]["report_series"] == FORMAT
    limited = faults(case)
    inventory = case.call("report-list", "--limit", 12)["reports"]
    assert inventory["total"] == 4 and inventory["next"] is None
    assert {item["state"] for item in inventory["items"]} == {"FILES_ONLY"}
    assert {report.key for report in [old, *full]} < {item["sha256"] for item in inventory["items"]}
    peer = list(case.fixture.peer.commands)
    assert peer.count("submit") == 9 and peer.count("read") == 10
    before = OFFLINE["fingerprint"](case.home)
    files = transfer(case, old, full)
    copies = [OFFLINE["fingerprint"](f.folder) for f in files.values()]
    assert not cpu.home.exists() and case.home.parent == cpu.home.parent and case.home != cpu.home
    result = analyze(cpu, files, choices)
    assert copies == [OFFLINE["fingerprint"](f.folder) for f in files.values()]
    assert before == OFFLINE["fingerprint"](case.home)
    assert case.fixture.peer.commands == peer
    return dict(
        version=labmoor.__version__,
        synthetic_peer=True,
        research_cli_calls=case.calls,
        reports=inventory["total"],
        partial_snapshot_preserved=True,
        damaged_csv_rejected=True,
        limited_rows=limited,
        imported=len(files),
        rows=sum(len(f.points) for f in files.values()),
        rates=list(STUDY["RATES"]),
        seeds=result["common"],
        select="val.loss",
        steps=list(STUDY["STEPS"]),
        measure="test.accuracy",
        chosen=[
            [c["chosen"] for c in result["cells"] if c["group"] == i]
            for i in range(len(STUDY["RATES"]))
        ],
        means=[g["mean"] for g in result["groups"]],
        sample_stdev=[g["stdev"] for g in result["groups"]],
        paired_delta=result["groups"][1]["delta_mean"],
        paired_stdev=result["groups"][1]["delta_stdev"],
        verdict=result["verdict"],
        verified_after_restart=True,
    )


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true")
    mode.add_argument("--require-wheel", action="store_true")
    args = parser.parse_args()
    case = cpu = None
    try:
        entry = COMMON["app"](args.require_wheel)
        import labmoor
        from labmoor import transport

        package = Path(labmoor.__file__).resolve()
        with COMMON["disposable"]("lm-report-series-") as folder:
            case = LIBRARY["Case"](folder, package, args.require_wheel)
            cpu = COMMON["Check"](entry, folder)
            with patch.object(transport, "_run", side_effect=AssertionError):
                outcome = exercise(case, cpu)
    except Exception as exc:
        stage = case.stage if case else "installation"
        if cpu and cpu.stage != "setup":
            stage = cpu.stage
        frames = traceback.extract_tb(exc.__traceback__)
        line = next((f.lineno for f in reversed(frames) if f.filename == __file__), None)
        raise SystemExit(f"Report series check failed during {stage} (line {line})") from None
    print(json.dumps(dict(edition="source" if args.source else "wheel", **outcome)))


if __name__ == "__main__":
    main()
