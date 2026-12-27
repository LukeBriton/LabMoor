"""Private pairing and optional browser return bound to one workbench process."""

from __future__ import annotations

import hmac
import os
import re
import threading
import time
from pathlib import Path
from secrets import token_bytes, token_hex

from ..private import Problem, Record, require
from ..snapshot import policy

PAIR_SECONDS = 180
SESSION_SECONDS = 8 * 3600
CHALLENGE_SECONDS = 30
CHALLENGES = 8
RENEW_BEFORE = 120


class Session:
    def __init__(self, home: Path, origin: str) -> None:
        require(re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}", origin), "INVALID_ORIGIN")
        self.lock = threading.Lock()
        self._code: str | None = token_hex(32)
        self._bearer: str | None = None
        self._binding: str | None = None
        self._return_key: bytes | None = None
        self._challenges: dict[str, float] = {}
        self._previous: str | None = None
        self._previous_until = 0.0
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

    def pending(self) -> tuple[Path, str]:
        """Identify the original, unconsumed launch page for a local desktop client."""
        with self.lock:
            require(self._code and time.monotonic() < self.deadline, "PAIRING_EXPIRED", 3)
            require(
                policy.identity(policy.plain(self.launcher)) == self._identity
                and policy.hash_bytes(policy.stable(self.launcher, 4096)) == self._sha,
                "MANAGEMENT_CHANGED",
                3,
            )
            return self.launcher, self._sha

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

    @staticmethod
    def _matches(value: str | None, header: str) -> bool:
        return bool(value and header.isascii() and hmac.compare_digest(header, "Bearer " + value))

    def _active(self, header: str, now: float, *, current: bool = False) -> bool:
        return (now < self.deadline and self._matches(self._bearer, header)) or (
            not current and now < self._previous_until and self._matches(self._previous, header)
        )

    def verify(self, header: str) -> None:
        with self.lock:
            require(self._active(header, time.monotonic()), "SESSION_REQUIRED", 3)

    def remembered(self) -> bool:
        with self.lock:
            return self._binding is not None

    def _clear_return(self) -> None:
        self._binding = None
        self._return_key = None
        self._challenges.clear()
        self._previous = None
        self._previous_until = 0.0

    def _renew(self, now: float) -> None:
        if now < self.deadline:
            self._previous, self._previous_until = self._bearer, self.deadline
        else:
            self._previous, self._previous_until = None, 0.0
        self._bearer = token_hex(32)
        self.deadline = now + SESSION_SECONDS

    def browser(self, body: Record, header: str) -> Record:
        """Manage a single, opt-in, process-bound return key. Never run a user action."""
        op = body.get("op")
        with self.lock:
            now = time.monotonic()
            if op in ("challenge", "resume"):
                require(not header, "INVALID_REQUEST")
                self._binding_matches(body.get("binding"))
                if op == "challenge":
                    require(body.keys() == {"op", "binding"}, "INVALID_REQUEST")
                    while len(self._challenges) >= CHALLENGES:
                        self._challenges.pop(next(iter(self._challenges)))
                    nonce = token_hex(32)
                    self._challenges[nonce] = now + CHALLENGE_SECONDS
                    return dict(nonce=nonce)
                require(body.keys() == {"op", "binding", "nonce", "proof"}, "INVALID_REQUEST")
                self._prove(body["nonce"], body["proof"], now)
                if not self._bearer or now + RENEW_BEFORE >= self.deadline:
                    self._renew(now)
                return dict(bearer=self._bearer, seconds=int(self.deadline - now))

            require(
                self._active(header, now, current=op not in ("info", "forget")),
                "SESSION_REQUIRED",
                3,
            )
            end = self.deadline if self._matches(self._bearer, header) else self._previous_until
            if op == "info":
                require(body.keys() == {"op"}, "INVALID_REQUEST")
                return dict(
                    remembered=bool(self._binding), binding=self._binding, seconds=int(end - now)
                )
            if op == "remember":
                require(body.keys() == {"op"}, "INVALID_REQUEST")
                require(self._binding is None, "BROWSER_CHANGED", 3)
                self._binding = token_hex(16)
                self._return_key = token_bytes(32)
                return dict(binding=self._binding, key=self._return_key.hex())
            require(op == "forget" and body.keys() == {"op", "binding"}, "INVALID_REQUEST")
            self._binding_matches(body["binding"])
            self._clear_return()
            self.deadline = end
            self._bearer = token_hex(32)
            return dict(bearer=self._bearer, seconds=int(self.deadline - now))

    def _binding_matches(self, value: object) -> None:
        require(
            type(value) is str
            and re.fullmatch("[0-9a-f]{32}", value)
            and self._binding
            and hmac.compare_digest(value, self._binding),
            "BROWSER_CHANGED",
            3,
        )

    def _prove(self, nonce: object, proof: object, now: float) -> None:
        if not isinstance(nonce, str) or not re.fullmatch("[0-9a-f]{64}", nonce):
            raise Problem("BROWSER_CHANGED", 3)
        until = self._challenges.pop(nonce, 0.0)
        key = self._return_key
        require(
            now < until
            and key
            and type(proof) is str
            and re.fullmatch("[0-9a-f]{64}", proof)
            and hmac.compare_digest(
                hmac.digest(
                    key,
                    f"labmoor-browser-return-1\n{self._binding}\n{nonce}".encode("ascii"),
                    "sha256",
                ).hex(),
                proof,
            ),
            "BROWSER_CHANGED",
            3,
        )

    def expire(self) -> None:
        with self.lock:
            now = time.monotonic()
            if now >= self.deadline:
                if self._code:
                    self._retire()
                self._bearer = None
            if now >= self._previous_until:
                self._previous = None
            while self._challenges and next(iter(self._challenges.values())) <= now:
                self._challenges.pop(next(iter(self._challenges)))

    def close(self) -> None:
        with self.lock:
            if self._code:
                self._retire()
            self._clear_return()
            self._bearer = None
            self.deadline = 0
