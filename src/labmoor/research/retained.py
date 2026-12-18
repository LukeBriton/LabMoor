"""Fixed metadata-only accounting for a known, quiescent research deployment."""

import hashlib
import json
import os
import re
import signal
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

if __package__:
    from . import physical as fs
else:
    fs = sys.modules[__name__]


GROUPS = {
    "receipt.json": "metadata",
    "cancel": "metadata",
    "stdout": "logs",
    "stderr": "logs",
    "source": "source",
    "output": "output",
    "home": "scratch",
    "tmp": "scratch",
}
CATEGORIES = sorted({"runner", *GROUPS.values()})
LIMIT = 8192


def measure_bytes(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def immutable_stat(info: os.stat_result) -> tuple[object, ...]:
    return (
        *fs.identity(info),
        info.st_nlink,
        info.st_ctime_ns,
        info.st_size,
        getattr(info, "st_blocks"),
    )


@contextmanager
def checked(parent: int, name: str, directory: bool, mount: dict[str, Any]) -> Iterator[int]:
    before = os.stat(name, dir_fd=parent, follow_symlinks=False)
    fs.need(
        before.st_uid == fs.uid()
        and before.st_dev == os.fstat(parent).st_dev
        and (
            stat.S_ISDIR(before.st_mode)
            if directory
            else stat.S_ISREG(before.st_mode) and before.st_nlink == 1
        ),
        "UNSAFE_OBJECT",
    )
    # Metadata handles do not open device nodes, consume FIFOs or read user files.
    flags = fs.FLAGS if directory else getattr(os, "O_PATH") | getattr(os, "O_NOFOLLOW")
    fd = os.open(name, flags, dir_fd=parent)
    try:
        fs.need(
            immutable_stat(os.fstat(fd)) == immutable_stat(before) and fs.mount(fd) == mount,
            "OBJECT_CHANGED",
        )
        yield fd
        fs.need(
            immutable_stat(os.fstat(fd))
            == immutable_stat(before)
            == immutable_stat(os.stat(name, dir_fd=parent, follow_symlinks=False)),
            "OBJECT_CHANGED",
        )
    finally:
        os.close(fd)


def bounded_read(fd: int, limit: int) -> bytes:
    info = os.fstat(fd)
    fs.need(0 < info.st_size <= limit and not info.st_mode & 0o077, "UNSAFE_RECORD")
    with open(f"/proc/self/fd/{fd}", "rb") as stream:
        fs.need(immutable_stat(os.fstat(stream.fileno())) == immutable_stat(info), "OBJECT_CHANGED")
        raw = stream.read(limit + 1)
    fs.need(len(raw) == info.st_size, "OBJECT_CHANGED")
    return raw


def verify_receipt(raw: bytes, name: str, expected: list[str], target: dict[str, Any]) -> None:
    row = json.loads(raw)
    fs.need(
        isinstance(row, dict)
        and measure_bytes(row) == raw
        and set(row) == {"target", "node", "sub", "claim", "events", "integrity"},
        "INVALID_RECEIPT",
    )
    checksum = row.pop("integrity")
    fs.need(
        checksum == hashlib.sha256(b"LabMoor/v3/receipt\0" + measure_bytes(row)).hexdigest()
        and fs.hash_record(row["target"]) == fs.hash_record(target)
        and fs.hash_record(row["node"]) == target["node"]
        and re.fullmatch("[0-9a-f]{64}", row["claim"])
        and row["sub"]["attempt"] == name
        and expected == [fs.hash_record(row["sub"]), fs.hash_record(row["events"])],
        "RECEIPT_CONFLICT",
    )


class Meter:
    def __init__(self, mount: dict[str, Any]):
        self.mount = mount
        self.remaining = LIMIT
        self.counts = {g: dict(files=0, directories=0, logical=0, allocated=0) for g in CATEGORIES}

    def add(self, fd: int, group: str) -> None:
        fs.need(self.remaining > 0, "MEASURE_LIMIT")
        self.remaining -= 1
        info = os.fstat(fd)
        count = self.counts[group]
        count["allocated"] += getattr(info, "st_blocks") * 512
        if stat.S_ISDIR(info.st_mode):
            count["directories"] += 1
        else:
            count["files"] += 1
            count["logical"] += info.st_size

    def tree(self, parent: int, group: str, depth: int) -> None:
        fs.need(depth <= 12, "MEASURE_LIMIT")
        with os.scandir(parent) as children:
            for child in children:
                folder = child.is_dir(follow_symlinks=False)
                with checked(parent, child.name, folder, self.mount) as fd:
                    self.add(fd, group)
                    if folder:
                        self.tree(fd, group, depth + 1)

    def attempt(self, parent: int, key: str, expected: list[str], target: dict[str, Any]) -> None:
        with checked(parent, key, True, self.mount) as job:
            fs.need(stat.S_IMODE(os.fstat(job).st_mode) == 0o700, "UNSAFE_OBJECT")
            self.add(job, "metadata")
            with checked(job, "receipt.json", False, self.mount) as receipt:
                verify_receipt(bounded_read(receipt, 262144), key, expected, target)
                self.add(receipt, "metadata")
                with os.scandir(job) as entries:
                    for child in entries:
                        name = child.name
                        fs.need(name in GROUPS, "UNEXPECTED_OBJECT")
                        if name == "receipt.json":
                            continue
                        folder = name in ("source", "output", "home", "tmp")
                        with checked(job, name, folder, self.mount) as fd:
                            self.add(fd, GROUPS[name])
                            if folder:
                                self.tree(fd, GROUPS[name], 1)


def retained(request: dict[str, Any]) -> dict[str, Any]:
    fs.need(set(request) == {"target", "proof", "attempts", "nonce"}, "INVALID_REQUEST")
    target = request["target"]
    proof = request["proof"]
    attempts = request["attempts"]
    fs.need(
        re.fullmatch(r"lm3-[0-9a-f]{32}", target["folder"])
        and re.fullmatch("[0-9a-f]{64}", target["runner"])
        and proof["binding"] == fs.hash_record(target)
        and isinstance(attempts, dict)
        and len(attempts) <= 128
        and all(
            re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", key) for key in attempts
        ),
        "INVALID_TARGET",
    )
    fs.need(fs.hash_record(fs.system_identity(target["account"])) == target["node"], "NODE_CHANGED")
    with fs.directory(target["root"]) as (root, desc):
        fs.need(fs.hash_record(desc) == target["storage"], "PATH_CHANGED")
        fs.assessed(desc, target["cooperative"] is True)
        mount = desc["chain"][-1]["mount"]
        meter = Meter(mount)
        with checked(root, target["folder"], True, mount) as base:
            fs.need(
                fs.identity(os.fstat(base)) == proof["directory"]
                and stat.S_IMODE(os.fstat(base).st_mode) == 0o700,
                "DEPLOYMENT_CHANGED",
            )
            archive = "runner-" + target["runner"] + ".pyz"
            meter.add(base, "metadata")
            with (
                checked(base, archive, False, mount) as runner,
                checked(base, "deployment.json", False, mount) as stamp,
            ):
                raw = bounded_read(runner, 524288)
                fs.need(
                    fs.identity(os.fstat(runner)) == proof["archive"]
                    and len(raw) == proof["bytes"]
                    and hashlib.sha256(raw).hexdigest() == target["runner"]
                    and measure_bytes(proof) == bounded_read(stamp, 4096),
                    "DEPLOYMENT_CHANGED",
                )
                meter.add(runner, "runner")
                meter.add(stamp, "metadata")
                wanted = {archive, "deployment.json", *attempts}
                with os.scandir(base) as entries:
                    for entry in entries:
                        fs.need(entry.name in wanted, "UNEXPECTED_OBJECT")
                        wanted.remove(entry.name)
                fs.need(not wanted, "MISSING_OBJECT")
                for key, expected in attempts.items():
                    meter.attempt(base, key, expected, target)
    return dict(request=fs.hash_record(request), attempts=len(attempts), groups=meter.counts)


def retained_main() -> None:
    getattr(signal, "alarm")(28)
    try:
        raw = sys.stdin.buffer.read(65537)
        request = json.loads(raw)
        fs.need(
            isinstance(request, dict) and len(raw) <= 65536 and raw == measure_bytes(request),
            "INVALID_REQUEST",
        )
        reply = retained(request)
    except (
        fs.Refused,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        OSError,
        RecursionError,
    ) as exc:
        reply = dict(refused=exc.code if isinstance(exc, fs.Refused) else "MEASURE_FAILED")
    sys.stdout.buffer.write(measure_bytes(reply) + b"\n")
