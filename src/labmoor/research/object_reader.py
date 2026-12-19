"""Fixed object-1 Linux reader. Only a verified terminal output may supply bytes."""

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

VERSION = "object-1"
RANGE = 32 * 1024**2
LIMIT = 16 * 1024**3
BLOCK = 1024**2
HEADER = 4096
REQUEST = 16384
_SHA = re.compile("[a-f0-9]{64}")
_ID = re.compile("[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}")
Data = dict[str, Any]


def pack(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def v3(tag: str, value: object) -> str:
    return hashlib.sha256(b"LabMoor/v3/" + tag.encode("ascii") + b"\0" + pack(value)).hexdigest()


def validate(request: Data) -> None:
    fs.need(
        set(request)
        == {
            "version",
            "nonce",
            "target",
            "proof",
            "ref",
            "events",
            "object",
            "offset",
            "length",
            "source",
        }
        and request["version"] == VERSION
        and _ID.fullmatch(request["nonce"]),
        "REQUEST_INVALID",
    )
    target, ref, item = request["target"], request["ref"], request["object"]
    fs.need(
        set(target) == {"account", "node", "root", "storage", "folder", "runner", "cooperative"}
        and re.fullmatch("lm3-[0-9a-f]{32}", target["folder"])
        and type(target["cooperative"]) is bool
        and set(ref) == {"run", "attempt", "submission"}
        and _ID.fullmatch(ref["attempt"])
        and _ID.fullmatch(ref["run"])
        and all(
            _SHA.fullmatch(k)
            for k in (
                request["proof"],
                request["events"],
                ref["submission"],
                target["runner"],
                target["node"],
                target["storage"],
            )
        ),
        "TARGET_INVALID",
    )
    fs.need(
        set(item) == {"name", "kind", "bytes", "identity", "error", "truncated", "sha256"}
        and item["error"] is None
        and item["truncated"] is False
        and _SHA.fullmatch(item["identity"])
        and type(item["bytes"]) is int
        and 0 < item["bytes"] <= LIMIT,
        "OBJECT_INVALID",
    )
    name = item["name"]
    if item["kind"] == "checkpoint":
        fs.need(
            item["sha256"] is None
            and re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.(?:pt|pth|ckpt|safetensors)", name
            ),
            "OBJECT_INVALID",
        )
    else:
        fs.need(
            item["kind"] == "artifact"
            and _SHA.fullmatch(item["sha256"])
            and len(name.encode()) <= 180
            and re.fullmatch(r"[\w-][\w. -]*\.(?:txt|csv|md|json)", name),
            "OBJECT_INVALID",
        )
    offset, length = request["offset"], request["length"]
    fs.need(
        type(offset) is int
        and type(length) is int
        and 0 <= offset < item["bytes"]
        and 0 < length <= min(RANGE, item["bytes"] - offset)
        and (request["source"] is None and not offset or _SHA.fullmatch(request["source"] or "")),
        "RANGE_INVALID",
    )


@contextmanager
def opened(parent: int, name: str, *, folder: bool = False) -> Iterator[int]:
    fs.need(
        bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name,
        "PATH_CHANGED",
    )
    flags = (
        fs.FLAGS if folder else os.O_RDONLY | getattr(os, "O_NONBLOCK") | getattr(os, "O_NOFOLLOW")
    )
    fd = os.open(name, flags, dir_fd=parent)
    try:
        info = os.fstat(fd)
        kind = (
            stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
            if folder
            else stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o077
        )
        fs.need(kind and info.st_uid == fs.uid(), "OUTPUT_UNSAFE")
        yield fd
        after = os.stat(name, dir_fd=parent, follow_symlinks=False)
        fs.need(fs.identity(info) == fs.identity(after), "PATH_CHANGED")
        if not folder:
            fs.need(stamp(info) == stamp(os.fstat(fd)) == stamp(after), "SOURCE_CHANGED")
    finally:
        os.close(fd)


