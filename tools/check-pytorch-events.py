"""Compare real CPU PyTorch runs with TensorBoard's reader and the offline LabMoor CLI.

Run python -I -B tools/check-pytorch-events.py --training-python PATH with either
--source or --require-wheel. PATH must be a separate, trusted local venv containing
torch 2.9.1+cpu, tensorboard 2.20.0 and Pillow. No installation or controller is needed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import statistics
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Protocol

Record = dict[str, Any]
TORCH, BOARD = "2.9.1+cpu", "2.20.0"
SEEDS, RATES = (17, 29, 43), (0.03, 0.3)
TRIALS = [(rate, seed) for rate in RATES for seed in SEEDS]
STEPS = (0, 1, 3, 6)  # Completed full-batch updates. Preserve gaps and the initial evaluation.
TAGS = (
    ("train/loss", "train", "loss", "simple32"),
    ("lr", "train", "lr", "tensor32"),
    ("val/loss", "val", "loss", "tensor64"),
    ("PRIVATE/验证正确率", "val", "accuracy", "tensor32"),
)
TRAINING = "private-input CPU"


class Case(Protocol):
    folder: Path
    home: Path
    stage: str
    env: dict[str, str]

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def restrict_child(event: str, args: tuple[object, ...]) -> None:
    # The trusted writer reads the local hostname for its ephemeral filename.
    if event.startswith("socket.") and event != "socket.gethostname":
        os._exit(91)
    if event in (
        "subprocess.Popen",
        "os.system",
        "os.posix_spawn",
        "os.spawn",
        "os.exec",
        "os.fork",
        "os.forkpty",
        "os.startfile",
    ):
        os._exit(92)


def one_cpu() -> None:
    """Limit this child, including the asynchronous event writer, to one allowed CPU."""
    if sys.platform == "win32":
        import ctypes

        api = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        process = ctypes.c_void_p(-1)  # Current process pseudo-handle.
        mask, system = ctypes.c_size_t(), ctypes.c_size_t()
        args = process, ctypes.byref(mask), ctypes.byref(system)
        assert api.GetProcessAffinityMask(*args)
        core = mask.value & -mask.value
        assert core and api.SetProcessAffinityMask(process, ctypes.c_size_t(core))
        assert api.GetProcessAffinityMask(*args) and mask.value == core
    elif sys.platform == "linux":
        core = min(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {core})
        assert os.sched_getaffinity(0) == {core}
    else:
        raise RuntimeError("Unsupported CPU affinity")


def source(folder: Path) -> Path:
    (file,) = folder.glob("events.out.tfevents.*")
    assert file.is_file() and not file.is_symlink() and 0 < file.stat().st_size <= 65536
    return file


def observe(file: Path, expected: list[list[float]]) -> Record:
    """Use the official reader without its automatic migration of legacy scalar events."""
    from tensorboard.backend.event_processing import event_file_loader  # type: ignore[import-not-found]
    from tensorboard.compat.proto import event_pb2  # type: ignore[import-not-found]
    from tensorboard.summary.writer.record_writer import masked_crc32c  # type: ignore[import-not-found]
    from tensorboard.util import tensor_util  # type: ignore[import-not-found]

    data = file.read_bytes()
    offset = 0
    frames = []
    media = []
    scalars: list[tuple[int, int, int, float]] = []
    events = event_file_loader.LegacyEventFileLoader(str(file)).Load()
    for number, event in enumerate(events, 1):
        size, crc = struct.unpack_from("<QI", data, offset)
        end = offset + 16 + size
        raw = data[offset:end]
        payload = raw[12:-4]
        assert crc == masked_crc32c(raw[:8]) and len(raw) == size + 16
        assert struct.unpack("<I", raw[-4:])[0] == masked_crc32c(payload)
        assert event == event_pb2.Event.FromString(payload)
        frames.append(dict(frame=number, offset=offset, length=len(raw), sha256=sha(raw)))
        offset = end
        if number == 1:
            assert event.file_version == "brain.Event:2"
            continue
        (value,) = event.summary.value
        kind = value.WhichOneof("value")
        if kind in ("image", "histo"):
            assert event.step == STEPS[-1]
            media.append(kind)
            continue
        row, col = divmod(len(scalars), len(TAGS))
        name, _, _, encoding = TAGS[col]
        assert event.step == STEPS[row] and name == value.tag
        if kind == "simple_value":
            actual = value.simple_value
            assert encoding == "simple32"
        else:
            assert kind == "tensor" and value.metadata.plugin_data.plugin_name == "scalars"
            tensor = tensor_util.make_ndarray(value.tensor)
            assert (
                tensor.shape == ()
                and encoding == {"float32": "tensor32", "float64": "tensor64"}[str(tensor.dtype)]
            )
            actual = tensor.item()
        original = expected[row][col]
        rounded = struct.unpack("<f", struct.pack("<f", original))[0]
        assert actual == (original if encoding == "tensor64" else rounded)
        if row == len(STEPS) - 1 and name != TAGS[-1][0]:
            assert original != rounded
        scalars.append((number, event.step, col + 1, actual))
    assert offset == len(data) and media == ["image", "histo"]
    assert len(scalars) == len(TAGS) * len(STEPS)
    return dict(sha256=sha(data), frames=frames, scalars=scalars)


def fit() -> None:
    """Only executed inside the dedicated child. No LabMoor imports or user data."""
    sys.addaudithook(restrict_child)
    assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
    assert Path.home() == Path.cwd() and sys.prefix != sys.base_prefix
    one_cpu()
    import tensorboard  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]
    from torch.utils.tensorboard import SummaryWriter  # type: ignore[import-not-found]

    assert torch.__version__ == TORCH and tensorboard.__version__ == BOARD
    assert torch.version.cuda is None and torch.version.hip is None
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    assert torch.get_num_threads() == torch.get_num_interop_threads() == 1
    x = torch.randn(64, 3, dtype=torch.float64, generator=torch.Generator().manual_seed(83))
    y = (x[:, 0] - 0.75 * x[:, 1] + 0.5 * x[:, 2] > 0).long()
    assert len(y[:48].unique()) == len(y[48:].unique()) == 2
    initial: dict[int, Any] = {}
    runs = []
    loss = torch.nn.functional.cross_entropy
    for trial, (rate, seed) in enumerate(TRIALS):
        torch.manual_seed(seed)
        net = torch.nn.Linear(3, 2, dtype=torch.float64, device="cpu")
        start = torch.nn.utils.parameters_to_vector(net.parameters()).detach().clone()
        assert torch.equal(initial.setdefault(seed, start), start)
        optimizer = torch.optim.SGD(net.parameters(), lr=rate)
        directory = Path(f"trial-{trial}")
        expected = []
        with SummaryWriter(log_dir=str(directory)) as writer:
            for step in range(STEPS[-1] + 1):
                if step:
                    optimizer.zero_grad(set_to_none=True)
                    loss(net(x[:48]), y[:48]).backward()
                    optimizer.step()
                if step not in STEPS:
                    continue
                with torch.no_grad():
                    scores = net(x[48:])
                    values = [
                        loss(net(x[:48]), y[:48]).item(),
                        optimizer.param_groups[0]["lr"],
                        loss(scores, y[48:]).item(),
                        (scores.argmax(1) == y[48:]).double().mean().item(),
                    ]
                expected.append(values)
                for (name, _, _, encoding), value in zip(TAGS, values, strict=True):
                    writer.add_scalar(
                        name,
                        value,
                        global_step=step,
                        new_style=encoding != "simple32",
                        double_precision=encoding == "tensor64",
                    )
            writer.add_image("PRIVATE/image", x[:16, 0].sigmoid().reshape(1, 4, 4), STEPS[-1])
            writer.add_histogram("PRIVATE/histogram", net.weight.detach(), STEPS[-1], bins=4)
        assert not torch.equal(start, torch.nn.utils.parameters_to_vector(net.parameters()))
        runs.append(observe(source(directory), expected))
    print(canonical(runs).decode())


def train(case: Case, python: Path) -> list[Record]:
    case.stage = "training environment"
    assert not python.as_posix().startswith("//")
    python = python.absolute()
    assert python.is_file() and python.parent.resolve() != Path(sys.executable).parent.resolve()
    folder = case.folder / TRAINING
    folder.mkdir(mode=0o700)
    env = dict(case.env)
    for key in (
        "HOME",
        "USERPROFILE",
        "TEMP",
        "TMP",
        "TMPDIR",
        "APPDATA",
        "LOCALAPPDATA",
        "TORCH_HOME",
        "XDG_CACHE_HOME",
        "MPLCONFIGDIR",
    ):
        env[key] = str(folder)
    for key in (
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        env[key] = "1"
    env.update(CUDA_VISIBLE_DEVICES="", PATH=os.pathsep.join([str(python.parent), os.defpath]))
    case.stage = "offline CPU training and official event reader"
    entry = "import runpy,sys; runpy.run_path(sys.argv[1])['fit']()"
    child = subprocess.run(
        [python, "-I", "-B", "-X", "utf8", "-c", entry, Path(__file__).resolve()],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    )
    if child.returncode in (91, 92):
        case.stage = "network guard" if child.returncode == 91 else "process guard"
    assert child.returncode == 0 and 0 < len(child.stdout) < 32768
    runs: list[Record] = json.loads(child.stdout)
    assert len(runs) == len(TRIALS)
    return runs


def reference(data: bytes, observed: Record) -> tuple[Record, Record, dict[str, bytes]]:
    """Build the exact expected CLI output from official events and physical frame spans."""
    frames, points = observed["frames"], observed["scalars"]
    assert sha(data) == observed["sha256"]
    source_info = dict(size=len(data), sha256=sha(data), records=len(frames), tags=len(TAGS))
    tags, mapping = [], []
    for ordinal, (name, split, metric, _) in enumerate(TAGS, 1):
        seen = [number for number, _, tag, _ in points if tag == ordinal]
        identity = dict(tag=ordinal, sha256=sha(name.encode()))
        tags.append(
            dict(
                **identity,
                name=None if name.startswith("PRIVATE") else name,
                count=len(seen),
                first=seen[0],
                last=seen[-1],
            )
        )
        mapping.append(dict(**identity, split=split, metric=metric))
    ignored = dict(events=0, values=2)
    catalog: Record = dict(
        format="tensorboard-catalog-1", source=source_info, tags=tags, ignored=ignored
    )
    catalog["digest"] = sha(canonical(catalog))

    rows: dict[tuple[int, str], Record] = {}
    fields: dict[tuple[int, str], Record] = {}
    origins = []
    for number, step, tag, value in points:
        _, split, metric, encoding = TAGS[tag - 1]
        key = step, split
        row = rows.setdefault(key, dict(segment=0, step=step, split=split))
        assert metric not in row
        row[metric] = value
        fields.setdefault(key, {})[metric] = [
            dict(frame=number, index=1, tag=tag, encoding=encoding)
        ]
        origins.append(frames[number - 1])
    lines = []
    output = bytearray()
    for i, (key, row) in enumerate(rows.items(), 1):
        raw = canonical(row) + b"\n"
        lines.append(dict(line=i, sha256=sha(raw), fields=fields[key]))
        output.extend(raw)
    n = len(STEPS)
    groups = [
        dict(segment=0, split="train", rows=n, counts=dict(loss=n, lr=n)),
        dict(segment=0, split="val", rows=n, counts=dict(loss=n, accuracy=n)),
    ]
    raw = bytes(output)
    review: Record = dict(
        format="tensorboard-scalars-1",
        source=source_info,
        mapping=dict(tags=mapping, omit_zero_lr=False),
        ignored=dict(**ignored, unmapped=0, zero_lr=0),
        restart_at=[],
        merged=len(points) - len(rows),
        duplicates=0,
        groups=groups,
        output=dict(file="measurements.jsonl", size=len(raw), sha256=sha(raw), rows=len(rows)),
    )
    proof = canonical(dict(review, lines=lines, source_frames=origins))
    review["provenance"] = dict(file="provenance.json", size=len(proof), sha256=sha(proof))
    review["digest"] = sha(canonical(review))
    return catalog, review, {"measurements.jsonl": raw, "provenance.json": proof}


def project(case: Case, index: int, observed: Record) -> list[float]:
    file = source(case.folder / TRAINING / f"trial-{index}")
    output = case.folder / f"private-copy {index} 数值 & 来源"
    case.stage = "reference projection"
    data = file.read_bytes()
    catalog, review, files = reference(data, observed)
    command = ["tensorboard-convert", "--file", str(file)]
    assert case.call(*command, "--catalog")["catalog"] == catalog
    if index == 0:
        default = case.call(*command)["preview"]
        assert default["ignored"]["unmapped"] == len(STEPS)
        assert default["mapping"]["tags"] == review["mapping"]["tags"][:-1]
    for tag, (_, split, metric, _) in enumerate(TAGS, 1):
        command.extend(["--map", f"{tag}:{split}:{metric}"])
    preview = case.call(*command)["preview"]
    assert canonical(preview) == canonical(review) and not output.exists()
    if index == 0:
        case.call(
            *command, "--out", output, "--accept", default["digest"], error="TENSORBOARD_CHANGED"
        )
        assert not output.exists()
    accepted = ["--accept", review["digest"]]
    saved = case.call(*command, "--out", output, *accepted)
    assert saved["written"] is True and saved["preview"] == review
    case.stage = "output bytes and provenance"
    assert {p.name for p in output.iterdir()} == set(files)
    for name, raw in files.items():
        assert (output / name).read_bytes() == raw
    rows = [json.loads(line) for line in (output / "measurements.jsonl").read_bytes().splitlines()]
    losses = [row["loss"] for row in rows if row["split"] == "val"]
    assert [row["step"] for row in rows if row["split"] == "val"] == list(STEPS)
    verified = case.call(*command, "--verify", output, *accepted)
    assert verified["verified"] is True and verified["preview"] == review
    assert file.read_bytes() == data and not case.home.exists()
    if index == 0:
        damaged = case.folder / "private-input damaged"
        for pos in (8, -1):
            bad = bytearray(data)
            bad[pos] ^= 1
            damaged.write_bytes(bad)
            case.call(
                "tensorboard-convert", "--file", damaged, "--catalog", error="TENSORBOARD_CRC"
            )
    return losses


def exercise(case: Case, python: Path) -> Record:
    start = time.monotonic()
    runs = train(case, python)
    training = time.monotonic() - start
    trials = {}
    for index, trial in enumerate(TRIALS):
        assert time.monotonic() - start < 120
        trials[trial] = project(case, index, runs[index])
    case.stage = "paired validation loss"
    first, second = [[trials[rate, s] for s in SEEDS] for rate in RATES]
    assert len({row[0] for row in first}) == len(SEEDS)
    deltas = []
    for a, b in zip(first, second, strict=True):
        assert a[0] == b[0] and a[-1] != b[-1] and a[-1] < a[0] and b[-1] < b[0]
        deltas.append(b[-1] - a[-1])
    assert not case.home.exists() and time.monotonic() - start < 120
    return dict(
        torch=TORCH,
        tensorboard=BOARD,
        training_seconds=round(training, 3),
        seconds=round(time.monotonic() - start, 3),
        cpu_limit=1,
        torch_threads=1,
        rates=RATES,
        seeds=SEEDS,
        steps=STEPS,
        verified=len(runs),
        frames=sum(len(r["frames"]) for r in runs),
        scalars=sum(len(r["scalars"]) for r in runs),
        ignored_media=len(runs) * 2,
        rows=len(TRIALS) * len(STEPS) * 2,
        validation_step=STEPS[-1],
        validation_loss_means=[
            statistics.fmean(row[-1] for row in group) for group in (first, second)
        ],
        paired_mean_delta=statistics.fmean(deltas),
        crc_rejections=2,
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
        common = runpy.run_path(str(Path(__file__).with_name("check-controller-series.py")))
        entry = common["app"](args.require_wheel)
        with common["disposable"]("lm-events-cpu-") as folder:
            case = common["Check"](entry, folder)
            report = exercise(case, args.training_python)
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"PyTorch event check failed during {stage}") from None
    print(json.dumps(dict(edition="source" if args.source else "wheel", **report)))


if __name__ == "__main__":
    main()
