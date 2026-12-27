"""Check saved research reports in a disposable, completely synthetic ledger.

Run python -I -B tools/check-report-library.py --source or --require-wheel.
The existing test peer supplies in-memory terminal receipts and text blocks.
Each operator command is a fresh offline CLI process. No actual job, SSH,
TensorBoard installation, remote project or existing research home is used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import struct
import subprocess
import sys
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple
from unittest.mock import patch

OFFLINE = runpy.run_path(str(Path(__file__).with_name("check-transfer-review.py")))
FORMAT = "research-report-library-1"
V1 = "labmoor-research-report-v1"
V3 = "labmoor-research-report-v3"
METRICS = "metrics.json"
Record = dict[str, Any]
PRIVATE = (
    "node.invalid",
    "fixture-trust",
    "private-marker",
    "private-log",
    "/fixture",
    METRICS,
    "run.py",
    "epoch.pt",
)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class Input(NamedTuple):
    raw: bytes
    history: list[Record]
    summary: Record
    limited: bool


def metrics(second: bool) -> Input:
    from labmoor.research import protocol as wire

    summary = dict(
        task="classification",
        split="test",
        samples=256,
        accuracy=0.875 if second else 0.8125,
        loss=0.0625 if second else 0.125,
    )
    rows = []
    for i in range(1, (1027 if second else 15) + 1):
        # Keep an integer and a non-dyadic fraction that cannot round-trip through float32.
        row: Record = dict(step=2**25 + i, stage="train", loss=1 / (i + 1))
        if i % 4 != 2:
            row["accuracy"] = (i % 17) / 16
        rows.append(row)
    source = dict(
        summary,
        history=[dict(row, note="private-marker") for row in rows],
        metadata="private-marker",
    )
    data = canonical(source)
    assert len(data) < wire.CHUNK
    if second:
        # Finish the JSON only in the next read. The first block is not a complete file.
        data = data[:-1].ljust(wire.CHUNK + 16, b" ") + b"}"
    return Input(data, rows[-1024:], summary, second)


class Report(NamedTuple):
    key: str
    folder: Path
    document: Record
    table: bytes
    inputs: tuple[Input | None, ...]


def private(data: object, folder: Path) -> None:
    visible = json.dumps(data, ensure_ascii=False)
    assert not any(marker in visible for marker in (*PRIVATE, folder.name))


class Case:
    def __init__(self, folder: Path, package: Path, wheel: bool):
        self.fixture = OFFLINE["Case"](folder, package, wheel)
        self.home: Path = self.fixture.home
        self.root = self.home / "research" / "reports"
        self.stage = "setup"
        self.calls = 0

    def call(self, op: str, *args: object, error: str | None = None, status: int = 0) -> Record:
        self.calls += 1
        self.stage = f"{op} #{self.calls}"
        readonly = error is not None or "--confirm" not in args
        before = OFFLINE["fingerprint"](self.home) if readonly else None
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                *self.fixture.entry,
                "--home",
                self.home,
                "research",
                op,
                *map(str, args),
                "--json",
            ],
            env=self.fixture.env,
            cwd=self.home.parent,
            timeout=30,
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )
        assert not readonly or before == OFFLINE["fingerprint"](self.home)
        assert not process.stderr and 0 < len(process.stdout) <= 131072
        body: Record = json.loads(process.stdout)
        private(body, self.home.parent)
        assert process.returncode == status and body["ok"] is (error is None)
        if error:
            assert body["error"]["code"] == error
            assert body.keys().isdisjoint({"reports", "report", "rows", "curve", "tensorboard"})
        else:
            assert body["schema_version"] == 1
        return body

    def first(self, source: Input) -> str:
        from labmoor import transport

        self.stage = "first synthetic terminal receipt"
        peer = self.fixture.peer
        peer.data[METRICS] = source.raw
        with patch.object(transport, "_run", peer.exchange):
            run, attempt = peer.setup()
        self.fixture.run, self.fixture.attempt = run, attempt
        return str(run)

    def second(self, source: Input) -> str:
        """Use the same registered project with a fresh proposal, Run and Attempt."""
        from labmoor import transport
        from labmoor.research import actions, control, records, workspace

        self.stage = "second synthetic terminal receipt"
        peer = self.fixture.peer
        peer.status = {}
        peer.data[METRICS] = source.raw
        settings = workspace.defaults("sample", ["run.py"], "run.py", ["worker"])
        settings.update(
            outputs=[METRICS],
            checkpoints=[OFFLINE["MODEL"]],
            seconds=30,
            memory_mib=64,
            argv=["--synthetic", "private-marker"],
        )
        with patch.object(transport, "_run", peer.exchange):
            plan = control.prepare(self.home, settings)
            args = dict(plan=plan["id"], confirm=records.plan_digest(plan))
            review = actions.preview(self.home, "launch", args)
            reply = actions.perform(self.home, review, actions.approved(review, "terminal"))
        assert reply["execution"] == "SUCCEEDED" and plan["run"] != self.fixture.run
        self.fixture.run, self.fixture.attempt = plan["run"], plan["attempt"]
        return str(plan["run"])

    def collect(self, size: int, *, pause: bool = False) -> None:
        from labmoor import transport

        self.stage = "synthetic metric block"
        with patch.object(transport, "_run", self.fixture.peer.exchange):
            self.fixture.supply([METRICS], size, pause=pause)

    def save(self, runs: list[str], *inputs: Input | None) -> tuple[Report, str]:
        args = [item for run in runs for item in ("--run", run)]
        preview = self.call("report", *args)["report"]
        assert not preview["saved"] and len(runs) == len(inputs)
        key = preview["sha256"]
        folder = self.root / key
        assert not folder.exists()
        saved = self.call("report", *args, "--confirm", preview["confirm"])["report"]
        assert saved == dict(preview, saved=True, directory="research/reports/" + key)
        raw = (folder / "report.json").read_bytes()
        table = (folder / "measurements.csv").read_bytes()
        doc = json.loads(raw)
        private(doc, self.home.parent)
        assert sha(raw) == key and raw == canonical(doc) + b"\n"
        assert sha(table) == saved["csv_sha256"] == doc["csv"]["sha256"]
        assert len(raw) + len(table) == saved["bytes"]
        assert [row["run"] for row in doc["experiments"]] == runs
        assert saved["rows"] == sum(len(v.history) + 1 for v in inputs if v)
        assert [e["source"] for e in saved["experiments"]] == [
            sha(v.raw) if v else None for v in inputs
        ]
        return Report(key, folder, doc, table, inputs), preview["confirm"]


def projection(saved: Report) -> tuple[Record, list[list[Record]]]:
    """Build physical CSV locations and expected scores from the two synthetic inputs."""
    lines: list[bytes] = []
    expected: list[list[Record]] = []
    experiments = []
    columns = sorted({k for s in saved.inputs if s for v in [*s.history, s.summary] for k in v})
    lines.append((",".join(["experiment", "section", "row", *columns]) + "\r\n").encode())
    offset = len(lines[0])
    document = saved.document
    for item, source in zip(document["experiments"], saved.inputs, strict=True):
        index = item["index"]
        names = (
            "index run attempt execution exit_code approved_at started_at finished_at "
            "plan origin snapshot environment_sha256"
        )
        experiment = {name: item[name] for name in names.split()}
        runner = document if document["schema"] == V1 else item
        experiment.update(
            runner_version=runner["runner_version"],
            runner_sha256=runner["runner_sha256"],
            metrics=None,
        )
        experiments.append(experiment)
        rows: list[Record] = []
        expected.append(rows)
        if source is None:
            assert item["metrics"] is None
            continue
        experiment["metrics"] = dict(
            format="json",
            origin="summary",
            sha256=sha(source.raw),
            limited=source.limited,
            warnings=[],
            values=source.summary,
            history_rows=len(source.history),
            file_index=3,
            fields=["accuracy", "loss", "step"],
        )
        for section, values in (("history", source.history), ("summary", [source.summary])):
            for n, row in enumerate(values, 1):
                fields = [str(index), section, str(n), *(str(row.get(k, "")) for k in columns)]
                raw = (",".join(fields) + "\r\n").encode("ascii")
                lines.append(raw)
                rows.append(
                    dict(
                        section=section,
                        row=n,
                        line=len(lines),
                        offset=offset,
                        length=len(raw),
                        sha256=sha(raw),
                        values=row,
                    )
                )
                offset += len(raw)
    assert b"".join(lines) == saved.table
    csv = dict(bytes=offset, rows=len(lines) - 1, sha256=sha(saved.table))
    assert dict(csv, file="measurements.csv") == document["csv"]
    full = len(saved.inputs) == 2 and all(saved.inputs)
    assert document["schema"] == (V3 if full else V1)
    comparison = document["comparison"]
    if full:
        assert not comparison["warnings"] and comparison["baseline"] == experiments[0]["run"]
        deltas = {r["field"]: r["deltas"] for r in comparison["rows"]}
        assert deltas == dict(accuracy=[0.0, 0.0625], loss=[0.0, -0.0625], samples=None)
    else:
        assert comparison is None
    return dict(
        format=FORMAT,
        verified=True,
        sha256=saved.key,
        schema=document["schema"],
        legacy=not full,
        csv=csv,
        experiments=experiments,
        comparison=comparison,
    ), expected


def show(case: Case, saved: Report) -> list[list[Record]]:
    expected, rows = projection(saved)
    actual = case.call("report-show", "--report", saved.key)["report"]
    assert canonical(actual) == canonical(expected)
    return rows


def read(case: Case, saved: Report, index: int, expected: list[Record], *, start: int = 0) -> None:
    """Read a page boundary and its successor through separate CLI processes."""
    args = ("--report", saved.key, "--experiment", index)
    base = dict(
        format=FORMAT,
        verified=True,
        sha256=saved.key,
        csv_sha256=sha(saved.table),
        experiment=index,
    )
    after = start
    while True:
        reply = case.call("report-rows", *args, "--after", after, "--limit", 8)["rows"]
        items = expected[after : after + 8]
        after += len(items)
        target = dict(
            base, total=len(expected), items=items, next=after if after < len(expected) else None
        )
        assert canonical(reply) == canonical(target)
        if reply["next"] is None:
            break
    source = saved.inputs[index - 1]
    if source is None:
        case.call("report-curve", *args, "--field", "accuracy", error="REPORT_NO_DATA", status=3)
        return
    for field in ("accuracy", "loss", "step"):
        curve = case.call("report-curve", *args, "--field", field)["curve"]
        values = [row.get(field) for row in source.history]
        target = dict(
            base,
            total=len(values),
            n=sum(x is not None for x in values),
            values=values,
            limited=source.limited,
            field=field,
        )
        assert canonical(curve) == canonical(target)


def directory(case: Case, saved: list[Report]) -> None:
    broken = "f" * 64
    (case.root / broken).mkdir(mode=0o700)
    (case.root / "private-marker").write_bytes(b"not a report")
    entries: dict[str, Record] = {
        broken: dict(sha256=broken, state="UNAVAILABLE", schema=None, rows=None, experiments=[])
    }
    for item in saved:
        report = item.document
        heads = [
            {k: e[k] for k in ("run", "execution", "finished_at")} for e in report["experiments"]
        ]
        entries[item.key] = dict(
            sha256=item.key,
            state="FILES_ONLY",
            schema=report["schema"],
            rows=report["csv"]["rows"],
            experiments=heads,
        )
    assert len(entries) == len(saved) + 1
    keys = sorted(entries)
    args: list[str] = []
    for i in range(0, len(keys), 2):
        page = case.call("report-list", "--limit", 2, *args)["reports"]
        selected = keys[i : i + 2]
        expected = dict(
            format=FORMAT,
            total=len(keys),
            skipped=1,
            items=[entries[key] for key in selected],
            next=selected[-1] if i + 2 < len(keys) else None,
        )
        assert canonical(page) == canonical(expected)
        args = ["--after", selected[-1]]
    assert not case.call("report-list", *args)["reports"]["items"]
    case.call("report-list", "--limit", 13, error="INVALID_REQUEST", status=2)


def export(case: Case, old: Report, current: Report, earlier: Record) -> None:
    """The operator must explicitly choose the historical digest and confirm its own export."""
    from labmoor.controller import tensorboard_wire

    args = ("--report", old.key)
    preview = case.call("tensorboard", *args)["tensorboard"]
    live = case.call("tensorboard", "--report", current.key)["tensorboard"]
    assert preview == earlier and not preview["saved"] and preview["files"] == 1
    assert preview["experiments"][1]["skipped"] == "NO_HISTORY"
    assert live["files"] == 2 and live["experiments"][1]["limited"]
    target = old.folder / "tensorboard"
    assert not target.exists() and not (current.folder / "tensorboard").exists()
    case.call("tensorboard", *args, "--confirm", live["confirm"], error="REPORT_CHANGED", status=3)
    assert not target.exists()
    published = case.call("tensorboard", *args, "--confirm", preview["confirm"])["tensorboard"]
    assert published == dict(
        preview, saved=True, directory=f"research/reports/{old.key}/tensorboard"
    )
    manifest = (target / "index.json").read_bytes()
    assert (
        sha(manifest) == preview["index_sha256"]
        and json.loads(manifest)["report_sha256"] == old.key
    )
    meta = published["experiments"][0]
    assert meta["axis"] == "step" and meta["events"] == 15
    # Locate the output in the fixed directory without following a path supplied by JSON.
    (file,) = (target / "experiment-01").glob("events.out.tfevents.*")
    assert file.relative_to(target).as_posix() == meta["file"]
    data = file.read_bytes()
    assert sha(data) == meta["sha256"] and len(data) == published["bytes"]
    frames = list(tensorboard_wire.read(data))
    source = old.inputs[0]
    assert source and len(frames) == len(source.history) + 1
    for frame, row in zip(frames[1:], source.history, strict=True):
        assert frame.step == row["step"]
        values = {v.tag.decode(): v.value for v in frame.values}
        assert values == {
            "step/stage_train/" + k: struct.unpack("<f", struct.pack("<f", v))[0]
            for k, v in row.items()
            if k in ("loss", "accuracy")
        }
    assert not (target / "experiment-02").exists() and not (current.folder / "tensorboard").exists()
    assert (old.folder / "measurements.csv").read_bytes() == old.table
    assert sha((old.folder / "report.json").read_bytes()) == old.key


def damage(case: Case, sacrificial: Report) -> None:
    """Only this additional, synthetic single-run copy is deliberately damaged."""
    csv = sacrificial.folder / "measurements.csv"
    content = sacrificial.table.replace(b"0.875", b"0.375", 1)
    assert len(content) == len(sacrificial.table) and content != sacrificial.table
    csv.write_bytes(content)
    args = ("--report", sacrificial.key)

    def locate() -> Record:
        page = case.call("report-list", "--limit", 12)["reports"]
        return next(item for item in page["items"] if item["sha256"] == sacrificial.key)

    # The cheap listing checks size only. All actual consumers must re-read the evidence.
    assert locate()["state"] == "FILES_ONLY"
    for op, more in (
        ("report-show", ()),
        ("report-rows", ("--experiment", 1)),
        ("report-curve", ("--experiment", 1, "--field", "loss")),
        ("tensorboard", ()),
    ):
        case.call(op, *args, *more, error="REPORT_FILE_CHANGED", status=3)
    assert csv.read_bytes() == content and not (sacrificial.folder / "tensorboard").exists()
    csv.write_bytes(content[:-1])
    assert locate() == dict(
        sha256=sacrificial.key, state="UNAVAILABLE", schema=None, rows=None, experiments=[]
    )
    case.call("report-show", *args, error="REPORT_FILE_CHANGED", status=3)
    assert csv.read_bytes() == content[:-1]


def exercise(case: Case) -> Record:
    import labmoor
    from labmoor.research import protocol as wire

    a, b = metrics(False), metrics(True)
    one = case.first(a)
    assert case.call("capabilities")["capabilities"]["research"]["report_library"] == FORMAT
    assert case.call("report-list")["reports"] == dict(
        format=FORMAT, items=[], total=0, skipped=0, next=None
    )
    assert not case.root.exists()
    blank, _ = case.save([one], None)
    case.collect(len(a.raw))
    first, _ = case.save([one], a)
    two = case.second(b)
    case.collect(wire.CHUNK, pause=True)
    old, stale = case.save([one, two], a, None)
    prefix = old.document["experiments"][1]["files"][2]
    assert prefix["kind"] == "artifact" and prefix["sha256"] == sha(b.raw)
    assert not prefix["verified"] and prefix["local_bytes"] == wire.CHUNK
    assert prefix["observed_bytes"] - prefix["local_bytes"] == 17
    earlier = case.call("tensorboard", "--report", old.key)["tensorboard"]
    previous = show(case, old)
    assert previous[0] and not previous[1]

    case.collect(17)
    peer_calls = list(case.fixture.peer.commands)
    assert peer_calls.count("submit") == 2 and peer_calls.count("read") == 3
    case.call(
        "report", "--run", one, "--run", two, "--confirm", stale, error="REPORT_CHANGED", status=3
    )
    current, _ = case.save([one, two], a, b)
    complete = current.document["experiments"][1]["files"][2]
    assert complete == dict(prefix, verified=True, local_bytes=len(b.raw))
    spare, _ = case.save([two], b)
    files = [blank, first, old, current, spare]
    directory(case, files)
    assert show(case, blank) == [[]]
    assert show(case, first) == [previous[0]]
    assert show(case, old) == previous
    revised = show(case, current)
    assert revised[0] == previous[0] and len(revised[1]) == 1025
    assert len(show(case, spare)[0]) == 1025
    read(case, old, 2, previous[1])
    read(case, current, 2, revised[1], start=1015)
    case.call(
        "report-rows",
        "--report",
        old.key,
        "--experiment",
        2,
        "--after",
        1,
        error="INVALID_REQUEST",
        status=2,
    )
    case.call(
        "report-rows", "--report", old.key, "--experiment", 3, error="UNKNOWN_EXPERIMENT", status=3
    )
    case.call(
        "report-curve",
        "--report",
        old.key,
        "--experiment",
        1,
        "--field",
        "samples",
        error="REPORT_NO_DATA",
        status=3,
    )

    export(case, old, current, earlier)
    damage(case, spare)
    # Reopen the valid report beside the damaged one. Its curve must use the
    # original numbers, including gaps, not the rounded TensorBoard derivative.
    assert show(case, old) == previous
    read(case, old, 1, previous[0])
    assert case.fixture.peer.commands == peer_calls
    return dict(
        version=labmoor.__version__,
        synthetic_peer=True,
        cli_calls=case.calls,
        submissions=2,
        reads=3,
        reports=len(files),
        index_pages=3,
        schemas=[V1, V3],
        supplemented_bytes=complete["local_bytes"] - prefix["local_bytes"],
        original_rows=len(previous[0]),
        current_rows=sum(map(len, revised)),
        retained_history=len(b.history),
        missing=sum("accuracy" not in r for r in b.history),
        exported_files=earlier["files"],
        damaged_copy_rejected=True,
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
        package = OFFLINE["select"](args.require_wheel)
        from labmoor import transport

        with TemporaryDirectory(prefix="lm-library-") as folder:
            case = Case(Path(folder).resolve(), package, args.require_wheel)
            with patch.object(transport, "_run", side_effect=AssertionError):
                report = exercise(case)
    except Exception as exc:
        stage = case.stage if case else "installation"
        frames = traceback.extract_tb(exc.__traceback__)
        line = next((t.lineno for t in reversed(frames) if t.filename == __file__), None)
        raise SystemExit(f"Report library check failed during {stage} (line {line})") from None
    print(json.dumps(dict(edition="source" if args.source else "wheel", **report)))


if __name__ == "__main__":
    main()
