"""Operator-only local conversion. Never contact a controller or auto-import files."""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ..private import Problem, Record, local_file, require
from ..snapshot import policy
from . import identity, trainer_history


@dataclass(frozen=True)
class _Files:
    prefix: str
    limit: int
    index: str
    output: str


_TRAINER = _Files(
    "TRAINER", trainer_history.MAX_SOURCE, trainer_history.INDEX, trainer_history.OUTPUT
)


class _Once(argparse.Action):
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest) is not self.default:
            raise argparse.ArgumentError(self, "specify only once")
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


CONVERTERS = ("trainer-convert", "lightning-convert", "tensorboard-convert")


def setup(parser: argparse.ArgumentParser, operation: str = "trainer-convert") -> None:
    parser.set_defaults(operation=operation)
    if operation == "tensorboard-convert":
        source = "closed, uncompressed TensorBoard event file"
        restart = "TFRecord frame N (header is frame 1, repeatable)"
        parser.description = (
            "List scalar tags or preview one local event file without importing it. "
            "Review the preview digest before writing or checking both files."
        )
        parser.add_argument(
            "--catalog",
            action=_Once,
            nargs=0,
            default=False,
            const=True,
            help="only list scalar tag numbers and hashes, without conversion options",
        )
    elif operation == "lightning-convert":
        source = "metrics.csv"
        restart = "physical CSV line N (header is line 1, repeatable)"
        parser.description = (
            "Preview a local Lightning CSV without importing it. "
            "Review the digest before writing or checking both files."
        )
    else:
        source = "trainer_state.json"
        restart = "log_history record N (1-based, repeatable)"
    parser.add_argument("--file", action=_Once, type=Path, required=True, help=f"local {source}")
    if operation != "trainer-convert":
        keys = "scalar tag numbers" if operation == "tensorboard-convert" else "columns"
        parser.add_argument(
            "--map",
            dest="mappings",
            action="append",
            metavar="N:SPLIT:METRIC",
            help=f"replace defaults with the given 1-based {keys}, e.g. 3:val:loss (repeatable)",
        )
    parser.add_argument(
        "--restart-at",
        action="append",
        type=int,
        default=[],
        metavar="N",
        help=f"start a segment at {restart}",
    )
    parser.add_argument(
        "--omit-zero-lr",
        action=_Once,
        nargs=0,
        default=False,
        const=True,
        help="omit and count only exact zero learning rates",
    )
    destination = parser.add_mutually_exclusive_group()
    destination.add_argument("--out", action=_Once, type=Path, help="new private directory")
    destination.add_argument(
        "--verify", action=_Once, type=Path, metavar="DIR", help="check both files read-only"
    )
    parser.add_argument(
        "--accept", action=_Once, help="reviewed preview.digest for --out or --verify"
    )


def _windows(path: Path) -> None:
    if sys.platform == "win32":
        import ctypes

        require(re.fullmatch("[A-Za-z]:", path.drive), "NONLOCAL_PATH")
        for part in path.parts[1:]:
            stem = part.split(".")[0].rstrip()
            require(
                ":" not in part
                and part == part.rstrip(". ")
                and stem.upper() not in ("CONIN$", "CONOUT$")
                and not policy.RESERVED.fullmatch(stem),
                "UNSAFE_PATH",
                3,
            )
        drive = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetDriveTypeW
        drive.argtypes = [ctypes.c_wchar_p]
        drive.restype = ctypes.c_uint
        require(drive(path.anchor) in (2, 3, 6), "NONLOCAL_PATH")  # Removable, fixed, RAM.


def _path(selected: Path) -> Path:
    local_file(selected)
    require(
        selected.name and ".." not in selected.parts and not (selected.drive and not selected.root),
        "UNSAFE_PATH",
        3,
    )
    path = local_file(selected.absolute())
    _windows(path)
    policy.tree(path.parent)
    for parent in path.parents:
        require(
            not os.path.lexists(parent / "controller.json")
            and not os.path.lexists(parent / "controller.local.json"),
            "UNSAFE_PATH",
            3,
        )
        execution = parent / "execution"
        if os.path.lexists(execution):
            policy.plain(execution, directory=True)
            require(not os.path.lexists(execution / "ledger.sqlite3"), "UNSAFE_PATH", 3)
    return path


def _read(source: Path, spec: _Files) -> bytes:
    require(policy.plain(source).st_size <= spec.limit, f"{spec.prefix}_LIMIT")
    return policy.stable(source, spec.limit)


