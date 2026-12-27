"""Operator-only review and control for one bound installation. No new remote surface."""

from __future__ import annotations

import threading
from pathlib import Path

from .. import __version__, operator_limits
from ..execution import codec
from ..private import Problem, Record, digest, local_file, require
from . import API, SCHEMA, TARGET, backup, client, identity, lifecycle, records, store

REVIEW = "REVIEW_REQUIRED"


def _actions(status: str, mode: str) -> list[str]:
    if status == "STOPPED":
        return ["start"]
    if status == "UNCONFIRMED":
        return ["recover"]
    if status != "ONLINE" or mode == "STOPPING":
        return []
    return [
        "open",
        "pair",
        *{
            "RUNNING": ["pause", "drain"],
            "DRAINING": ["pause", "resume"],
            "PAUSED": ["resume", "drain"],
        }[mode],
        "stop",
    ]


def _paths(*paths: Path) -> list[str]:
    # The backup core separately enforces private roots and checks for links and overlap.
    return [str(local_file(path).absolute()) for path in paths]


class Center:
    """Reviews are single use within this window. All final checks run at the operation."""

    def __init__(self, home: Path, controller: str, report: Record):
        self._root = identity.load(home)
        require(self._root.id == controller, "CONTROLLER_CHANGED", 3)
        codec.sha(report.get("wheel_sha256"))
        require(
            report.get("ok") is True
            and report.get("controller_tag") == controller[:16]
            and report.get("version") == __version__
            and report.get("api") == API
            and report.get("target") == TARGET
            and report.get("schema") == SCHEMA
            and report.get("build") == identity.build(),
            "INCOMPATIBLE",
            3,
        )
        self._wheel = str(report["wheel_sha256"])
        self._lock = threading.Lock()
        self._reviews: dict[str, tuple[str, str, Record]] = {}

    @property
    def home(self) -> Path:
        return self._root.home

    def _bound(self) -> None:
        require(identity.load(self.home) == self._root, "CONTROLLER_CHANGED", 3)

    def _issue(self, name: str, inputs: object, proof: Record) -> str:
        ticket = digest([name, identity.new_id(), inputs, proof])
        self._reviews[name] = (ticket, digest(inputs), proof)
        return ticket

    def _take(self, name: str, inputs: object, ticket: str) -> Record:
        current = self._reviews.pop(name, None)
        if current is None or current[:2] != (ticket, digest(inputs)):
            raise Problem(REVIEW, 3)
        self._bound()
        return current[2]

    def _status(self) -> Record:
        self._bound()
        try:
            live = client.call(self.home, "health", {})
        except Problem as exc:
            if exc.status != 4:
                raise
            return store.offline(self._root, reviewed=True)
        require(
            live["controller"] == self._root.id
            and live["schema"] == SCHEMA
            and live["api"] == API
            and live["target"] == TARGET,
            "CONTROLLER_CHANGED",
            3,
        )
        matched = live["build"] == identity.build() and live["version"] == __version__
        return dict(live, service="ONLINE" if matched else "DIFFERENT_BUILD")

    def overview(self) -> Record:
        with self._lock:
            self._reviews.pop("control", None)
            state = self._status()
            actions = _actions(state["service"], state["mode"])
            counts = {name: state["counts"].get(name, 0) for name in records.STATES}
            return dict(
                at=codec.now(),
                controller_tag=self._root.id[:16],
                version=__version__,
                api=API,
                schema=SCHEMA,
                build=identity.build(),
                wheel_sha256=self._wheel,
                service=state["service"],
                mode=state["mode"],
                capacity=operator_limits.current(self.home, cpu=True)["workers"]
                or self._root.capacity,
                counts=counts,
                actions=actions,
                ticket=self._issue("control", None, state),
            )

    def control(self, action: str, ticket: str) -> Record:
        with self._lock:
            expected = self._take("control", None, ticket)
            require(action in _actions(expected["service"], expected["mode"]), REVIEW, 3)
            if action in ("start", "recover"):
                result = lifecycle.start(self.home, expected=expected["review"])
                require(
                    result["controller"] == self._root.id and result["build"] == identity.build(),
                    "START_UNCONFIRMED",
                    4,
                )
            elif action == "stop":
                lifecycle.stop(self.home, expected=expected)
            elif action in ("open", "pair"):
                result = lifecycle.open_page(
                    self.home, browser=True, expected=expected, reuse=action == "open"
                )
                return dict(action=action, **result)
            else:
                lifecycle.reviewed(self.home, action, expected)
            return dict(action=action)

    def inspect(self, home: Path) -> Record:
        with self._lock:
            self._reviews.pop("export", None)
            self._bound()
            info = backup.inspect(home)
            return dict(info, ticket=self._issue("export", _paths(home), info))

    def export(self, home: Path, output: Path, ticket: str) -> Record:
        with self._lock:
            expected = self._take("export", _paths(home), ticket)
            return backup.export(home, output, expected=expected["ticket"])

    def verify(self, file: Path, sha256: str) -> Record:
        with self._lock:
            self._reviews.pop("restore", None)
            self._bound()
            return backup.verify(file, sha256)

    def rehearse(self, file: Path, sha256: str, target: Path) -> Record:
        with self._lock:
            self._reviews.pop("restore", None)
            self._bound()
            info = backup.restore(target, file, sha256, dry_run=True)
            args = [sha256, *_paths(file, target)]
            return dict(info, ticket=self._issue("restore", args, info))

    def restore(self, file: Path, sha256: str, target: Path, ticket: str) -> Record:
        with self._lock:
            self._take("restore", [sha256, *_paths(file, target)], ticket)
            return backup.restore(target, file, sha256, dry_run=False)
