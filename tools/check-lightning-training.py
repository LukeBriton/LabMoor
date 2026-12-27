"""Check real Lightning CPU logs, separate approvals and paired validation loss.

Run python -I -B tools/check-lightning-training.py --training-python PATH
with --source or --require-wheel. PATH selects a separate, trusted local venv
with CPU PyTorch and pytorch-lightning already installed. This optional check
never installs anything. Only its single training child imports these packages.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import runpy
import secrets
import subprocess
import sys
import time
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any, NamedTuple, Protocol

LIGHTNING = runpy.run_path(str(Path(__file__).with_name("check-lightning.py")))
COHORT = runpy.run_path(str(Path(__file__).with_name("check-cohort.py")))
COMMON = LIGHTNING["COMMON"]
canonical, sha, location = LIGHTNING["canonical"], COMMON["sha"], LIGHTNING["location"]
Record = dict[str, Any]
RATES = (0.03125, 0.25)
SEEDS = (17, 29, 43)
EPOCHS, BATCHES, BATCH_SIZE = 4, 3, 16
LAST = EPOCHS * BATCHES - 1  # CSVLogger uses zero-based optimizer steps.
TRIALS = [(rate, seed) for rate in RATES for seed in SEEDS]


class Case(Protocol):
    folder: Path
    home: Path
    stage: str
    env: dict[str, str]

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


def _offline(event: str, args: tuple[object, ...]) -> None:
    if event.startswith("socket.") and event != "socket.gethostname":
        os._exit(91)
    if event in ("subprocess.Popen", "os.system", "os.posix_spawn", "os.spawn", "os.exec"):
        os._exit(92)


def fit() -> None:
    """Run only in the explicitly supplied interpreter and empty temporary directory."""
    sys.addaudithook(_offline)
    assert sys.flags.isolated and sys.dont_write_bytecode and sys.prefix != sys.base_prefix
    assert Path.home() == Path.cwd()
    import pytorch_lightning as pl  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]

    assert torch.version.cuda is None and torch.version.hip is None
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    assert torch.get_num_threads() == torch.get_num_interop_threads() == 1

    class Classifier(pl.LightningModule):  # type: ignore[misc]
        def __init__(self, rate: float) -> None:
            super().__init__()
            self.rate = rate
            self.layer = torch.nn.Linear(3, 2)
            self.steps: list[list[float]] = []
            self.validation: list[list[float]] = []

        def training_step(self, batch: Any, batch_idx: int) -> Any:
            x, y = batch
            scores = self.layer(x)
            loss = torch.nn.functional.cross_entropy(scores, y)
            acc = (scores.argmax(dim=1) == y).float().mean()
            self.steps.append([loss.item(), acc.item()])
            self.log("train_loss", loss, on_step=True, on_epoch=False)
            self.log("lr", self.optimizers().param_groups[0]["lr"], on_step=True, on_epoch=False)
            self.log("train_acc", acc, on_step=False, on_epoch=True)
            return loss

        def validation_step(self, batch: Any, batch_idx: int) -> None:
            x, y = batch
            scores = self.layer(x)
            loss = torch.nn.functional.cross_entropy(scores, y)
            acc = (scores.argmax(dim=1) == y).float().mean()
            self.validation.append([loss.item(), acc.item()])
            self.log("val_loss", loss, on_step=False, on_epoch=True)
            self.log("val_acc", acc, on_step=False, on_epoch=True)

        def configure_optimizers(self) -> Any:
            return torch.optim.SGD(self.parameters(), lr=self.rate)

    # One fixed split and batch order. Only the initialization and SGD rate vary.
    inputs = torch.randn((BATCHES + 1) * BATCH_SIZE, 3, generator=torch.Generator().manual_seed(83))
    targets = (inputs[:, 0] - 0.7 * inputs[:, 1] + 0.25 * inputs[:, 2] > 0).long()
    data = torch.utils.data

    def loader(part: slice) -> Any:
        assert len(targets[part].unique()) == 2
        return data.DataLoader(
            data.TensorDataset(inputs[part], targets[part]),
            batch_size=BATCH_SIZE,
            shuffle=False,
            num_workers=0,
        )

    train, val = loader(slice(None, -BATCH_SIZE)), loader(slice(-BATCH_SIZE, None))
    initial: dict[int, Any] = {}
    runs = []
    for index, (rate, seed) in enumerate(TRIALS):
        torch.manual_seed(seed)
        model = Classifier(rate)
        start = torch.nn.utils.parameters_to_vector(model.parameters()).detach().clone()
        assert torch.equal(initial.setdefault(seed, start), start)
        logger = pl.loggers.CSVLogger(str(Path.cwd()), name=f"trial-{index}", version=0)
        trainer = pl.Trainer(
            accelerator="cpu",
            devices=1,
            max_epochs=EPOCHS,
            deterministic=True,
            logger=logger,
            enable_checkpointing=False,
            enable_progress_bar=False,
            enable_model_summary=False,
            log_every_n_steps=1,
            num_sanity_val_steps=0,
        )
        trainer.fit(model, train, val)
        assert trainer.global_step == LAST + 1 and trainer.strategy.root_device.type == "cpu"
        assert not torch.equal(start, torch.nn.utils.parameters_to_vector(model.parameters()))
        with torch.no_grad():
            scores = model.layer(inputs[-BATCH_SIZE:])
            held_out = torch.nn.functional.cross_entropy(scores, targets[-BATCH_SIZE:]).item()
        assert held_out == model.validation[-1][0]
        runs.append(dict(steps=model.steps, validation=model.validation))
    print(
        json.dumps(
            dict(torch=torch.__version__, lightning=pl.__version__, runs=runs), allow_nan=False
        )
    )


def train(case: Case, python: Path) -> Record:
    case.stage = "training environment"
    assert not python.as_posix().startswith("//")
    python = python.absolute()
    assert python.is_file() and python.parent.resolve() != Path(sys.executable).parent.resolve()
    folder = case.folder / "private-input CPU"
    folder.mkdir(mode=0o700)
    env = dict(case.env)
    for key in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR", "LOCALAPPDATA", "APPDATA"):
        env[key] = str(folder)
    for key in (
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        env[key] = "1"
    env.update(
        PATH=os.pathsep.join([str(python.parent), os.defpath]),
        CUDA_VISIBLE_DEVICES="",
        LIGHTNING_DISABLE_TELEMETRY="1",
        TORCH_HOME=str(folder),
        XDG_CACHE_HOME=str(folder),
        MPLCONFIGDIR=str(folder),
    )
    case.stage = "isolated Lightning training"
    entry = "import runpy,sys; runpy.run_path(sys.argv[1])['fit']()"
    start = time.monotonic()
    child = subprocess.run(
        [python, "-I", "-B", "-X", "utf8", "-c", entry, Path(__file__).resolve()],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )
    if child.returncode in (91, 92):
        case.stage = (
            "training child offline guard"
            if child.returncode == 91
            else "training child process guard"
        )
    assert child.returncode == 0 and len(child.stdout) < 16384
    report: Record = json.loads(child.stdout)
    assert len(report["runs"]) == len(TRIALS) and not list(folder.rglob("*.ckpt"))
    report["training_seconds"] = round(time.monotonic() - start, 3)
    return report


class Trial(NamedTuple):
    source: Path
    output: Path
    review: Record
    points: list[Record]


def trace(data: bytes, expected: Record, rate: float, output: Path, review: Record) -> list[Record]:
    """Independently project the observed CSV rows, including delayed epoch summaries."""
    original = data.splitlines(keepends=True)
    reader = csv.DictReader(data.decode("utf-8").splitlines(), strict=True)
    columns = {
        "train_loss": ("train", "loss"),
        "lr": ("train", "lr"),
        "train_acc": ("train", "accuracy"),
        "val_loss": ("val", "loss"),
        "val_acc": ("val", "accuracy"),
    }
    header = reader.fieldnames
    assert header and set(header) == {"step", "epoch", *columns}
    assert review["source"] == dict(
        size=len(data), sha256=sha(data), records=len(original) - 1, columns=len(header)
    )
    mapping = [
        dict(column=i, split=columns[name][0], metric=columns[name][1])
        for i, name in enumerate(header, 1)
        if name in columns
    ]
    assert review["mapping"] == dict(
        step=header.index("step") + 1,
        epoch=header.index("epoch") + 1,
        omit_zero_lr=False,
        columns=mapping,
    )
    tokens: dict[tuple[str, int], dict[str, str]] = {}
    fields: dict[tuple[str, int], dict[str, list[int]]] = {}
    for number, row in enumerate(reader, 2):
        step = int(row["step"])
        assert int(row["epoch"]) == step // BATCHES
        names = [key for key in columns if row[key]]
        assert names and len(names) < len(columns)
        for split in ("train", "val"):
            take = {columns[k][1]: row[k] for k in names if columns[k][0] == split}
            if not take:
                continue
            key = split, step
            values = tokens.setdefault(key, {})
            origins = fields.setdefault(key, {})
            assert not values.keys() & take.keys()
            for name, value in dict(take, epoch=row["epoch"]).items():
                assert values.setdefault(name, value) == value
                origins.setdefault(name, []).append(number)
    assert len(expected["steps"]) == LAST + 1 and len(expected["validation"]) == EPOCHS
    assert [s for split, s in tokens if split == "train"] == list(range(LAST + 1))
    assert [s for split, s in tokens if split == "val"] == list(
        range(BATCHES - 1, LAST + 1, BATCHES)
    )
    for step, (loss, _) in enumerate(expected["steps"]):
        train = tokens["train", step]
        assert float(train["loss"]) == loss and float(train["lr"]) == rate
        assert ("accuracy" in train) == ((step + 1) % BATCHES == 0)
    for epoch, (loss, acc) in enumerate(expected["validation"]):
        last = (epoch + 1) * BATCHES - 1
        val = tokens["val", last]
        assert (float(val["loss"]), float(val["accuracy"])) == (loss, acc)
        batches = expected["steps"][epoch * BATCHES : last + 1]
        # Lightning logs a float32 mean of equally sized batches.
        average = sum(pair[1] for pair in batches) / BATCHES
        assert math.isclose(float(tokens["train", last]["accuracy"]), average, abs_tol=1e-7)

    raw = (output / "measurements.jsonl").read_bytes()
    proof = (output / "provenance.json").read_bytes()
    rows = raw.splitlines(keepends=True)
    assert len(rows) == len(tokens)
    assert review["merged"] == len(original) - 1 - len(rows) == EPOCHS
    assert review["duplicates"] == 0 and not any(review["ignored"].values())
    assert review["output"] == dict(
        file="measurements.jsonl", size=len(raw), sha256=sha(raw), rows=len(rows)
    )
    assert review["provenance"] == dict(file="provenance.json", size=len(proof), sha256=sha(proof))
    index = {k: v for k, v in review.items() if k not in ("digest", "provenance")}
    index["source_lines"] = [location(original, i) for i in range(1, len(original) + 1)]
    index["lines"] = []
    points = []
    for line, ((split, step), metrics) in enumerate(tokens.items(), 1):
        pos = location(rows, line)
        index["lines"].append(dict(line=line, sha256=pos["sha256"], fields=fields[split, step]))
        lexemes = json.loads(rows[line - 1], parse_float=str, parse_int=str)
        assert lexemes == dict(segment="0", split=split, step=str(step), **metrics)
        numbers = {k: int(v) if k == "epoch" else float(v) for k, v in metrics.items()}
        points.append(dict(**pos, segment=0, split=split, step=step, index=line, values=numbers))
    assert proof == canonical(index)
    return points


def project(case: Case, observations: list[Record]) -> list[Trial]:
    trials = []
    for i, ((rate, _), observed) in enumerate(zip(TRIALS, observations, strict=True)):
        source = case.folder / "private-input CPU" / f"trial-{i}" / "version_0" / "metrics.csv"
        output = case.folder / f"private-copy 数值 & 来源 {i}"
        command = ("lightning-convert", "--file", source)
        review = case.call(*command)["preview"]
        assert review["format"] == "lightning-csv-1"
        assert review["digest"] == sha(
            canonical({k: v for k, v in review.items() if k != "digest"})
        )
        saved = case.call(*command, "--out", output, "--accept", review["digest"])
        assert saved["written"] is True and review == saved["preview"]
        case.stage = "CSV observations and physical origins"
        points = trace(source.read_bytes(), observed, rate, output, review)
        trials.append(Trial(source, output, review, points))
    assert not case.home.exists()
    return trials


def summary(points: list[Record]) -> Record:
    groups = []
    for split in ("train", "val"):
        rows = [p for p in points if p["split"] == split]
        metrics = {}
        for key in {k for p in rows for k in p["values"]}:
            values = [p["values"][key] for p in rows if key in p["values"]]
            metrics[key] = dict(
                n=len(values), missing=len(rows) - len(values), min=min(values), max=max(values)
            )
        groups.append(
            dict(
                segment=0,
                split=split,
                rows=len(rows),
                first_step=rows[0]["step"],
                last_step=rows[-1]["step"],
                metrics=metrics,
            )
        )
    return dict(rows=len(points), groups=groups)


def ingest(case: Case, trials: list[Trial]) -> list[Record]:
    assert case.call("series-list")["budget"]["count"] == 0
    sources = []
    for (rate, seed), trial in zip(TRIALS, trials, strict=True):
        path = trial.output / "measurements.jsonl"
        label = f"SGD {rate} 种子 {seed}"
        args = ("series-import", "--file", path, "--format", "jsonl", "--label", label)
        preview = case.call(*args)["preview"]
        raw = path.read_bytes()
        meta = dict(label=label, format="jsonl", size=len(raw), sha256=sha(raw))
        overview = summary(trial.points)
        assert canonical(preview) == canonical(
            dict(
                **meta,
                summary=overview,
                retains_source=True,
                retains_received_on_cancel=True,
            )
        )
        accepted = case.call(
            *args, "--accept", preview["sha256"], "--request", secrets.token_hex(16)
        )
        item = accepted["series"]
        assert item["state"] == "QUEUED" and item["rows"] == len(trial.points)
        receipt = sha(canonical(["local-measurements-1", dict(id=item["id"], **meta), overview]))
        sources.append(
            dict(
                id=item["id"],
                label=label,
                format="jsonl",
                sha256=sha(raw),
                receipt=receipt,
                segment=0,
                rows=EPOCHS,
                n=EPOCHS,
                first_step=BATCHES - 1,
                last_step=LAST,
            )
        )
    assert case.call("resume")["mode"] == "RUNNING"
    deadline = time.monotonic() + 30
    while True:
        page = case.call("series-list")
        assert page["next"] is None and page["budget"]["count"] == len(TRIALS)
        items = {item["id"]: item for item in page["items"]}
        states = {i["state"] for i in items.values()}
        if states == {"READY"}:
            break
        assert states <= {"READY", "QUEUED"} and time.monotonic() < deadline
        time.sleep(0.15)
    assert case.call("pause")["mode"] == "PAUSED"
    assert len(items) == len(sources)
    for source, trial in zip(sources, trials, strict=True):
        assert items[source["id"]]["receipt"] == source["receipt"]
        page = case.call("series-data", "--series", source["id"])
        assert page["next"] is None and canonical(page["items"]) == canonical(trial.points)
    return sources


def reference(trials: list[Trial], sources: list[Record]) -> Record:
    """Build the complete expected packet from original CSV observations and byte ranges."""
    groups = []
    cells = []
    samples: list[list[Decimal]] = []
    for group, rate in enumerate(RATES):
        members, observations = [], []
        for j, seed in enumerate(SEEDS):
            i = group * len(SEEDS) + j
            key = sources[i]["id"]
            members.append(dict(id=key, segment=0, unit=seed))
            (point,) = [p for p in trials[i].points if p["split"] == "val" and p["step"] == LAST]
            loss = point["values"]["loss"]
            observations.append(Decimal.from_float(loss))
            positions = {name: point[name] for name in ("line", "offset", "length")}
            cells.append(dict(group=group, unit=seed, id=key, status="OK", value=loss, **positions))
        groups.append(dict(label=f"SGD {rate}", members=members))
        samples.append(observations)
    design = dict(axis="seed", split="val", metric="loss", step=LAST, groups=groups)
    preview: Record = dict(
        format="local-cohort-1", design=design, units=list(SEEDS), sources=sources
    )
    preview["digest"] = sha(canonical(preview))
    summaries = []
    with localcontext() as ctx:
        ctx.prec = 120
        totals = [sum(values) for values in samples]
        for i, values in enumerate(samples):
            mean, spread = COHORT["sample"](values)
            rank = 1 + sum(total < totals[i] for total in totals)
            differences = [x - y for x, y in zip(values, samples[0], strict=True)] if i else []
            delta, deviation = COHORT["sample"](differences) if differences else (None, None)
            summaries.append(
                dict(
                    group=i,
                    rank=rank,
                    available=len(values),
                    n=len(values),
                    mean=mean,
                    stdev=spread,
                    delta_mean=delta,
                    delta_stdev=deviation,
                    wins=sum(d < 0 for d in differences),
                    losses=sum(d > 0 for d in differences),
                    ties=differences.count(Decimal(0)),
                )
            )
    result = dict(
        direction="minimize",
        verdict="RANKED",
        common=list(SEEDS),
        excluded=[],
        cells=cells,
        groups=summaries,
    )
    packet = dict(preview=preview, result=result)
    result["evidence"] = sha(canonical(packet))
    return packet


def exercise(case: Case, python: Path) -> Record:
    report = train(case, python)
    trials = project(case, report.pop("runs"))
    case.call("init")
    with COHORT["serving"](case):
        health = case.call("health")
        assert health["target"] == "local-cpu" and case.call("pause")["mode"] == "PAUSED"
        sources = ingest(case, trials)
        case.stage = "independent paired losses"
        packet = reference(trials, sources)
        design, cli, gui = COHORT["save"](case, packet)
        case.call("restart")
        after = case.call("health")
        assert after["controller"] == health["controller"] and after["mode"] == "PAUSED"
        assert after["instance"] != health["instance"]
        COHORT["compare"](case, design, packet)
        for path in (cli, gui):
            assert case.call("series-cohort", "--verify", path) == dict(
                ok=True,
                verified=True,
                digest=packet["preview"]["digest"],
                evidence=packet["result"]["evidence"],
                sources=len(trials),
                common=len(SEEDS),
            )
        for trial in trials:
            verified = case.call(
                "lightning-convert",
                "--file",
                trial.source,
                "--verify",
                trial.output,
                "--accept",
                trial.review["digest"],
            )
            assert verified["verified"] is True and verified["preview"] == trial.review
        assert not case.call("tasks", "--limit", 1)["items"]
    assert all(re.fullmatch(r"[0-9a-z.+-]{1,32}", report[k]) for k in ("torch", "lightning"))
    return dict(
        **report,
        trials=len(trials),
        epochs=EPOCHS,
        rates=RATES,
        seeds=SEEDS,
        csv_records=sum(t.review["source"]["records"] for t in trials),
        merged=sum(t.review["merged"] for t in trials),
        imported_rows=sum(len(t.points) for t in trials),
        validation_step=LAST,
        validation_loss=packet["result"]["groups"],
        restarted=True,
        verified=len(trials),
        cohort_files=2,
    )


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true")
    mode.add_argument("--require-wheel", action="store_true")
    parser.add_argument("--training-python", required=True, type=Path)
    args = parser.parse_args()
    case = None
    try:
        entry = COMMON["app"](args.require_wheel)
        with COMMON["disposable"]("lm-lightning-cpu-") as folder:
            case = COMMON["Check"](entry, folder)
            report = exercise(case, args.training_python)
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"Lightning training check failed during {stage}") from None
    print(json.dumps(dict(edition="source" if args.source else "wheel", **report)))


if __name__ == "__main__":
    main()
