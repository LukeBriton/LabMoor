"""Exclusive Attempt directories, append-only event semantics and verified byte spans."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..execution import codec, runtime
from ..private import Problem, Record, decode, encode, require, write
from ..snapshot import policy
from . import evidence, physical
from . import protocol as wire


@dataclass
class Receipt:
    folder: Path
    target: Record
    node: Record
    sub: Record
    claim: str
    events: list[Record]

    @property
    def path(self) -> Path:
        return self.folder / "receipt.json"

    @classmethod
    def load(cls, folder: Path) -> Receipt:
        runtime.private(folder, directory=True)
        path = folder / "receipt.json"
        require(path.exists(), "MISSING_RECEIPT", 5)
        runtime.private(path)
        raw = policy.stable(path, 262144)
        row = decode(raw, "INVALID_RECEIPT")
        codec.fields(row, "target node sub claim events integrity")
        integrity = row.pop("integrity")
        require(wire.h("receipt", row) == integrity, "INVALID_RECEIPT", 5)
        saved = cls(folder, **row)
        codec.sha(saved.claim)
        require(
            folder.name == saved.sub["attempt"]
            and physical.hash_record(saved.target) == saved.sub["contract"]["deployment"]
            and physical.hash_record(saved.node) == saved.sub["contract"]["node"],
            "IDENTITY_MISMATCH",
            5,
        )
        evidence.replay(saved.sub, saved.events, saved.node)
        return saved

    def append(self, kind: str, **data: Any) -> None:
        ref = wire.reference(self.sub)
        items = [*self.events, evidence.event(ref, self.events, kind, data)]
        evidence.replay(self.sub, items, self.node)
        if self.events:
            self.recheck()
        else:
            require(not os.path.lexists(self.path), "CONFLICT", 5)
        row = dict(target=self.target, node=self.node, sub=self.sub, claim=self.claim, events=items)
        write(self.path, dict(row, integrity=wire.h("receipt", row)))
        runtime.sync(self.folder)
        self.events = items

    def recheck(self) -> None:
        require(Receipt.load(self.folder) == self, "RECEIPT_CONFLICT", 5)

    def pending(self) -> bool:
        marker = self.folder / "cancel"
        if not os.path.lexists(marker):
            return False
        runtime.private(marker)
        require(
            policy.stable(marker, 512) == encode(wire.reference(self.sub)), "IDENTITY_MISMATCH", 5
        )
        return True

    def status(self) -> Record:
        facts = evidence.replay(self.sub, self.events, self.node)
        supervisor = facts["supervisor"]
        child = facts["child"]
        live = bool(
            facts["phase"] not in evidence.TERMINAL
            and supervisor
            and runtime.matches(supervisor)
            and (not child or runtime.matches(child, supervisor["pid"]))
        )
        return dict(
            ref=wire.reference(self.sub),
            events=self.events,
            live=live,
            pending=self.pending(),
            boot=runtime.boot(),
        )

    def cancel(self) -> None:
        facts = evidence.replay(self.sub, self.events, self.node)
        require(
            facts["phase"] == "STARTED"
            and self.status()["live"]
            and facts["reason"] is None
            and not self.pending(),
            "CANCEL_UNVERIFIED",
            3,
        )
        self.recheck()
        policy.publish(self.folder / "cancel", encode(wire.reference(self.sub)))


def save_source(folder: Path, manifest: Record, raw: bytes) -> None:
    material = wire.unpack(manifest, raw)
    for directory in ("source", "output", "home", "tmp"):
        (folder / directory).mkdir(mode=0o700)
    for name, content in material.items():
        destination = folder / "source" / name
        destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        policy.publish(destination, content)
    runtime.sync(folder / "source")
    runtime.sync(folder)


def file_path(receipt: Receipt, name: str) -> Path:
    if name in wire.LOGS:
        return receipt.folder / name
    parent = receipt.folder / "output"
    runtime.private(parent, directory=True)
    return parent / name


def file_id(info: os.stat_result) -> str:
    return wire.h("file", physical.identity(info))


def _open(path: Path) -> int:
    runtime.private(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW") | getattr(os, "O_NONBLOCK")
    fd = os.open(path, flags)
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != runtime.uid()
        or info.st_mode & 0o077
        or file_id(info) != file_id(path.lstat())
    ):
        os.close(fd)
        raise Problem("UNSAFE_OUTPUT", 3)
    return fd


def seal(receipt: Receipt, truncated: dict[str, bool]) -> list[Record]:
    """Index checkpoints by metadata only. Never read their contents."""
    spec = receipt.sub["contract"]["inputs"]
    result = []
    budget = spec["artifact_bytes"]
    for kind, names in (
        ("log", wire.LOGS),
        ("artifact", spec["outputs"]),
        ("checkpoint", spec["checkpoints"]),
    ):
        for name in names:
            row = dict(
                name=name,
                kind=kind,
                truncated=truncated.get(name, False),
                bytes=None,
                identity=None,
                sha256=None,
                error=None,
            )
            result.append(row)
            try:
                path = file_path(receipt, name)
                with os.fdopen(_open(path), "rb") as stream:
                    info = os.fstat(stream.fileno())
                    sha = None
                    if kind != "checkpoint":
                        limit = spec["log_bytes"] if kind == "log" else budget
                        if info.st_size > limit:
                            row["error"] = "LIMIT"
                            continue
                        if kind == "artifact":
                            raw = stream.read(info.st_size + 1)
                            policy.clean(raw)
                            sha = policy.hash_bytes(raw)
                            budget -= len(raw)
                        else:
                            sha = hashlib.file_digest(stream, "sha256").hexdigest()
                    if policy.identity(info) != policy.identity(path.lstat()):
                        row["error"] = "CHANGED"
                        continue
                    row.update(bytes=info.st_size, identity=file_id(info), sha256=sha)
            except FileNotFoundError:
                row["error"] = "MISSING"
            except (UnicodeError, Problem) as exc:
                row["error"] = (
                    "UNSAFE"
                    if isinstance(exc, Problem) and exc.code != "SENSITIVE_CONTENT"
                    else "SENSITIVE"
                )
            except OSError:
                row["error"] = "IO"
    return result


def span(receipt: Receipt, request: Record) -> Record:
    codec.fields(request, "name offset prior identity")
    spec = receipt.sub["contract"]["inputs"]
    name = request["name"]
    require(type(name) is str and (name in wire.LOGS or name in spec["outputs"]), "NOT_ALLOWED", 3)
    offset = request["offset"]
    codec.integer(offset, 0, wire.STREAM)
    codec.sha(request["prior"])
    facts = evidence.replay(receipt.sub, receipt.events, receipt.node)
    sealed = next((item for item in facts["files"] if item["name"] == name), None)
    require(not sealed or not sealed["error"], "OUTPUT_UNAVAILABLE", 5)
    require(name in wire.LOGS or sealed, "NOT_TERMINAL", 3)
    path = file_path(receipt, name)
    with os.fdopen(_open(path), "rb") as stream:
        fd = stream.fileno()
        os.fsync(fd)
        info = os.fstat(fd)
        identity = file_id(info)
        require(
            offset
            <= info.st_size
            <= (spec["log_bytes"] if name in wire.LOGS else spec["artifact_bytes"])
            and (not sealed or (identity == sealed["identity"] and info.st_size == sealed["bytes"]))
            and (request["identity"] == identity or not offset and request["identity"] is None),
            "OUTPUT_CHANGED",
            5,
        )
        sha = hashlib.sha256()
        left = offset
        while left:
            chunk = stream.read(min(left, wire.CHUNK))
            require(chunk, "OUTPUT_CHANGED", 5)
            sha.update(chunk)
            left -= len(chunk)
        require(sha.hexdigest() == request["prior"], "OUTPUT_CHANGED", 5)
        raw = stream.read(min(wire.CHUNK, info.st_size - offset))
        require(
            len(raw) == min(wire.CHUNK, info.st_size - offset)
            and file_id(path.lstat()) == identity,
            "OUTPUT_CHANGED",
            5,
        )
        sha.update(raw)
        if sealed:
            while more := stream.read(wire.CHUNK):
                sha.update(more)
            require(
                sha.hexdigest() == sealed["sha256"]
                and policy.identity(info) == policy.identity(os.fstat(fd)),
                "OUTPUT_CHANGED",
                5,
            )
        return dict(
            name=name,
            identity=identity,
            offset=offset,
            prior=request["prior"],
            length=len(raw),
            sha256=policy.hash_bytes(raw),
            data=wire.b64(raw),
            available=info.st_size,
        )
