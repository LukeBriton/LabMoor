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
from . import access, actions, control, offline, records
from .object_transfer import Download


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
        plan, previous = control.existing(home, self.run)
        require(self.expected == digest(previous), "REVIEW_REQUIRED", 3)
        if self.mode == "follow" and records.describe(plan, previous)["observation"] != "FRESH":
            return "RECONCILE"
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
        self.current: Series | Download | None = None
        self.closed = False

    def _end(self, outcome: str = "STOPPED", error: str | None = None) -> None:
        if self.current:
            old, self.current = self.current, None
            access.revoke(self.home, old.grant)
            if isinstance(old, Download) and outcome != "VERIFIED":
                action = "PAUSED" if outcome == "STOPPED" else outcome
                try:
                    old.note(self.home, action, error)
                except Problem as exc:
                    # Idle expiry must not stop the accept loop on another client's write.
                    # The grant is revoked and the last committed range remains authoritative.
                    if outcome != "EXPIRED" or exc.code != "CONTROLLER_BUSY":
                        raise

    def start(self, review: Record, approval: actions.Decision) -> Record:
        req = review["request"]
        require(req["operation"] in actions.SERIES, "INVALID_READ", 3)
        with self.lock:
            require(not self.closed, "SERIES_CLOSED", 3)
            require(not isinstance(self.current, Download), "SERIES_ACTIVE", 3)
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
                if req["operation"] == "download":
                    self.current = Download(
                        grant=grant,
                        scope=req["scope"],
                        expected=detail["state"],
                        ticket=codec.identifier(),
                        run=detail["run"],
                        key=detail["key"],
                        prior=detail["prior"],
                        until=until,
                        deadline=time.monotonic() + (until - now).total_seconds(),
                        rounds=budget["rounds"],
                        budget=budget["bytes"],
                        offset=detail["offset"],
                        size=detail["item"]["bytes"],
                        command=detail["command"],
                    )
                    return self.current.view("CONTINUE")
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
            error = None
            try:
                if not stop:
                    outcome = item.advance(self.home)
                if outcome == "CONTINUE":
                    # An in-flight read can finish after revocation. Keep its committed bytes,
                    # but do not issue another ticket.
                    with offline.view(self.home) as db:
                        row = db.execute(
                            "SELECT revoked FROM research_grants WHERE id=?", (item.grant,)
                        ).fetchone()
                    require(row, "NOT_AUTHORIZED", 3)
                    if row[0] is not None:
                        outcome = "STOPPED"
                    else:
                        item.ticket = codec.identifier()
                return item.view(outcome)
            except BaseException as exc:
                error = exc.code if isinstance(exc, Problem) else "LOCAL_ERROR"
                outcome = "EXPIRED" if error == "SERIES_EXPIRED" else "FAILED"
                if outcome == "EXPIRED":
                    error = None
                raise
            finally:
                if outcome != "CONTINUE":
                    self._end(outcome, error)

    def expire(self) -> None:
        # Never stall the HTTP accept loop behind a transport request.
        if self.lock.acquire(blocking=False):
            try:
                if self.current and self.current.expired():
                    self._end("EXPIRED")
            finally:
                self.lock.release()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self._end()