def _destination(selected: Path) -> Path:
    target = _path(selected)
    require(not target.is_relative_to(Path(sys.prefix)), "UNSAFE_PATH", 3)
    identity.private(target.parent, directory=True)
    return target


def _publish(target: Path, files: dict[str, bytes], spec: _Files) -> None:
    # Exclusive mkdir also protects existing empty directories on POSIX. Publish JSONL last.
    target.mkdir(mode=0o700)
    identity.private(target, directory=True)
    for name in (spec.index, spec.output):
        path = target / name
        data = files[name]
        require(not os.path.lexists(path), "OUTPUT_EXISTS", 3)
        policy.publish(path, data)
        require(policy.stable(path, len(data)) == data, f"{spec.prefix}_WRITE", 5)
    policy.durable(target.parent)


def _verify(target: Path, preview: Record, files: dict[str, bytes], spec: _Files) -> None:
    """Trust only the regenerated pair. Never follow paths or instructions from disk."""
    identity.private(target, directory=True)
    error = f"{spec.prefix}_VERIFY"
    before = {target: policy.identity(policy.plain(target, directory=True))}
    missing = set(files)
    with os.scandir(target) as entries:
        for entry in entries:
            require(entry.name in missing, error, 5)
            missing.remove(entry.name)
    require(not missing, error, 5)
    for field, name in (("provenance", spec.index), ("output", spec.output)):
        path = target / name
        identity.private(path)
        expected = files[name]
        info = policy.plain(path)
        before[path] = policy.identity(info)
        require(info.st_size == len(expected), error, 5)
        actual = policy.stable(path, len(expected))
        require(
            actual == expected and policy.hash_bytes(actual) == preview[field]["sha256"],
            error,
            5,
        )
    # Detect a replacement of the first file while the second one was being read.
    for path, original in before.items():
        current = policy.plain(path, directory=path == target)
        require(policy.identity(current) == original, error, 5)


def run(ns: argparse.Namespace) -> Record:
    require(ns.out is None or ns.verify is None, "INVALID_REQUEST")
    require((ns.out is None and ns.verify is None) == (ns.accept is None), "INVALID_REQUEST")
    if ns.operation == "tensorboard-convert":
        if ns.catalog:
            require(
                ns.mappings is None
                and not ns.restart_at
                and not ns.omit_zero_lr
                and ns.accept is None,
                "INVALID_REQUEST",
            )
        from . import tensorboard_events

        spec = _Files(
            "TENSORBOARD",
            tensorboard_events.MAX_SOURCE,
            tensorboard_events.INDEX,
            tensorboard_events.OUTPUT,
        )
        mapped = tensorboard_events.convert
    elif ns.operation == "lightning-convert":
        from . import lightning_csv

        spec = _Files(
            "LIGHTNING", lightning_csv.MAX_SOURCE, lightning_csv.INDEX, lightning_csv.OUTPUT
        )
        mapped = lightning_csv.convert
    else:
        require(ns.operation == "trainer-convert", "INVALID_REQUEST")
        spec = _TRAINER
        mapped = None
    try:
        source = _path(ns.file)
        data = _read(source, spec)
        if ns.operation == "tensorboard-convert" and ns.catalog:
            return dict(catalog=tensorboard_events.catalog(data))
        if mapped is not None:
            preview, files = mapped(
                data, ns.restart_at, mappings=ns.mappings, omit_zero_lr=ns.omit_zero_lr
            )
        else:
            preview, files = trainer_history.convert(
                data, ns.restart_at, omit_zero_lr=ns.omit_zero_lr
            )
        if ns.accept is None:
            return dict(preview=preview)
        require(ns.accept == preview["digest"], f"{spec.prefix}_CHANGED", 3)
        if ns.verify is not None:
            _verify(_destination(ns.verify), preview, files, spec)
            require(_read(source, spec) == data, "INPUT_CHANGED", 3)
            return dict(preview=preview, verified=True)
        target = _destination(ns.out)
        require(_read(source, spec) == data, "INPUT_CHANGED", 3)
        _publish(target, files, spec)
        return dict(preview=preview, written=True)
    except FileExistsError:
        error = Problem("OUTPUT_EXISTS", 3)
    except (OSError, ValueError):
        error = Problem("LOCAL_IO", 5)
    # Do not retain an OS exception containing the selected private path.
    raise error
