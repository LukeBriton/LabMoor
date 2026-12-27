"""Hold the research workbench lock independently of a browser or terminal."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from ..controller import client, identity
from ..private import Problem, Record, decode, require
from ..research import access, compatibility, offline
from . import channel
from . import server as web

CAPACITY = 128
DENIED = "REQUEST_DENIED"


class Desktop(web.Server):
    address: channel.Endpoint

    def __init__(self, home: Path) -> None:
        self.gate = threading.Lock()
        self.stopping = threading.Event()
        self.nonces: dict[str, int] = {}
        self.first = True
        self.next_check = 0.0
        self.misses = 0
        super().__init__(home, 0, None)
        self.timeout = 0.25

    def handler(self) -> type[web.Handler]:
        return Handler

    def process_request(self, request: web.Request, client_address: Any) -> None:
        # Serialise admission with the final exclusive stop decision. A queued socket
        # can never run against the old session once the stop has been acknowledged.
        with self.gate:
            if self.stopping.is_set():
                self.shutdown_request(request)
            else:
                super().process_request(request, client_address)

    def service_actions(self) -> None:
        super().service_actions()
        now = time.monotonic()
        if now < self.next_check:
            return
        self.next_check = now + 2.0
        try:
            self.address.check()
            self.misses = 0
        except (Problem, OSError, RuntimeError, ValueError):
            self.misses += 1
            # Lost management authority. Fail closed, drain existing handlers and
            # leave any different file alone. Never signal a process by its PID.
            if self.misses >= 3:
                with self.gate:
                    self.stopping.set()

    def action(self, name: str, args: Record, authorization: str) -> Record:
        self.address.check()
        return super().action(name, args, authorization)

    def _consume(self, body: Record) -> None:
        now = time.monotonic_ns()
        nonce = identity.identifier(body["nonce"])
        issued = body["issued"]
        while self.nonces and self.nonces[next(iter(self.nonces))] <= now:
            self.nonces.pop(next(iter(self.nonces)))
        require(
            type(issued) is int
            and 0 <= now - issued < channel.WINDOW_NS
            and nonce not in self.nonces
            and len(self.nonces) < CAPACITY,
            DENIED,
            3,
        )
        self.nonces[nonce] = now + channel.WINDOW_NS

    def _operate(self, action: str, expected: bool | None) -> Record:
        require(not self.stopping.is_set(), "WORKBENCH_BUSY", 3)
        self.address.check()
        if action in ("stop", "pair"):
            with self.exclusive(in_request=True):
                require(
                    expected is None or expected is self.session.remembered(),
                    "REVIEW_REQUIRED",
                    3,
                )
                if action == "stop":
                    self.stopping.set()
                    return self.address.state(self.session.remembered(), stopping=True)
                self._replace_session()
                self.first = False
        result = self.address.state(self.session.remembered())
        if action == "revisit":
            require(result["remembered"], "BROWSER_NOT_REMEMBERED", 3)
        elif action in ("initial", "pair"):
            require(action == "pair" or self.first, "PAIRING_EXPIRED", 3)
            path, sha = self.session.pending()
            result.update(launcher=path.relative_to(self.app.home).as_posix(), page=sha)
        return result

    def control(self, raw: bytes) -> Record:
        packet = decode(raw)
        identity.fields(packet, "body proof")
        body = packet["body"]
        require(type(body) is dict, DENIED, 3)
        identity.fields(body, "scope instance action nonce issued", "remembered")
        if "remembered" in body:
            require(
                type(body["remembered"]) is bool and body["action"] in ("pair", "stop"),
                DENIED,
                3,
            )
        require(
            body["scope"] == self.address.owner.scope
            and body["instance"] == self.address.instance
            and body["action"] in channel.ACTIONS
            and client.authentic(self.address.key, channel.REQUEST, body, packet["proof"]),
            DENIED,
            3,
        )
        reply: Record = dict(request=packet["proof"])
        with self.gate:
            self._consume(body)
            try:
                reply["result"] = self._operate(body["action"], body.get("remembered"))
            except Problem as exc:
                reply["error"] = exc.code if exc.code in channel.ERRORS else channel.CHANGED
            except (OSError, RuntimeError, ValueError, sqlite3.Error):
                reply["error"] = "LOCAL_IO"
        return dict(body=reply, proof=client.sign(self.address.key, channel.REPLY, reply))


class Handler(web.Handler):
    def do_POST(self) -> None:
        if self.path != channel.PATH:
            super().do_POST()
            return
        length = self.header("Content-Length")
        if not (
            isinstance(self.server, Desktop)
            and self.trusted()
            and self.header("Content-Type") == "application/json"
            and self.header("X-LabMoor") == "desktop"
            and not any(
                key.lower()
                in {"origin", "referer", "cookie", "authorization", "proxy-authorization"}
                or key.lower().startswith("sec-fetch-")
                for key in self.headers
            )
            and re.fullmatch("[1-9][0-9]{0,3}", length)
            and int(length) <= channel.LIMIT
        ):
            self.reply(403, dict(error=DENIED))
            return
        try:
            raw = self.rfile.read(int(length))
            require(len(raw) == int(length), DENIED, 3)
            response = self.server.control(raw)
        except (Problem, OSError, ValueError, TypeError, RecursionError, OverflowError):
            self.reply(403, dict(error=DENIED))
            return
        self.reply(200, response)


def _bind(home: Path) -> Desktop:
    for _ in range(web.MAX_BINDS - 1):
        try:
            return Desktop(home)
        except Problem as exc:
            if exc.code != "BROWSER_PORT_BLOCKED":
                raise
    return Desktop(home)


@contextmanager
def listening(
    owner: channel.Scope, launch: str, *, previous: str | None = None
) -> Iterator[Desktop]:
    """Only the original workbench owns admission. Do not keep a writer lock while online."""
    root = owner.home
    identity.identifier(launch)
    require(channel.scope(root) == owner, channel.CHANGED, 3)
    with access.local_lock(root, "workbench"):
        with access.local_lock(root, "writer"):
            compatibility.standalone(root)
            with offline.view(root) as db:
                compatibility.inspect(db)
            require(channel.scope(root) == owner, channel.CHANGED, 3)
            mark = channel.endpoint(owner)
            require(previous is None or channel.fingerprint(mark) == previous, "REVIEW_REQUIRED", 3)
        server = _bind(root)
        address = None
        try:
            address = channel.publish(owner, launch, server.server_port, previous=previous)
            server.address = address
            yield server
        finally:
            # Close listening socket and drain admitted requests before invalidating
            # the session. The workbench lock is released last, including on errors.
            server.server_close()
            server.session.close()
            server.app.reader.close()
            if address:
                with suppress(OSError, Problem):
                    channel.retire(address)


def serve(
    home: Path, controller: str, build: str, launch: str, *, previous: str | None = None
) -> None:
    owner = channel.scope(home, controller)
    require(owner.build == build, channel.CHANGED, 3)
    with listening(owner, launch, previous=previous) as server:
        while not server.stopping.is_set():
            server.handle_request()
            server.service_actions()
