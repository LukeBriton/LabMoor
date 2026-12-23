"""One fixed, read-only check in an existing Linux deployment. No job or directory scan."""

import errno
import hashlib
import json
import os
import re
import signal
import stat
import sys
import time
import uuid
from typing import Any

if __package__:
    from . import physical as fs
else:
    fs = sys.modules[__name__]


def site_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def site_read(folder: int, name: str, limit: int) -> tuple[list[int], bytes]:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW") | getattr(os, "O_NONBLOCK")
    fd = os.open(name, flags, dir_fd=folder)
    try:
        info = os.fstat(fd)
        fs.need(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == fs.uid()
            and info.st_nlink == 1
            and not info.st_mode & 0o077
            and 0 < info.st_size <= limit,
            "UNSAFE_DEPLOYMENT",
        )
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(limit + 1)
        after = os.stat(name, dir_fd=folder, follow_symlinks=False)
        fs.need(
            len(raw) == info.st_size == after.st_size
            and after.st_ctime_ns == info.st_ctime_ns
            and fs.identity(after) == fs.identity(info),
            "DEPLOYMENT_CHANGED",
        )
        return fs.identity(info), raw
    finally:
        os.close(fd)


def site_missing(fd: int, name: str) -> None:
    # In particular, do not follow an existing dangling symlink to a missing target.
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError as exc:
        if exc.errno == errno.ENOENT:
            return
        raise
    raise fs.Refused("ATTEMPT_PRESENT")


def site_check(request: dict[str, Any]) -> dict[str, Any]:
    fs.need(
        set(request) == {"version", "target", "proof", "attempt", "expires", "evidence"}
        and request["version"] == "handshake-absence-v1"
        and re.fullmatch("[0-9a-f]{64}", request["evidence"])
        and re.fullmatch("[0-9a-f]{64}", request["proof"]),
        "INVALID_REQUEST",
    )
    attempt = request["attempt"]
    fs.need(str(uuid.UUID(attempt, version=4)) == attempt, "INVALID_ATTEMPT")
    target = request["target"]
    fs.need(
        set(target) == {"account", "node", "root", "storage", "folder", "runner", "cooperative"}
        and re.fullmatch("lm3-[0-9a-f]{32}", target["folder"])
        and target["runner"] == "98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547",
        "INVALID_TARGET",
    )
    start = int(time.time())
    fs.need(type(request["expires"]) is int and start >= request["expires"] + 60, "NOT_EXPIRED")
    node = fs.system_identity(target["account"])
    fs.need(sys.version_info >= (3, 11) and fs.hash_record(node) == target["node"], "NODE_CHANGED")
    root, folder = target["root"], target["folder"]
    storage = fs.storage(root, {})
    fs.need(
        storage["local"]
        and storage["owner"]
        and not storage["path"]["chain"][-1]["mount"]["readonly"]
        and fs.hash_record(storage["path"]) == target["storage"],
        "UNSAFE_STORAGE",
    )
    fs.assessed(storage["path"], target["cooperative"] is True)
    with fs.directory(root) as (parent, desc):
        fs.need(fs.hash_record(desc) == target["storage"], "PATH_CHANGED")
        fd = os.open(folder, fs.FLAGS, dir_fd=parent)
        try:
            info = os.fstat(fd)
            fs.need(
                info.st_uid == fs.uid()
                and stat.S_IMODE(info.st_mode) == 0o700
                and os.readlink(f"/proc/self/fd/{fd}") == root + "/" + folder,
                "DIRECTORY_CHANGED",
            )
            runner = target["runner"]
            identity, raw = site_read(fd, "runner-" + runner + ".pyz", 524288)
            fs.need(hashlib.sha256(raw).hexdigest() == runner, "RUNNER_CHANGED")
            proof = dict(
                binding=fs.hash_record(target),
                directory=fs.identity(info),
                archive=identity,
                bytes=len(raw),
            )
            fs.need(fs.hash_record(proof) == request["proof"], "DEPLOYMENT_CHANGED")
            _, persisted = site_read(fd, "deployment.json", 4096)
            fs.need(site_json(proof) == persisted, "DEPLOYMENT_CHANGED")
            site_missing(fd, attempt)
            after = os.stat(folder, dir_fd=parent, follow_symlinks=False)
            fs.need(
                fs.identity(after) == fs.identity(info)
                and after.st_ctime_ns == info.st_ctime_ns
                and os.readlink(f"/proc/self/fd/{fd}") == root + "/" + folder,
                "DIRECTORY_CHANGED",
            )
            site_missing(fd, attempt)
        finally:
            os.close(fd)
    end = int(time.time())
    fs.need(start <= end <= start + 25, "CLOCK_CHANGED")
    return dict(
        version=request["version"], request=fs.hash_record(request), server_time=end, absent=True
    )


def site_main() -> None:
    getattr(signal, "alarm")(25)
    try:
        raw = sys.stdin.buffer.read(8193)
        request = json.loads(raw)
        fs.need(len(raw) <= 8192 and site_json(request) == raw, "INVALID_REQUEST")
        answer = site_check(request)
    except (OSError, ValueError, TypeError, KeyError, fs.Refused):
        answer = dict(absent=False)
    sys.stdout.buffer.write(site_json(answer) + b"\n")
