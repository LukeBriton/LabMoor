"""Fixed Linux inspection program, sent verbatim to isolated system Python."""

from __future__ import annotations

import csv
import json
import os
import re
import selectors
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


OPS = {
    "devices": (
        "/usr/bin/nvidia-smi",
        "--query-gpu=uuid,name,memory.total,memory.free,utilization.gpu,driver_version",
        "--format=csv,noheader,nounits",
    ),
    "capability": ("/usr/bin/nvidia-smi", "-q", "-d", "MEMORY"),
    "compiler": ("/usr/bin/nvcc", "--version"),
}
SMI_ERRORS = {
    2: "SMI_UNSUPPORTED_QUERY",
    3: "SMI_UNSUPPORTED_QUERY",
    4: "SMI_PERMISSION_DENIED",
    9: "SMI_DRIVER_UNAVAILABLE",
    12: "SMI_NVML_UNAVAILABLE",
    13: "SMI_UNSUPPORTED_QUERY",
}
VERSION = r"[0-9]{1,5}(?:\.[0-9]{1,6}){1,3}"
UUID = r"GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def capture(cmd: tuple[str, ...], deadline: float) -> tuple[int, bytes, bytes, bool]:
    # Separate caps. Never accumulate an unbounded pipe while waiting for exit.
    with subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
    ) as proc:
        assert proc.stdout and proc.stderr
        out, err = bytearray(), bytearray()
        try:
            with selectors.DefaultSelector() as poll:
                poll.register(proc.stdout, selectors.EVENT_READ, (out, 32768))
                poll.register(proc.stderr, selectors.EVENT_READ, (err, 4096))
                while poll.get_map():
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise subprocess.TimeoutExpired(cmd, 2)
                    for key, _ in poll.select(left):
                        buf, limit = key.data
                        block = os.read(key.fd, min(4096, limit + 1 - len(buf)))
                        if not block:
                            poll.unregister(key.fd)
                        buf.extend(block)
                        if len(buf) > limit:
                            return -1, b"", b"", True
            rc = proc.wait(timeout=max(0, deadline - time.monotonic()))
            return rc, bytes(out), bytes(err), False
        finally:
            if proc.poll() is None:
                proc.kill()


def tool(op: str) -> tuple[dict[str, Any], str]:
    start = time.monotonic()
    report: dict[str, Any] = dict(
        operation=op, available=True, exit=None, duration_ms=0, category="OK", nvml=None
    )
    text = ""
    try:
        rc, out, err, overflow = capture(OPS[op], start + 2)
        if overflow:
            report["category"] = "OUTPUT_LIMIT"
        else:
            report["exit"] = rc
            if rc != 0:
                report["category"] = "UNKNOWN_FAILURE"
                if op != "compiler":
                    report["category"] = SMI_ERRORS.get(rc, "UNKNOWN_FAILURE")
                    diagnostic = (out + b"\n" + err).decode("ascii", "replace")
                    if rc == 18 and re.search(
                        r"(?im)^Failed to initialize NVML: Driver/library version mismatch\s*$",
                        diagnostic,
                    ):
                        report["category"] = "NVIDIA_DRIVER_LIBRARY_MISMATCH"
                        lib = re.search(
                            r"(?m)^NVML library version: (" + VERSION + r")\s*$", diagnostic
                        )
                        report["nvml"] = lib[1] if lib else None
            else:
                text = out.decode("ascii")
    except FileNotFoundError:
        report.update(available=False, category="NOT_FOUND")
    except PermissionError:
        report.update(available=False, category="NOT_EXECUTABLE")
    except subprocess.TimeoutExpired:
        report["category"] = "TIMEOUT"
    except UnicodeError:
        report["category"] = "INVALID_OUTPUT"
    except OSError:
        report.update(available=None, category="UNKNOWN_FAILURE")
    report["duration_ms"] = int((time.monotonic() - start) * 1000)
    return report, text


