"""Private numeric conversion files shared by the operator-only offline adapters."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ..private import Record, local_file, require
from ..snapshot import policy
from . import identity


@dataclass(frozen=True)
class Files:
    prefix: str
    limit: int
    index: str
    output: str
    index_field: str = "provenance"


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


def source_path(selected: Path) -> Path:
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


def read(source: Path, spec: Files) -> bytes:
    require(policy.plain(source).st_size <= spec.limit, f"{spec.prefix}_LIMIT")
    return policy.stable(source, spec.limit)


def destination(selected: Path) -> Path:
    target = source_path(selected)
    require(not target.is_relative_to(Path(sys.prefix)), "UNSAFE_PATH", 3)
    identity.private(target.parent, directory=True)
    return target


def publish(target: Path, files: dict[str, bytes], spec: Files) -> None:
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


def verify(target: Path, preview: Record, files: dict[str, bytes], spec: Files) -> None:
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
    for field, name in ((spec.index_field, spec.index), ("output", spec.output)):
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
