"""Finite, user-driven transfers. A grant cannot be resumed after the reader is lost."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .. import state
from ..execution import codec
from ..private import Problem, Record, digest, require
from ..scheduling import spec
from . import access, actions, control, records, results


@dataclass
class Series:
    grant: str
    scope: str
    expected: str
    ticket: str
    run: str
    mode: str
    names: list[str]
    until: datetime
    deadline: float
    rounds: int
    interval: int
    count: int = 0
    total: int = 0
    after: float = 0.0

    def expired(self) -> bool:
        return state.now() >= self.until or time.monotonic() >= self.deadline

    def view(self, outcome: str) -> Record:
        return dict(
            run=self.run,
            mode=self.mode,
            completed=self.count,
            rounds=self.rounds,
            bytes=self.total,
            ticket=self.ticket if outcome == "CONTINUE" else None,
            interval=self.interval,
            expires=self.until.isoformat(),
            outcome=outcome,
        )

    def advance(self, home: Path) -> str:
        require(not self.expired() and self.count < self.rounds, "SERIES_EXPIRED", 3)
        require(time.monotonic() >= self.after, "SERIES_EARLY", 3)
        previous = control.existing(home, self.run)[1]
        require(self.expected == digest(previous), "REVIEW_REQUIRED", 3)
        entry = control.read_round(
            home, self.run, self.grant, self.scope, self.names, self.expected, self.count
        )
        self.count += 1
        self.expected = digest(entry)
        copies = entry["copies"]
        self.total += sum(
            copies[n]["offset"] - previous["copies"].get(n, {}).get("offset", 0) for n in self.names
        )
        self.names = [n for n in self.names if not copies[n]["verified"]]
        status = entry["status"]
        if not self.names:
            return "VERIFIED"
        if self.mode == "follow":
            if entry["phase"] in records.DONE:
                return "TERMINAL"
            if (
                status["execution"] != "RUNNING"
                or status["reason"]
                or status["pending"]
                or entry["cancel"]
            ):
                return "RECONCILE"
        if self.count >= self.rounds:
            return "LIMIT"
        self.after = time.monotonic() + self.interval
        if (
            self.after >= self.deadline
            or state.now() + timedelta(seconds=self.interval) >= self.until
        ):
            return "EXPIRED"
        return "CONTINUE"


class Reader:
    """An adapter owns exactly one reader and must explicitly request every next step."""

    def __init__(self, home: Path):
        self.home = home
        self.lock = threading.Lock()
        self.current: Series | None = None
        self.closed = False

    def _end(self) -> None:
        if self.current:
            old, self.current = self.current, None
            access.revoke(self.home, old.grant)

    def start(self, review: Record, approval: actions.Decision) -> Record:
        req = review["request"]
        require(req["operation"] in results.SERIES, "INVALID_READ", 3)
        with self.lock:
            require(not self.closed, "SERIES_CLOSED", 3)
            detail = req["details"]
            budget = detail["window"]
            now = state.now()
            until = now + timedelta(seconds=budget["seconds"])
            if approval.expires:
                until = min(until, spec.timestamp(approval.expires) - timedelta(seconds=95))
            require(until > now, "INSUFFICIENT_WINDOW", 3)
            grant = actions.consume(self.home, review, approval)
            try:
                # An explicit replacement retires any idle reader from this adapter.
                self._end()
                self.current = Series(
                    grant=grant,
                    scope=req["scope"],
                    expected=detail["state"],
                    ticket=codec.identifier(),
                    run=detail["run"],
                    mode=req["operation"],
                    names=list(req["args"]["names"]),
                    until=until,
                    deadline=time.monotonic() + (until - now).total_seconds(),
                    rounds=budget["rounds"],
                    interval=budget["interval"],
                )
                return self.current.view("CONTINUE")
            except BaseException:
                access.revoke(self.home, grant)
                raise

    def step(self, ticket: str, *, stop: bool = False) -> Record:
        codec.uuid(ticket)
        with self.lock:
            item = self.current
            if not item or ticket != item.ticket:
                raise Problem("SERIES_CLOSED", 3)
            outcome = "STOPPED"
            try:
                if not stop:
                    outcome = item.advance(self.home)
                if outcome == "CONTINUE":
                    item.ticket = codec.identifier()
                return item.view(outcome)
            finally:
                if outcome != "CONTINUE":
                    self._end()

    def expire(self) -> None:
        # Never stall the HTTP accept loop behind a transport request.
        if self.lock.acquire(blocking=False):
            try:
                if self.current and self.current.expired():
                    self._end()
            finally:
                self.lock.release()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self._end()