def number(value: str, limit: int) -> int | None:
    if value in ("", "N/A", "[N/A]", "[Not Supported]", "Not Supported"):
        return None
    if not re.fullmatch(r"[0-9]{1,10}", value) or int(value) > limit:
        raise ValueError
    return int(value)


def devices(text: str) -> list[dict[str, Any]]:
    if text.strip() == "No devices were found":
        return []
    cards: list[dict[str, Any]] = []
    seen = set()
    for row in csv.reader(text.splitlines(), skipinitialspace=True, strict=True):
        uuid, name, total, free, util, driver = (s.strip() for s in row)
        if (
            len(cards) >= 32
            or not re.fullmatch(UUID, uuid)
            or uuid.lower() in seen
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 ._()+-]{0,79}", name)
        ):
            raise ValueError
        seen.add(uuid.lower())
        size, available = number(total, 2**32), number(free, 2**32)
        if size is not None and available is not None and available > size:
            raise ValueError
        if driver not in ("", "N/A", "[N/A]", "[Not Supported]") and not re.fullmatch(
            VERSION, driver
        ):
            raise ValueError
        cards.append(
            dict(
                uuid=uuid,
                model=name,
                total_mib=size,
                free_mib=available,
                utilization=number(util, 100),
                driver=driver if re.fullmatch(VERSION, driver) else None,
            )
        )
    if not cards:
        raise ValueError
    return cards


def graphics(result: dict[str, Any], details: bool) -> None:
    query, rows = tool("devices")
    reports = [query]
    result.update(version=2, gpus=None, driver_cuda=None, toolkit=None, tools=reports)
    if query["category"] == "OK":
        try:
            result["gpus"] = devices(rows)
            if not result["gpus"]:
                query["category"] = "SMI_NO_DEVICES"
        except (ValueError, csv.Error):
            query["category"] = "INVALID_OUTPUT"
    if result["gpus"]:
        cap, info = tool("capability")
        reports.append(cap)
        match = re.search(r"(?m)^\s*CUDA (?:UMD )?Version\s*:\s*([0-9]{1,4}\.[0-9]{1,4})\s*$", info)
        if match:
            result["driver_cuda"] = match[1]
        elif cap["category"] == "OK":
            cap["category"] = "INVALID_OUTPUT"
    try:
        tk = json.loads(metadata("/usr/local", "cuda/version.json"))["cuda"]["version"]
        if isinstance(tk, str) and re.fullmatch(VERSION, tk):
            result["toolkit"] = tk
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    if details:
        line = metadata("/proc", "driver/nvidia/version")
        module = re.search(
            r"(?m)^NVRM version: NVIDIA [^\r\n]{0,100}?Module\s+(" + VERSION + r")\s", line
        )
        result.update(kernel_driver=module[1] if module else None, nvcc=None, nvcc_release=None)
        compiler, banner = tool("compiler")
        reports.append(compiler)
        release = re.search(
            r"(?m)^Cuda compilation tools, release ([0-9]{1,4}\.[0-9]{1,4}), V("
            + VERSION
            + r")\s*$",
            banner,
        )
        if release:
            result.update(nvcc=release[2], nvcc_release=release[1])
        elif compiler["category"] == "OK":
            compiler["category"] = "INVALID_OUTPUT"


def inspect(request: dict[str, Any]) -> dict[str, Any]:
    system = getattr(os, "uname")()
    result: dict[str, Any] = {"version": 1, "os": system.sysname, "arch": system.machine}
    if request["system"]:
        ram = re.search(r"MemTotal:\s+(\d+) kB", metadata("/proc", "meminfo"))
        result.update(cpu=os.cpu_count(), memory_mib=int(ram[1]) // 1024 if ram else None)
    if request["gpu"]:
        graphics(result, request.get("gpu_details", False))
    result["environments"] = [environment(os.path.expanduser("~"), p) for p in request["envs"]]
    return result


if __name__ == "__main__":
    getattr(signal, "alarm")(12)
    print(json.dumps(inspect(json.loads(sys.stdin.buffer.read(4096))), allow_nan=False))
