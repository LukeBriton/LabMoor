"""Operator-only local conversion. Never contact a controller or auto-import files."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from ..private import Problem, Record, local_file, require
from ..snapshot import policy
from . import identity, trainer_history


class _Once(argparse.Action):
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest) is not None:
            raise argparse.ArgumentError(self, "specify only once")
        setattr(namespace, self.dest, values)


def setup(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--file", action=_Once, type=Path, required=True, help="local trainer_state.json"
    )
    parser.add_argument(
        "--restart-at",
        action="append",
        type=int,
        default=[],
        metavar="N",
        help="start a segment at log_history record N (1-based, repeatable)",
    )
    parser.add_argument("--out", action=_Once, type=Path, help="new directory in a private folder")
    parser.add_argument("--accept", action=_Once, help="reviewed preview.digest, requires --out")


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


def _read(source: Path) -> bytes:
    require(policy.plain(source).st_size <= trainer_history.MAX_SOURCE, "TRAINER_LIMIT")
    return policy.stable(source, trainer_history.MAX_SOURCE)


def _publish(target: Path, files: dict[str, bytes]) -> None:
    require(not target.is_relative_to(Path(sys.prefix)), "UNSAFE_PATH", 3)
    identity.private(target.parent, directory=True)
    # Exclusive mkdir also protects existing empty directories on POSIX. Publish JSONL last.
    target.mkdir(mode=0o700)
    identity.private(target, directory=True)
    for name in (trainer_history.INDEX, trainer_history.OUTPUT):
        path = target / name
        data = files[name]
        require(not os.path.lexists(path), "OUTPUT_EXISTS", 3)
        policy.publish(path, data)
        require(policy.stable(path, len(data)) == data, "TRAINER_WRITE", 5)
    policy.durable(target.parent)


def run(ns: argparse.Namespace) -> Record:
    require((ns.out is None) == (ns.accept is None), "INVALID_REQUEST")
    try:
        source = _path(ns.file)
        data = _read(source)
        preview, files = trainer_history.convert(data, ns.restart_at)
        if ns.accept is None:
            return dict(preview=preview)
        require(ns.accept == preview["digest"], "TRAINER_CHANGED", 3)
        target = _path(ns.out)
        require(_read(source) == data, "INPUT_CHANGED", 3)
        _publish(target, files)
        return dict(preview=preview, written=True)
    except FileExistsError:
        error = Problem("OUTPUT_EXISTS", 3)
    except (OSError, ValueError):
        error = Problem("LOCAL_IO", 5)
    # Do not retain an OS exception containing the selected private path.
    raise error
