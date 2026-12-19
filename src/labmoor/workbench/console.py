"""Foreground workbench control. Accept one literal line only on the attached local terminal."""

from __future__ import annotations

import os
import sys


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

    def line(self, char: str) -> bool:
        """Keep only a parser state. Discard arbitrary input without storing or echoing it."""
        if char in ("\r", "\n"):
            found = self._state == "request"
            self._state = ""
            return found
        self._state = "request" if not self._state and char in ("r", "R") else "discard"
        return False

    def requested(self) -> bool:
        if not self.enabled:
            return False
        try:
            if not os.isatty(0):
                self.enabled = False
                return False
            request = False
            if sys.platform == "win32":
                import msvcrt

                for _ in range(128):
                    if not msvcrt.kbhit():
                        break
                    request |= self.line(msvcrt.getwch())
            else:
                import select

                if os.tcgetpgrp(0) == os.getpgrp() and select.select([0], [], [], 0)[0]:
                    raw = os.read(0, 128)
                    if not raw:
                        self.enabled = False
                    for byte in raw:
                        request |= self.line(chr(byte))
            return request
        except (OSError, ValueError):
            self.enabled = False
            return False
