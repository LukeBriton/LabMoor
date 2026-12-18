"""One-page, one-process pairing on the operator's private filesystem."""

from __future__ import annotations

import hmac
import os
import re
import threading
import time
from pathlib import Path
from secrets import token_hex

from ..private import Problem, require
from ..snapshot import policy

PAIR_SECONDS = 180
SESSION_SECONDS = 8 * 3600


class Session:
    def __init__(self, home: Path, origin: str) -> None:
        require(re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}", origin), "INVALID_ORIGIN")
        self.lock = threading.Lock()
        self._code: str | None = token_hex(32)
        self._bearer: str | None = None
        self.deadline = time.monotonic() + PAIR_SECONDS
        self.launcher = policy.folder(home.absolute(), "research", "sessions") / (
            "open-" + token_hex(8) + ".html"
        )
        # No bearer or pairing secret in shell arguments, HTTP paths or console history.
        content = (
            '<!doctype html><html lang="zh"><meta charset="utf-8">'
            '<meta name="referrer" content="no-referrer"><title>LabMoor</title>'
            "<p>LabMoor · 正在连接本机工作台</p>"
            f'<script>location.replace("{origin}/#pair={self._code}")</script></html>'
        ).encode()
        require(not os.path.lexists(self.launcher), "CONFLICT", 5)
        policy.publish(self.launcher, content)
        self._identity = policy.identity(policy.plain(self.launcher))
        self._sha = policy.hash_bytes(content)

    def _retire(self) -> None:
        self._code = None
        try:
            if (
                policy.identity(policy.plain(self.launcher)) == self._identity
                and policy.hash_bytes(policy.stable(self.launcher, 4096)) == self._sha
            ):
                self.launcher.unlink()
        except (OSError, Problem):
            # Never remove an uncertain replacement. Any leftover code is already inactive.
            pass

    def pair(self, code: object) -> str:
        with self.lock:
            if time.monotonic() >= self.deadline:
                self._retire()
                raise Problem("PAIRING_EXPIRED", 3)
            require(
                isinstance(code, str)
                and re.fullmatch("[0-9a-f]{64}", code)
                and self._code
                and hmac.compare_digest(self._code, code),
                "PAIRING_DENIED",
                3,
            )
            self._retire()
            self._bearer = token_hex(32)
            self.deadline = time.monotonic() + SESSION_SECONDS
            return self._bearer

    def verify(self, header: str) -> None:
        with self.lock:
            require(
                self._bearer
                and time.monotonic() < self.deadline
                and header.isascii()
                and hmac.compare_digest(header, "Bearer " + self._bearer),
                "SESSION_REQUIRED",
                3,
            )

    def expire(self) -> None:
        with self.lock:
            if self._code and time.monotonic() >= self.deadline:
                self._retire()

    def close(self) -> None:
        with self.lock:
            if self._code:
                self._retire()
            self._bearer = None
            self.deadline = 0
