"""Single-slot, non-authorizing notifications to a foreground research workbench."""

from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex

from ..controller import identity
from ..private import Problem, digest, local_file, require
from ..research import compatibility
from ..snapshot import policy

WINDOW_NS = 4_000_000_000
BUSY = "CONTROLLER_BUSY"
MISSING = "BROWSER_NOT_REMEMBERED"
FAILED = "BROWSER_OPEN_FAILED"
OPENED = "OPENED"
LIMIT = 192
PROTOCOL = b"labmoor-revisit-1 "
ERRORS = (OSError, Problem, ValueError, RuntimeError)


def _scope(home: Path) -> str:
    return digest([str(home), compatibility.identity(home), identity.build()])


def _folder(home: Path) -> Path:
    folder = home / "research" / "sessions"
    policy.tree(folder)
    identity.private(folder, directory=True)
    return folder


@dataclass(frozen=True)
class Note:
    path: Path
    stamp: tuple[int, ...]
    data: bytes

    @classmethod
    def read(cls, path: Path) -> Note:
        policy.tree(path.parent)
        identity.private(path.parent, directory=True)
        identity.private(path)
        before = policy.identity(policy.plain(path))
        data = policy.stable(path, LIMIT)
        require(policy.identity(policy.plain(path)) == before, BUSY, 3)
        return cls(path, before, data)

    @classmethod
    def create(cls, path: Path, data: bytes) -> Note:
        # Exclusive creation keeps even concurrent clients from overwriting each other.
        policy.tree(path.parent)
        identity.private(path.parent, directory=True)
        descriptor = os.open(
            path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            own = os.fstat(stream.fileno())
        note = cls.read(path)
        require(note.stamp[:2] == (own.st_dev, own.st_ino) and note.data == data, BUSY, 3)
        return note

    def current(self) -> bool:
        return self == self.read(self.path)

    def remove(self) -> None:
        with suppress(*ERRORS):
            if self.current():
                self.path.unlink()


def _address(home: Path) -> tuple[Path, bytes]:
    key = _scope(home)
    return _folder(home) / ("visit-" + key + ".active"), PROTOCOL + key.encode() + b" "


def _instance(note: Note, prefix: bytes) -> str:
    raw = note.data.removeprefix(prefix)
    require(note.data.startswith(prefix) and re.fullmatch(rb"[a-f0-9]{32}", raw), BUSY, 3)
    return raw.decode("ascii")


def _request(marker: Note, instance: str) -> Path:
    return marker.path.with_name("visit-" + instance + ".ask")


def _reply(marker: Note, nonce: str) -> Path:
    return marker.path.with_name("visit-" + nonce + ".reply")


def _answer(request: Note, status: str) -> bytes:
    return request.data + b" " + status.encode("ascii")


class Inbox:
    """One owner, elected by the existing workbench lock. No commands or URLs on disk."""

    def __init__(self, home: Path):
        self.home = home
        path, self.prefix = _address(home)
        if os.path.lexists(path):
            previous = Note.read(path)
            _instance(previous, self.prefix)
            previous.remove()
        self.instance = token_hex(16)
        self.last = time.monotonic_ns()
        self.marker = Note.create(path, self.prefix + self.instance.encode("ascii"))
        self.slot = _request(self.marker, self.instance)
        self.reply: Note | None = None
        self.processed: Note | None = None

    def poll(self, visit: Callable[[], str]) -> None:
        """The accept loop owns delivery. Invalid or partial data must not interrupt it."""
        with suppress(*ERRORS):
            if self.reply and (
                not os.path.lexists(self.slot) or time.monotonic_ns() - self.last >= WINDOW_NS
            ):
                self.reply.remove()
                self.reply = None
            if not os.path.lexists(self.slot):
                return
            note = Note.read(self.slot)
            match = re.fullmatch(rb"([a-f0-9]{32}) ([a-f0-9]{32}) ([1-9][0-9]{0,19})\n", note.data)
            if not match or match[1] != self.instance.encode():
                return
            issued = int(match[3])
            now = time.monotonic_ns()
            if now < issued or now - issued >= WINDOW_NS:
                note.remove()
                return
            if issued <= self.last:
                return
            require(self.marker.current() and _address(self.home)[0] == self.marker.path, BUSY, 3)
            require(note.current() and time.monotonic_ns() - issued < WINDOW_NS, BUSY, 3)
            # Consume before invoking the OS, including failed or lost replies.
            self.last = issued
            if self.reply:
                self.reply.remove()
                self.reply = None
            self.processed = note
            result = visit()
            require(result in (OPENED, FAILED, MISSING), BUSY, 3)
            if time.monotonic_ns() - issued < WINDOW_NS and note.current():
                path = _reply(self.marker, match[2].decode("ascii"))
                self.reply = Note.create(path, _answer(note, result))

    def close(self) -> None:
        self.marker.remove()
        if self.reply:
            self.reply.remove()
        if self.processed:
            self.processed.remove()


@contextmanager
def listening(home: Path, enabled: bool) -> Iterator[Inbox | None]:
    inbox = None
    if enabled:
        with suppress(*ERRORS):
            inbox = Inbox(home)
    try:
        yield inbox
    finally:
        if inbox:
            inbox.close()


def _send(home: Path, expected: str | None) -> str:
    path, prefix = _address(home)
    if expected is not None:
        require(compatibility.identity(home) == expected, "CONTROLLER_CHANGED", 3)
    marker = Note.read(path)
    instance = _instance(marker, prefix)
    nonce = token_hex(16)
    issued = time.monotonic_ns()
    request = Note.create(
        _request(marker, instance),
        f"{instance} {nonce} {issued}\n".encode("ascii"),
    )
    try:
        reply = _reply(marker, nonce)
        while time.monotonic_ns() - issued < WINDOW_NS:
            require(marker.current(), BUSY, 3)
            if os.path.lexists(reply):
                # The producer may be between exclusive open and the single fixed write.
                response = None
                with suppress(OSError, Problem):
                    response = Note.read(reply)
                if response and response.data:
                    require(_address(home)[0] == path and request.current(), BUSY, 3)
                    for status in (OPENED, MISSING, FAILED):
                        if response.data == _answer(request, status):
                            return status
                    raise Problem(BUSY, 3)
            time.sleep(0.04)
        raise Problem(BUSY, 3)
    finally:
        request.remove()


def revisit(home: Path, *, expected: str | None = None) -> None:
    """Request a clean open in the original process. Never fall back to starting a server."""
    try:
        result = _send(local_file(home).absolute(), expected)
    except ERRORS as exc:
        result = (
            "CONTROLLER_CHANGED"
            if isinstance(exc, Problem) and exc.code == "CONTROLLER_CHANGED"
            else BUSY
        )
    if result == OPENED:
        return
    if result == MISSING:
        hint = (
            "Use Remember this browser on the original page, or R + Enter in the "
            "original terminal to pair again and revoke other tabs."
        )
    elif result == FAILED:
        hint = "Open the clean address printed in the original terminal in the remembered browser."
    else:
        hint = "Check the original workbench and terminal. Use O + Enter there to return."
    print(hint, file=sys.stderr, flush=True)
    raise Problem(result, 3)
