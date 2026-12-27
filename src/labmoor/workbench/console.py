"""Foreground workbench control. Accept one literal line only on the attached local terminal."""

from __future__ import annotations

import os
import sys
from enum import IntEnum


class ConsoleRequest(IntEnum):
    NONE = 0
    REPAIR = 1
    OPEN = 2


class Reopen:
    def __init__(self) -> None:
        self.enabled = False
        self._state = ""
        try:
            self.enabled = bool(
                sys.stdin is sys.__stdin__
                and sys.stdin is not None
                and sys.stdin.fileno() == 0
                and sys.stdin.isatty()
                and os.isatty(0)
            )
        except (OSError, ValueError):
            pass

    def line(self, char: str) -> ConsoleRequest:
        """Keep only a parser state. Discard arbitrary input without storing or echoing it."""
        if char in ("\r", "\n"):
            found = {"r": ConsoleRequest.REPAIR, "o": ConsoleRequest.OPEN}.get(
                self._state, ConsoleRequest.NONE
            )
            self._state = ""
            return found
        self._state = (
            char.lower() if not self._state and char in ("r", "R", "o", "O") else "discard"
        )
        return ConsoleRequest.NONE

    def requested(self) -> ConsoleRequest:
        if not self.enabled:
            return ConsoleRequest.NONE
        try:
            if not os.isatty(0):
                self.enabled = False
                return ConsoleRequest.NONE
            request = ConsoleRequest.NONE
            if sys.platform == "win32":
                import msvcrt

                for _ in range(128):
                    if not msvcrt.kbhit():
                        break
                    found = self.line(msvcrt.getwch())
                    request = request or found
            else:
                import select

                if os.tcgetpgrp(0) == os.getpgrp() and select.select([0], [], [], 0)[0]:
                    raw = os.read(0, 128)
                    if not raw:
                        self.enabled = False
                    for byte in raw:
                        found = self.line(chr(byte))
                        request = request or found
            return request
        except (OSError, ValueError):
            self.enabled = False
            return ConsoleRequest.NONE
