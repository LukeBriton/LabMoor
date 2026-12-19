"""Deterministic private ZIP records. Never extract or execute archive members."""

from __future__ import annotations

import hashlib
import os
import re
import struct
import tempfile
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import nullcontext
from pathlib import Path
from typing import IO

from ..execution import codec
from ..private import Problem, Record, decode, encode, require
from ..snapshot import policy

BLOCK = 1024**2
LIMIT = 512 * BLOCK
FILES = 512
MANIFEST = 256 * 1024
BOUND = LIMIT + BLOCK
MEMBER = re.compile(
    r"ledger\.sqlite3|(?:sources/[0-9a-f]{64}\.bin|runners/[0-9a-f]{64}\.pyz|"
    r"(?:hosts|projects|routes)/[0-9a-f]{64}\.json)"
)
Members = Iterable[tuple[str, Iterable[bytes]]]


def blocks(stream: IO[bytes]) -> Iterator[bytes]:
    while chunk := stream.read(BLOCK):
        yield chunk


def file(path: Path, limit: int) -> Iterator[bytes]:
    policy.tree(path.parent)
    info = policy.plain(path)
    require(0 < info.st_size <= limit, "BACKUP_LIMIT", 5)
    with path.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "INPUT_CHANGED", 5)
        size = 0
        for chunk in blocks(stream):
            size += len(chunk)
            require(size <= info.st_size, "INPUT_CHANGED", 5)
            yield chunk
    require(
        size == info.st_size and policy.identity(info) == policy.identity(policy.plain(path)),
        "INPUT_CHANGED",
        5,
    )


def checksum(path: Path) -> str:
    sha = hashlib.sha256()
    for chunk in file(path, BOUND):
        sha.update(chunk)
    return sha.hexdigest()


def entry(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = 0o600 << 16
    return info


def inventory(members: Members, target: zipfile.ZipFile | None = None) -> Record:
    files: Record = {}
    total = 0
    for name, chunks in members:
        require(MEMBER.fullmatch(name) and name not in files, "BACKUP_MEMBER", 5)
        require(len(files) < FILES, "BACKUP_LIMIT", 5)
        sha = hashlib.sha256()
        size = 0
        output = target.open(entry(name), "w") if target else nullcontext()
        with output as stream:
            for chunk in chunks:
                size += len(chunk)
                total += len(chunk)
                require(total <= LIMIT, "BACKUP_LIMIT", 5)
                sha.update(chunk)
                if stream is not None:
                    stream.write(chunk)
        require(size > 0 or name.startswith("sources/"), "BACKUP_MEMBER", 5)
        files[name] = dict(bytes=size, sha256=sha.hexdigest())
    require("ledger.sqlite3" in files, "BACKUP_MEMBER", 5)
    return dict(files=files, bytes=total)


def readers(archive: zipfile.ZipFile, items: list[zipfile.ZipInfo]) -> Members:
    for item in items:
        with archive.open(item) as stream:
            yield item.filename, blocks(stream)


def inspect(path: Path, key: str) -> Record:
    codec.sha(key)
    require(checksum(path) == key, "BACKUP_DIGEST", 5)
    before = policy.plain(path)
    try:
        with path.open("rb") as stream:
            require(os.path.samestat(before, os.fstat(stream.fileno())), "INPUT_CHANGED", 5)
            # Only the classic, single-disk, comment-free layout produced below.
            stream.seek(-22, os.SEEK_END)
            sig, disk, start, n, count, size, offset, comment = struct.unpack(
                "<4s4H2IH", stream.read(22)
            )
            require(
                sig == b"PK\x05\x06"
                and disk == start == comment == 0
                and n == count
                and 2 <= count <= FILES + 1
                and size <= MANIFEST
                and size + offset + 22 == before.st_size,
                "BACKUP_FORMAT",
                5,
            )
            with zipfile.ZipFile(stream) as archive:
                items = archive.infolist()
                require(len(items) == count, "BACKUP_FORMAT", 5)
                for item in items:
                    require(
                        item.compress_type == zipfile.ZIP_STORED
                        and item.compress_size == item.file_size <= LIMIT
                        and not (item.flag_bits or item.extra or item.comment)
                        and item.orig_filename == item.filename,
                        "BACKUP_FORMAT",
                        5,
                    )
                last = items.pop()
                require(
                    last.filename == "manifest.json" and last.file_size <= MANIFEST,
                    "BACKUP_FORMAT",
                    5,
                )
                raw = archive.read(last)
                body = decode(raw, "BACKUP_FORMAT")
                require(
                    raw == encode(body)
                    and encode(body.get("inventory")) == encode(inventory(readers(archive, items))),
                    "BACKUP_DIGEST",
                    5,
                )
    except (zipfile.BadZipFile, struct.error, ValueError, EOFError, OSError, RuntimeError) as exc:
        raise Problem("BACKUP_FORMAT", 5) from exc
    require(policy.identity(before) == policy.identity(policy.plain(path)), "INPUT_CHANGED", 5)
    return body


def publish(folder: Path, body: Record, members: Members) -> str:
    policy.tree(folder)
    raw = encode(body)
    require(len(raw) <= MANIFEST, "BACKUP_LIMIT", 5)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
            temp = Path(stream.name)
            with zipfile.ZipFile(stream, "w", allowZip64=False) as archive:
                require(inventory(members, archive) == body["inventory"], "INPUT_CHANGED", 5)
                archive.writestr(entry("manifest.json"), raw)
            stream.flush()
            os.fsync(stream.fileno())
        key = checksum(temp)
        require(inspect(temp, key) == body, "BACKUP_DIGEST", 5)
        dest = folder / (key + ".zip")
        if os.path.lexists(dest):
            require(inspect(dest, key) == body, "CONFLICT", 5)
        elif os.name == "nt":
            temp.rename(dest)
            temp = None
        else:
            os.link(temp, dest)
            temp.unlink()
            temp = None
        policy.durable(folder)
        return key
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
