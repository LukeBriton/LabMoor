"""Run only after checking the bound data root, account, node and exact archive."""

import hashlib
import json
import os
import re
import signal
import stat
import sys
from typing import Any

if __package__:
    from . import physical as fs
else:
    fs = sys.modules[__name__]


def boot_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def boot_read(name: str, limit: int) -> tuple[int, bytes]:
    handle = os.open(name, os.O_RDONLY | getattr(os, "O_NONBLOCK") | getattr(os, "O_NOFOLLOW"))
    info = os.fstat(handle)
    fs.need(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == fs.uid()
        and info.st_nlink == 1
        and info.st_mode & 0o077 == 0
        and 0 < info.st_size <= limit,
        "UNSAFE_DEPLOYMENT",
    )
    with os.fdopen(handle, "rb", closefd=False) as stream:
        raw = stream.read(limit + 1)
    fs.need(info.st_size == len(raw), "UNSAFE_DEPLOYMENT")
    os.lseek(handle, 0, os.SEEK_SET)
    return handle, raw


def boot_put(name: str, raw: bytes) -> None:
    with open(name, "xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def boot_handle(request: dict[str, Any], data: bytes) -> None:
    fs.need(
        set(request) == {"op", "target", "proof"} and request["op"] in ("install", "rpc"),
        "INVALID_REQUEST",
    )
    install = request["op"] == "install"
    target = request["target"]
    fs.need(
        set(target) == {"account", "node", "root", "storage", "folder", "runner", "cooperative"},
        "INVALID_TARGET",
    )
    node = fs.system_identity(target["account"])
    fs.need(sys.version_info >= (3, 11) and fs.hash_record(node) == target["node"], "NODE_CHANGED")
    root = target["root"]
    storage = fs.storage(root, {})
    fs.need(
        storage["local"]
        and storage["owner"]
        and not storage["path"]["chain"][-1]["mount"]["readonly"]
        and fs.hash_record(storage["path"]) == target["storage"],
        "UNSAFE_STORAGE",
    )
    fs.assessed(storage["path"], target["cooperative"] is True)
    folder = target["folder"]
    runner = target["runner"]
    fs.need(
        re.fullmatch(r"lm3-[0-9a-f]{32}", folder) and re.fullmatch("[0-9a-f]{64}", runner),
        "INVALID_TARGET",
    )
    os.umask(0o077)
    with fs.directory(root) as (parent, desc):
        fs.need(fs.hash_record(desc) == target["storage"], "PATH_CHANGED")
        if install:
            fs.need(
                request["proof"] is None
                and 0 < len(data) <= 524288
                and hashlib.sha256(data).hexdigest() == runner,
                "RUNNER_CHANGED",
            )
            fs.need(storage["writable"] and storage["free_bytes"] >= 1024**3, "STORAGE_LOW")
            os.mkdir(folder, 0o700, dir_fd=parent)
            os.fsync(parent)
        handle = os.open(folder, fs.FLAGS, dir_fd=parent)
        info = os.fstat(handle)
        fs.need(
            info.st_uid == fs.uid()
            and stat.S_IMODE(info.st_mode) == 0o700
            and os.readlink(f"/proc/self/fd/{handle}") == root + "/" + folder,
            "DIRECTORY_CHANGED",
        )
        getattr(os, "fchdir")(handle)
        name = "runner-" + runner + ".pyz"
        if install:
            boot_put(name, data)
        archive, raw = boot_read(name, 524288)
        fs.need(hashlib.sha256(raw).hexdigest() == runner, "RUNNER_CHANGED")
        proof = dict(
            binding=fs.hash_record(target),
            directory=fs.identity(info),
            archive=fs.identity(os.fstat(archive)),
            bytes=len(raw),
        )
        if install:
            boot_put("deployment.json", boot_bytes(proof))
            os.fsync(handle)
        else:
            fs.need(fs.hash_record(proof) == request["proof"], "DEPLOYMENT_CHANGED")
        descriptor, persisted = boot_read("deployment.json", 4096)
        os.close(descriptor)
        fs.need(boot_bytes(proof) == persisted, "DEPLOYMENT_CHANGED")
        os.close(handle)
    if install:
        sys.stdout.buffer.write(boot_bytes(dict(installed=proof)) + b"\n")
        return
    sys.path.insert(0, f"/proc/self/fd/{archive}")
    from labmoor.research.worker import serve

    sys.stdout.buffer.write(serve(target, proof, node, archive, data))


def boot_main() -> None:
    getattr(signal, "alarm")(90)
    line = sys.stdin.buffer.readline(4097)
    try:
        request = json.loads(line)
        fs.need(len(line) <= 4096 and boot_bytes(request) + b"\n" == line, "INVALID_REQUEST")
        payload = sys.stdin.buffer.read(12 * 1024**2 + 1)
        fs.need(len(payload) <= 12 * 1024**2, "REQUEST_LIMIT")
        boot_handle(request, payload)
    except (fs.Refused, ValueError, KeyError, TypeError, IndexError, ImportError, OSError) as exc:
        code = exc.code if isinstance(exc, fs.Refused) else "BOOTSTRAP_FAILED"
        sys.stdout.buffer.write(boot_bytes(dict(refused=code)) + b"\n")
