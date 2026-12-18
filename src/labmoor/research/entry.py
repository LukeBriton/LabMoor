"""Audited Python 3.8+ child. No LabMoor installation inside the selected prefix."""

from __future__ import annotations

import ctypes
import hashlib
import importlib
import json
import os
import re
import runpy
import stat
import sys
import uuid
from typing import Any


def ensure(condition: object) -> None:
    if not condition:
        raise ValueError("STARTUP_MISMATCH")


def version(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9.+_-]{1,60}", value):
        return str(value)
    return None


def cuda() -> dict[str, Any]:
    """Query the actual current CUDA context after a synchronized CUDA kernel."""
    torch = importlib.import_module("torch")
    ensure(torch.cuda.is_available() and torch.cuda.device_count() == 1)
    torch.cuda.set_device(0)
    left = torch.tensor([1, 2], dtype=torch.int32, device="cuda:0")
    right = torch.tensor([3, 4], dtype=torch.int32, device="cuda:0")
    output = left + right
    torch.cuda.synchronize()
    ensure(output.is_cuda and output.device.index == 0)
    values = output.cpu().tolist()
    ensure(values == [4, 6])
    driver = ctypes.CDLL("libcuda.so.1")
    device = ctypes.c_int()
    actual = (ctypes.c_ubyte * 16)()
    number = ctypes.c_int()
    ensure(driver.cuCtxGetDevice(ctypes.byref(device)) == 0)
    ensure(driver.cuDeviceGetUuid(ctypes.byref(actual), device) == 0)
    ensure(driver.cuDriverGetVersion(ctypes.byref(number)) == 0)
    physical = "gpu-" + str(uuid.UUID(bytes=bytes(actual)))
    ensure(physical == os.environ["CUDA_VISIBLE_DEVICES"].lower())
    props = torch.cuda.get_device_properties(0)
    return dict(
        uuid=physical,
        count=1,
        integer_result=values,
        torch=version(torch.__version__),
        cuda=version(torch.version.cuda),
        driver_api=number.value,
        total_mib=int(props.total_memory) // 1024**2,
    )


def sources(spec: dict[str, Any]) -> None:
    for entry in spec["manifest"]["files"]:
        name = entry["path"]
        ensure(os.path.realpath(name) == os.path.join(os.getcwd(), name))
        fd = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW") | getattr(os, "O_NONBLOCK"))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            ensure(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and info.st_size == entry["bytes"]
                and not info.st_mode & 0o077
            )
            data = stream.read(entry["bytes"] + 1)
        ensure(len(data) == entry["bytes"] and hashlib.sha256(data).hexdigest() == entry["sha256"])


def main() -> None:
    channel = int(sys.argv[1])
    config = json.loads(sys.stdin.buffer.readline(65536))
    spec = config["inputs"]
    ensure(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    ensure(os.path.samefile("/proc/self/exe", config["executable"]))
    if config["site"]:
        ensure(os.path.realpath(sys.prefix) == config["prefix"])
        ensure(os.path.realpath(config["site"]) == config["site"])
        ensure("python%d.%d" % sys.version_info[:2] == config["python"])
        sys.path.append(config["site"])
    else:
        ensure(not spec["imports"] and not config["gpu"])
    versions = []
    for name in spec["imports"]:
        module = importlib.import_module(name)
        versions.append(dict(name=name, version=version(getattr(module, "__version__", None))))
    result = cuda() if config["gpu"] else None
    sources(spec)
    info = os.stat("/proc/self/exe")
    receipt = dict(
        pid=os.getpid(),
        executable=[info.st_dev, info.st_ino],
        python=list(sys.version_info[:3]),
        packages=versions,
        gpu=result,
    )
    encoded = (
        json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    )
    ensure(len(encoded) <= 4096 and os.write(channel, encoded) == len(encoded))
    # EOF before the durable ready event must never run user code.
    if sys.stdin.buffer.read(1) != b"G":
        sys.exit(125)
    ensure(os.write(channel, b"S\n") == 2)
    os.close(channel)
    sys.stdin.close()
    sys.argv = [spec["entry"], *spec["argv"]]
    sys.path.insert(0, os.getcwd())
    runpy.run_path(spec["entry"], run_name="__main__")


if __name__ == "__main__":
    main()