def stamp(info: os.stat_result) -> str:
    return fs.hash_record(
        [fs.identity(info), info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    )


def metadata(parent: int, name: str, limit: int) -> tuple[bytes, list[int]]:
    with opened(parent, name) as fd:
        info = os.fstat(fd)
        fs.need(0 < info.st_size <= limit, "METADATA_INVALID")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(limit + 1)
        fs.need(len(raw) == info.st_size, "METADATA_INVALID")
        return raw, fs.identity(info)


def check_archive(parent: int, req: Data) -> None:
    target = req["target"]
    raw, identity = metadata(parent, "runner-" + target["runner"] + ".pyz", 524288)
    fs.need(hashlib.sha256(raw).hexdigest() == target["runner"], "RUNNER_CHANGED")
    proof = dict(
        binding=fs.hash_record(target),
        directory=fs.identity(os.fstat(parent)),
        archive=identity,
        bytes=len(raw),
    )
    persisted, _ = metadata(parent, "deployment.json", 4096)
    fs.need(
        fs.hash_record(proof) == req["proof"] and pack(proof) == persisted, "DEPLOYMENT_CHANGED"
    )


def check_receipt(parent: int, req: Data, node: Data) -> None:
    raw, _ = metadata(parent, "receipt.json", 262144)
    row = json.loads(raw)
    fs.need(
        pack(row) == raw and set(row) == {"target", "node", "sub", "claim", "events", "integrity"},
        "RECEIPT_INVALID",
    )
    integrity = row.pop("integrity")
    sub, events, ref, item = row["sub"], row["events"], req["ref"], req["object"]
    fs.need(
        v3("receipt", row) == integrity
        and pack(row["target"]) == pack(req["target"])
        and pack(row["node"]) == pack(node)
        and ref["run"] == sub["run"]
        and ref["attempt"] == sub["attempt"]
        and ref["submission"] == v3("submission", sub)
        and sub["contract"]["deployment"] == fs.hash_record(req["target"])
        and sub["contract"]["node"] == fs.hash_record(node)
        and fs.hash_record(events) == req["events"]
        and events[-1]["kind"] == "exited",
        "RECEIPT_CHANGED",
    )
    declared = "checkpoints" if item["kind"] == "checkpoint" else "outputs"
    fs.need(
        item["name"] in sub["contract"]["inputs"][declared]
        and sum(pack(item) == pack(r) for r in events[-1]["data"]["files"]) == 1,
        "OUTPUT_UNKNOWN",
    )


def read_range(parent: int, req: Data) -> tuple[Data, bytearray]:
    item, left = req["object"], req["length"]
    with opened(parent, item["name"]) as fd:
        info = os.fstat(fd)
        source = stamp(info)
        fs.need(
            info.st_size == item["bytes"]
            and v3("file", fs.identity(info)) == item["identity"]
            and req["source"] in (None, source),
            "SOURCE_CHANGED",
        )
        os.lseek(fd, req["offset"], os.SEEK_SET)
        raw = bytearray()
        checksum = hashlib.sha256()
        while left:
            block = os.read(fd, min(BLOCK, left))
            fs.need(block, "SHORT_READ")
            raw.extend(block)
            checksum.update(block)
            left -= len(block)
        return dict(
            version=VERSION, request=fs.hash_record(req), source=source, sha256=checksum.hexdigest()
        ), raw


def obtain(req: Data) -> tuple[Data, bytearray]:
    validate(req)
    target = req["target"]
    node = fs.system_identity(target["account"])
    fs.need(fs.hash_record(node) == target["node"], "NODE_CHANGED")
    with fs.directory(target["root"]) as (root, desc):
        fs.need(fs.hash_record(desc) == target["storage"], "STORAGE_CHANGED")
        fs.assessed(desc, target["cooperative"])
        with opened(root, target["folder"], folder=True) as deployment:
            check_archive(deployment, req)
            with opened(deployment, req["ref"]["attempt"], folder=True) as attempt:
                check_receipt(attempt, req, node)
                with opened(attempt, "output", folder=True) as parent:
                    return read_range(parent, req)


def object_main() -> None:
    getattr(signal, "alarm")(85)
    try:
        raw = sys.stdin.buffer.read(REQUEST + 1)
        fs.need(0 < len(raw) <= REQUEST, "REQUEST_INVALID")
        req = json.loads(raw)
        fs.need(type(req) is dict and pack(req) + b"\n" == raw, "REQUEST_INVALID")
        header, data = obtain(req)
    except (
        fs.Refused,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        RecursionError,
        OverflowError,
        AttributeError,
    ) as exc:
        sys.stdout.buffer.write(
            pack(dict(refused=exc.code if isinstance(exc, fs.Refused) else "UNAVAILABLE")) + b"\n"
        )
        return
    sys.stdout.buffer.write(pack(header) + b"\n")
    sys.stdout.buffer.write(data)
