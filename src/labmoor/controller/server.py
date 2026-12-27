"""Authenticated local service. Browser pairing and IPC use separate entry points and lifetimes."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager

from ..private import Problem, Record, decode, encode, require
from ..research.exposure import code
from ..workbench import server as web
from ..workbench.pairing import Session
from . import API, client, file_preview, operations, store
from .identity import OPERATOR, fields, identifier
from .store import Store

WINDOW = 30
BURST = 128


class Local(web.Server):
    def __init__(self, service: Store):
        self.service = service
        self.guard = threading.Lock()
        self.previews = file_preview.Previews()
        self.nonces: dict[str, float] = {}
        self.calls: deque[float] = deque()
        super().__init__(service.root.home, 0, None)
        self.session.close()
        self.timeout = 0.2

    def service_actions(self) -> None:
        super().service_actions()
        if self.guard.acquire(blocking=False):
            try:
                self.previews.expire()
            finally:
                self.guard.release()

    def handler(self) -> type[web.Handler]:
        return Handler

    def asset(self, name: str) -> bytes:
        data = super().asset(name)
        if name == "index.html":
            return data.replace(b'src="/app.js"', b'src="/controller.js"')
        return data

    def capacity(self) -> None:
        now = time.monotonic()
        while self.calls and self.calls[0] < now - 1:
            self.calls.popleft()
        require(len(self.calls) < BURST, "RATE_LIMIT", 4)
        self.calls.append(now)

    def action(self, name: str, args: Record, authorization: str) -> Record:
        with self.guard:
            self.session.verify(authorization)
            self.capacity()
            if type(name) is str and name in file_preview.ACTIONS:
                require(not self.service.stopping.is_set(), "SERVICE_STOPPING", 4)
                result = self.previews.handle(name, args)
                self.session.verify(authorization)
                return result
            return operations.handle(self.service, name, args)

    def open_page(self, args: Record, *, action: str = "open") -> Record:
        require(action in ("open", "reopen", "revisit"), "INVALID_REQUEST")
        if action == "open":
            fields(args, "", "expected_mode")
        else:
            fields(args, "expected_mode")
        with self.guard, self.service.lock:
            require(not self.service.stopping.is_set(), "SERVICE_STOPPING", 4)
            if "expected_mode" in args:
                with self.service.transaction() as db:
                    require(store.mode(db) == args["expected_mode"], "REVIEW_REQUIRED", 3)
            if action != "open" and self.session.remembered():
                return dict(remembered=True)
            require(action != "revisit", "BROWSER_NOT_REMEMBERED", 3)
            replacement = Session(self.service.root.home, self.origin)
            self.session.close()
            self.session = replacement
            self.previews.clear()
            path = replacement.launcher.relative_to(self.service.root.home)
            return dict(launcher=path.as_posix())

    def rpc(self, raw: bytes) -> Record:
        packet = decode(raw)
        fields(packet, "body proof")
        body = packet["body"]
        require(type(body) is dict, "INVALID_REQUEST")
        fields(body, "api controller instance actor nonce issued action args")
        root = self.service.root
        require(
            body["api"] == API
            and body["controller"] == root.id
            and body["instance"] == self.service.instance
            and type(body["issued"]) is int
            and abs(time.time() - body["issued"]) <= WINDOW
            and type(body["action"]) is str
            and type(body["args"]) is dict,
            "INCOMPATIBLE",
            3,
        )
        actor = body["actor"]
        secret = root.key(actor)
        require(client.authentic(secret, "request", body, packet["proof"]), "GRANT_DENIED", 3)
        nonce = identifier(body["nonce"])
        reply: Record = dict(request=packet["proof"])
        try:
            with self.guard:
                self.capacity()
                now = time.monotonic()
                while self.nonces and self.nonces[next(iter(self.nonces))] < now:
                    self.nonces.pop(next(iter(self.nonces)))
                require(nonce not in self.nonces, "DUPLICATE_MESSAGE", 3)
                self.nonces[nonce] = now + 2 * WINDOW + 1
            if body["action"] in ("open", "reopen", "revisit") and actor == OPERATOR:
                result = self.open_page(body["args"], action=body["action"])
            else:
                result = operations.handle(self.service, body["action"], body["args"], actor)
            reply["result"] = result
        except Problem as exc:
            reply.update(error=code(exc.code), status=exc.status)
        except (ValueError, TypeError, OverflowError, RecursionError):
            reply.update(error="INVALID_REQUEST", status=2)
        except (OSError, sqlite3.Error, RuntimeError):
            reply.update(error="LOCAL_IO", status=5)
        require(len(encode(reply)) < client.MAX_FRAME - 128, "RESPONSE_LIMIT", 5)
        return dict(body=reply, proof=client.sign(secret, "response", reply))


class Handler(web.Handler):
    def do_POST(self) -> None:
        if self.path != client.PATH:
            super().do_POST()
            return
        length = self.header("Content-Length")
        if not (
            self.trusted()
            and self.header("X-LabMoor") == "ipc"
            and self.header("Content-Type") == "application/json"
            and not any(
                self.headers.get_all(name)
                for name in (
                    "Origin",
                    "Cookie",
                    "Sec-Fetch-Site",
                    "Referer",
                    "Authorization",
                )
            )
            and re.fullmatch("[1-9][0-9]{0,5}", length)
            and int(length) <= client.MAX_FRAME
            and isinstance(self.server, Local)
        ):
            self.reply(403, dict(error="REQUEST_DENIED"))
            return
        try:
            raw = self.rfile.read(int(length))
            require(len(raw) == int(length), "INVALID_REQUEST")
            packet = self.server.rpc(raw)
        except (
            Problem,
            OSError,
            ValueError,
            TypeError,
            RuntimeError,
            RecursionError,
            OverflowError,
        ):
            self.reply(403, dict(error="REQUEST_DENIED"))
            return
        self.reply(200, packet)


@contextmanager
def listening(service: Store) -> Iterator[Local]:
    for attempt in range(web.MAX_BINDS):
        try:
            server = Local(service)
        except Problem as exc:
            if exc.code != "BROWSER_PORT_BLOCKED" or attempt + 1 >= web.MAX_BINDS:
                raise
        else:
            break
    with server:
        try:
            yield server
        finally:
            with server.guard:
                server.session.close()
                server.previews.clear()
            server.app.reader.close()
