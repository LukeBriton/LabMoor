"""Single-process Linux working directory check. No process discovery or raw path output."""

from __future__ import annotations

import json
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def directory(path: Path, owner: int) -> tuple[int, int]:
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != owner:
        raise PermissionError
    return info.st_dev, info.st_ino


def snapshot(proc: Path, owner: int) -> tuple[tuple[int, int], int, Path, tuple[int, int]]:
    identity = directory(proc, owner)
    with (proc / "stat").open("rb") as f:
        raw = f.read(4096)
    head, sep, tail = raw.rpartition(b") ")
    if len(raw) == 4096 or not sep or not head.startswith(proc.name.encode() + b" ("):
        raise ValueError
    # Field 22 follows the parenthesized task name, which itself may contain spaces or ')'.
    started = int(tail.split()[19])
    cwd = proc / "cwd"
    current = Path(os.readlink(cwd))
    if not current.is_absolute() or str(current).endswith(" (deleted)"):
        raise ValueError
    return identity, started, current, directory(cwd, owner)


def inspect(pid: int, root: Path, *, authorized: bool = False) -> dict[str, Any]:
    """The caller must independently establish consent for this PID and directory."""
    result: dict[str, Any] = dict(
        relation="UNAVAILABLE",
        depth=None,
        observed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    if not sys.platform.startswith("linux"):
        return dict(result, relation="UNSUPPORTED")
    if authorized is not True or type(pid) is not int or not 0 < pid <= 2**31 - 1:
        return result
    try:
        uid = os.getuid()
        if (
            uid == 0
            or uid != os.geteuid()
            or not root.is_absolute()
            or root.resolve(strict=True) != root
        ):
            return result
        expected = directory(root, uid)
        proc = Path("/proc") / str(pid)
        first = snapshot(proc, uid)
        current = first[2]
        if current.is_relative_to(root):
            if current.resolve(strict=True) != current or directory(current, uid) != first[3]:
                return result
            depth = len(current.relative_to(root).parts)
            relation = "DESCENDANT" if depth else "ROOT"
        else:
            relation = "OUTSIDE"
            depth = None
        if (
            snapshot(proc, uid) != first
            or directory(root, uid) != expected
            or root.resolve(strict=True) != root
        ):
            return result
        return dict(result, relation=relation, depth=depth)
    except (IndexError, OSError, ValueError, RuntimeError, OverflowError):
        return result


def self_check() -> bool:
    """An approved Runner check can only target this script's own process."""
    observed = inspect(os.getpid(), Path(__file__).absolute().parent, authorized=True)
    ok = bool(observed["relation"] == "ROOT")
    report = dict(step=1, total=1, completed=int(ok), cwd_match=ok)
    line = json.dumps(report, sort_keys=True, separators=(",", ":"))
    with (Path(os.environ["LABMOOR_OUTPUT_DIR"]) / "metrics.json").open("x", encoding="utf-8") as f:
        f.write(line)
    print(line, flush=True)
    return ok


def main(args: list[str]) -> int:
    if args == ["--self-check"]:
        try:
            return 0 if self_check() else 3
        except (KeyError, OSError, ValueError):
            return 3
    if (
        len(args) != 5
        or args[:2] != ["--authorized", "--pid"]
        or args[3] != "--root"
        or not args[2].isascii()
        or not args[2].isdecimal()
        or len(args[2]) > 10
    ):
        print("Usage: --authorized --pid PID --root ABSOLUTE_DIRECTORY", file=sys.stderr)
        return 2
    result = inspect(int(args[2]), Path(args[4]), authorized=True)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["relation"] in ("ROOT", "DESCENDANT", "OUTSIDE") else 3


if __name__ == "__main__":
    if status := main(sys.argv[1:]):
        raise SystemExit(status)
