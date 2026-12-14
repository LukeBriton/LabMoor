"""Fixed Linux inspection program, sent verbatim to isolated system Python."""

from __future__ import annotations

import csv
import json
import os
import re
import select
import signal
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from typing import Any, Iterator


@contextmanager
def directory(base: str, relative: str) -> Iterator[int]:
    # Resolve each component relative to a pinned parent without following links.
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY") | getattr(os, "O_NOFOLLOW")
    fd = os.open(base, flags)
    try:
        for part in relative.split("/") if relative else ():
            if part in ("", ".", ".."):
                raise OSError
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def metadata(base: str, relative: str) -> str:
    parent, _, name = relative.rpartition("/")
    try:
        with directory(base, parent) as fd:
            handle = os.open(
                name, os.O_RDONLY | getattr(os, "O_NOFOLLOW") | getattr(os, "O_NONBLOCK"), dir_fd=fd
            )
            try:
                info = os.fstat(handle)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return ""
                return os.read(handle, 65536).decode("utf-8", "replace")
            finally:
                os.close(handle)
    except OSError:
        return ""


def conda_marker(home: str, folder: str) -> bool:
    try:
        with directory(home, folder + "/conda-meta") as fd:
            info = os.stat("history", dir_fd=fd, follow_symlinks=False)
            return stat.S_ISREG(info.st_mode)
    except OSError:
        return False


def package_names(home: str, relative: str) -> Iterator[str]:
    try:
        with directory(home, relative) as fd, os.scandir(fd) as entries:
            for i, entry in enumerate(entries):
                if i >= 2048:
                    break
                if entry.name.endswith(".dist-info") and entry.is_dir(follow_symlinks=False):
                    yield entry.name
    except OSError:
        return


def environment(home: str, folder: str) -> dict[str, Any]:
    cfg = metadata(home, folder + "/pyvenv.cfg")
    kind = "venv" if cfg else "conda" if conda_marker(home, folder) else None
    result: dict[str, Any] = {
        "kind": kind,
        "python": None,
        "torch": None,
        "torch_cuda": None,
        "cuda_runtime": None,
    }
    if not kind:
        return result
    version = re.search(r"(?m)^version\s*=\s*(\d+\.\d+\.\d+)", cfg)
    if version:
        result["python"] = version[1]
    # Only versioned package metadata, never package imports or activation.
    versions = []
    for minor in range(6, 16):
        rel = folder + f"/lib/python3.{minor}/site-packages"
        for name in package_names(home, rel):
            match = re.fullmatch(
                r"(torch|nvidia_cuda_runtime_cu[0-9]+)-([0-9.]+(?:\+cu[0-9]+)?)\.dist-info",
                name,
            )
            if match:
                versions.append((minor, match[1], match[2]))
    if len({v[0] for v in versions}) == 1 and len({v[1] for v in versions}) == len(versions):
        for minor, pkg, value in versions:
            result["python"] = result["python"] or f"3.{minor}"
            if pkg == "torch":
                result["torch"] = value
                result["torch_cuda"] = value.partition("+cu")[2] or None
            else:
                result["cuda_runtime"] = value
    return result


def smi(*args: str) -> str:
    try:
        with subprocess.Popen(
            ["/usr/bin/nvidia-smi", *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        ) as proc:
            try:
                assert proc.stdout
                deadline = time.monotonic() + 2
                data = bytearray()
                while len(data) <= 32768:
                    left = deadline - time.monotonic()
                    if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
                        return ""
                    chunk = os.read(proc.stdout.fileno(), 4096)
                    if not chunk:
                        return "" if proc.wait(timeout=left) else data.decode("ascii")
                    data.extend(chunk)
                return ""
            finally:
                if proc.poll() is None:
                    proc.kill()
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return ""


def number(value: str) -> int | None:
    return int(value) if value.isdecimal() and len(value) <= 12 else None


def inspect(request: dict[str, Any]) -> dict[str, Any]:
    system = getattr(os, "uname")()
    result: dict[str, Any] = {"version": 1, "os": system.sysname, "arch": system.machine}
    if request["system"]:
        ram = re.search(r"MemTotal:\s+(\d+) kB", metadata("/proc", "meminfo"))
        result.update(cpu=os.cpu_count(), memory_mib=int(ram[1]) // 1024 if ram else None)
    if request["gpu"]:
        rows = smi(
            "--query-gpu=uuid,name,memory.total,memory.free,utilization.gpu,driver_version",
            "--format=csv,noheader,nounits",
        )
        cards = []
        for row in csv.reader(rows.splitlines(), skipinitialspace=True):
            uuid, name, total, free, util, driver = row
            cards.append(
                dict(
                    uuid=uuid,
                    model=name,
                    total_mib=number(total),
                    free_mib=number(free),
                    utilization=number(util),
                    driver=driver,
                )
            )
        info = smi("-q", "-d", "MEMORY") if cards else ""
        cuda = re.search(r"CUDA (?:UMD )?Version\s*:\s*(\d+\.\d+)", info)
        toolkit = metadata("/usr/local", "cuda/version.json")
        try:
            tk = json.loads(toolkit)["cuda"]["version"]
        except (ValueError, KeyError, TypeError, RecursionError):
            tk = None
        result.update(gpus=cards or None, driver_cuda=cuda[1] if cuda else None, toolkit=tk)
    result["environments"] = [environment(os.path.expanduser("~"), p) for p in request["envs"]]
    return result


if __name__ == "__main__":
    getattr(signal, "alarm")(12)
    print(json.dumps(inspect(json.loads(sys.stdin.buffer.read(4096))), allow_nan=False))
