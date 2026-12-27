"""One-use, installation-bound decisions for the research desktop."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex

from .. import __version__, installation
from ..private import Problem, Record, local_file, require
from . import channel, managed


@dataclass(frozen=True)
class _Review:
    ticket: str
    state: Record
    marker: str
    actions: tuple[str, ...]


def _actions(status: Record) -> tuple[str, ...]:
    if status["service"] in ("STALE", "STOPPED"):
        return ("start",)
    require(status["service"] == "ONLINE", "SERVICE_UNAVAILABLE", 4)
    access = ("revisit", "address") if status["remembered"] else ()
    return (*access, "pair", "stop")


class Center:
    """Only a successful refresh grants one local decision, consumed even on failure."""

    def __init__(self, app: Path, pin: str) -> None:
        self.app = local_file(app).absolute()
        self.pin = pin
        self.lock = threading.Lock()
        self._pending: _Review | None = None
        self._owner = self._verify()

    def _verify(self) -> channel.Scope:
        link = installation.binding(self.app, self.pin)
        require(link["format"] == "local-3", "INCOMPATIBLE", 3)
        installation.package(self.app, link["wheel"], link["sha256"])
        return channel.scope(Path(link["home"]), link["controller"])

    def _read(self) -> _Review:
        owner = self._verify()
        require(owner == self._owner, "CONTROLLER_CHANGED", 3)
        prior = channel.fingerprint(channel.endpoint(owner))
        state = managed.run(owner.home, "status", expected=owner.controller)
        require(
            state["controller_tag"] == owner.controller[:16]
            and state["build"] == owner.build
            and channel.fingerprint(channel.endpoint(owner)) == prior,
            "REVIEW_REQUIRED",
            3,
        )
        return _Review(token_hex(32), state, prior, _actions(state))

    def limits_home(self) -> Path:
        with self.lock:
            self._pending = None
            require(self._verify() == self._owner, "CONTROLLER_CHANGED", 3)
            return self._owner.home

    def overview(self) -> Record:
        with self.lock:
            self._pending = None
            item = self._read()
            self._pending = item
            return dict(
                item.state,
                actions=list(item.actions),
                ticket=item.ticket,
                version=__version__,
            )

    def control(self, action: str, ticket: str) -> Record:
        with self.lock:
            prior, self._pending = self._pending, None
            if prior is None or type(ticket) is not str or prior.ticket != ticket:
                raise Problem("REVIEW_REQUIRED", 3)
            require(type(action) is str and action in prior.actions, "REVIEW_REQUIRED", 3)
            fresh = self._read()
            require(
                fresh.state == prior.state
                and fresh.marker == prior.marker
                and action in fresh.actions,
                "REVIEW_REQUIRED",
                3,
            )
            return managed.reviewed(self._owner, action, fresh.state, fresh.marker)
