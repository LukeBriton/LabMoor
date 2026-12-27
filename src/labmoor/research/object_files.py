"""Local object-1 evidence and publication. Never open an output for execution."""

import hashlib
import os
import re
import shutil
import stat
from collections.abc import Iterable
from pathlib import Path
from secrets import token_hex

from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, require
from ..snapshot import policy
from . import checkpoint_claim, object_wire
from . import object_reader as reader


def destination(home: Path, key: str) -> Path:
    codec.sha(key)
    return home / "research" / "downloads" / key / "verified.bin"


def available(home: Path, key: str, size: int, offset: int) -> None:
    _, shortfall = space(home, key, size, offset)
    require(not shortfall, "LOCAL_STORAGE_LOW", 3)


def space(home: Path, key: str, size: int, offset: int) -> tuple[int, int]:
    """Compute the same local reservation for review, transfer and assembly."""
    path = destination(home, key)
    policy.tree(home)
    for p in (home / "research", path.parent.parent, path.parent):
        if os.path.lexists(p):
            policy.plain(p, directory=True)
    require(not os.path.lexists(path), "DESTINATION_CONFLICT", 3)
    # Account for immutable evidence, a verified complete file and a small working reserve.
    required = size * 2 - offset + 64 * 1024**2
    return required, max(0, required - shutil.disk_usage(home).free)


def evidence(home: Path, call: str) -> tuple[Path, Path]:
    codec.sha(call)
    folder = home / "transport" / "objects"
    return folder / (call + ".bin"), folder / (call + ".json")


def block(home: Path, segment: Record) -> bytes:
    call = segment["call"]
    body, metadata = evidence(home, call)
    raw = policy.stable(body, reader.RANGE + reader.HEADER)
    envelope = decode(policy.stable(metadata, 65536))
    intent = envelope["context"]
    payload = encode(segment["request"]) + b"\n"
    require(
        envelope["version"] == 2
        and digest(intent) == call
        and intent["protocol"] == reader.VERSION
        and intent["authorization"] == "download"
        and intent["operation"] == "read"
        and intent["stdin"] == policy.hash_bytes(payload)
        and intent["attempt"] == segment["request"]["ref"]["attempt"]
        and intent["sent_bytes"] == len(payload) == envelope["stdin_bytes"]
        and intent["response_limit"] == reader.HEADER + segment["request"]["length"]
        and intent["argv"] == envelope["argv_sha256"]
        and envelope["stdin_sha256"] == intent["stdin"]
        and envelope["stdin_complete"] is True
        and envelope["launched"] is True
        and envelope["exit_status"] == 0
        and envelope["outcome"] == "OK"
        and envelope["stdout"]
        == dict(body=call + ".bin", bytes=len(raw), sha256=policy.hash_bytes(raw), overflow=False)
        and envelope["stderr"]
        == dict(base64="", bytes=0, sha256=policy.hash_bytes(b""), overflow=False),
        "OBJECT_EVIDENCE_CHANGED",
        5,
    )
    meta, data = object_wire.response(segment["request"], raw)
    require(meta == segment["response"], "OBJECT_EVIDENCE_CHANGED", 5)
    return data


def verify(path: Path, size: int, checksum: str) -> None:
    policy.tree(path.parent)
    before = policy.plain(path)
    require(before.st_size == size, "LOCAL_OBJECT_CHANGED", 5)
    # Never follow a growing file past the original object budget.
    actual = hashlib.sha256()
    left = size
    with path.open("rb") as stream:
        while left:
            data = stream.read(min(left, reader.BLOCK))
            require(data, "LOCAL_OBJECT_CHANGED", 5)
            actual.update(data)
            left -= len(data)
        after = os.fstat(stream.fileno())
    require(
        policy.identity(before) == policy.identity(policy.plain(path))
        and policy.identity(before)[:4] == policy.identity(after)[:4]
        and actual.hexdigest() == checksum,
        "LOCAL_OBJECT_CHANGED",
        5,
    )


def mark(info: os.stat_result) -> str:
    # Publishing by link/rename may change ctime; the file ID, length and mtime must survive.
    return digest(policy.identity(info)[:4])


def assemble(
    home: Path, key: str, item: Record, segments: Iterable[Record], *, reference: str | None = None
) -> Record:
    """Hash an exclusive private staging file independently and checkpoint its identity."""
    available(home, key, item["bytes"], item["bytes"])
    folder = policy.folder(home, "research", "downloads", key)
    # A short exclusive name also works in a deep Windows controller root.
    name = token_hex(8)
    temp = folder / (name + ".partial")
    checksum = hashlib.sha256()
    total = 0
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    created = os.fstat(fd)
    try:
        with os.fdopen(fd, "wb") as stream:
            for segment in segments:
                req = segment["request"]
                require(req["offset"] == total and req["object"] == item, "OBJECT_ORDER", 5)
                data = block(home, segment)
                require(stream.write(data) == len(data), "LOCAL_SHORT_WRITE", 5)
                checksum.update(data)
                total += len(data)
            stream.flush()
            os.fsync(stream.fileno())
        sha = checksum.hexdigest()
        require(total == item["bytes"] and item["sha256"] in (None, sha), "OBJECT_CHECKSUM", 5)
        checkpoint_claim.compare(reference, sha)
        verify(temp, total, sha)
        current = policy.plain(temp)
        require(os.path.samestat(created, current), "LOCAL_OBJECT_CHANGED", 5)
        policy.durable(folder)
        return dict(name=name, identity=mark(current), sha256=sha)
    except BaseException:
        # Only our own uncommitted temporary file may be discarded.
        if os.path.lexists(temp) and os.path.samestat(temp.lstat(), created):
            temp.unlink()
        raise


def release(home: Path, key: str, size: int, sealed: Record) -> None:
    """Finish a committed publication even after a crash between link and ledger update."""
    path = destination(home, key)
    policy.tree(path.parent)
    require(re.fullmatch(r"[0-9a-f]{16}", sealed["name"]), "OBJECT_HISTORY", 5)
    temp = path.with_name(sealed["name"] + ".partial")
    sha = sealed["sha256"]
    if os.path.lexists(path):
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode) and mark(info) == sealed["identity"],
            "DESTINATION_CONFLICT",
            3,
        )
        if os.path.lexists(temp):
            other = temp.lstat()
            require(
                os.name != "nt" and info.st_nlink == 2 and os.path.samestat(info, other),
                "DESTINATION_CONFLICT",
                3,
            )
            temp.unlink()
    else:
        require(mark(policy.plain(temp)) == sealed["identity"], "LOCAL_OBJECT_CHANGED", 5)
        verify(temp, size, sha)
        try:
            if os.name == "nt":
                temp.rename(path)
            else:
                os.link(temp, path)
                temp.unlink()
        except FileExistsError as exc:
            raise Problem("DESTINATION_CONFLICT", 3) from exc
    policy.durable(path.parent)
    require(mark(policy.plain(path)) == sealed["identity"], "LOCAL_OBJECT_CHANGED", 5)
    verify(path, size, sha)
