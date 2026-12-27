"""Private, bounded desktop control channel for one detached research workbench."""

from __future__ import annotations

import http.client
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_hex

from ..controller import client, identity
from ..execution import codec
from ..private import Problem, Record, decode, digest, encode, local_file, require
from ..research import compatibility
from ..snapshot import policy
from . import server

API = "research-workbench-1"
PATH = "/workbench/1"
LIMIT = 8192
WINDOW_NS = 10_000_000_000
ACTIONS = ("status", "initial", "revisit", "pair", "stop")
ERRORS = (
    "REVIEW_REQUIRED",
    "MANAGEMENT_CHANGED",
    "BROWSER_NOT_REMEMBERED",
    "WORKBENCH_BUSY",
    "PAIRING_EXPIRED",
    "LOCAL_IO",
)
REQUEST = API + "/request"
REPLY = API + "/response"
CHANGED = "MANAGEMENT_CHANGED"
INVALID = "INVALID_RESPONSE"
UNAVAILABLE = "SERVICE_UNAVAILABLE"
FILE = "desktop-1.runtime"


@dataclass(frozen=True)
class Scope:
    home: Path
    controller: str
    build: str
    scope: str


def scope(home: Path, expected: str | None = None) -> Scope:
    root = local_file(home).absolute()
    try:
        controller = compatibility.identity(root)
    except FileNotFoundError:
        raise Problem("CONTROLLER_MISSING", 3) from None
    require(expected is None or controller == expected, "CONTROLLER_CHANGED", 3)
    build = identity.build()
    return Scope(root, controller, build, digest([API, str(root), controller, build]))


def present(home: Path) -> bool:
    """A missing marker on a foreground root must not create files or open its ledger."""
    root = local_file(home).absolute()
    require(".." not in root.parts, "INVALID_ROOT", 3)
    policy.tree(root)
    for part in ("research", "sessions"):
        root /= part
        if not os.path.lexists(root):
            return False
        policy.plain(root, directory=True)
    return os.path.lexists(root / FILE)


@dataclass(frozen=True)
class Endpoint:
    owner: Scope
    instance: str
    launch: str
    port: int
    started: str
    key: bytes = field(repr=False)
    stamp: tuple[int, ...] = field(repr=False)

    def check(self) -> None:
        require(scope(self.owner.home) == self.owner and endpoint(self.owner) == self, CHANGED, 3)

    def state(self, remembered: bool, *, stopping: bool = False) -> Record:
        return dict(
            service="STOPPING" if stopping else "ONLINE",
            controller_tag=self.owner.controller[:16],
            build=self.owner.build,
            instance=self.instance,
            started=self.started,
            remembered=remembered,
        )


def _path(owner: Scope) -> Path:
    return owner.home / "research" / "sessions" / FILE


def endpoint(owner: Scope) -> Endpoint | None:
    if not present(owner.home):
        return None
    path = _path(owner)
    identity.private(path.parent, directory=True)
    identity.private(path)
    before = policy.identity(policy.plain(path))
    raw = policy.stable(path, 2048)
    require(policy.identity(policy.plain(path)) == before, CHANGED, 3)
    try:
        body = decode(raw)
        identity.fields(body, "api scope instance launch port started key")
        require(
            encode(body) == raw and body["api"] == API and body["scope"] == owner.scope,
            CHANGED,
            3,
        )
        port = identity.number(body["port"], 1024, 65535)
        require(port not in server.BLOCKED_PORTS, CHANGED, 3)
        codec.timestamp(body["started"])
        codec.sha(body["key"])
        return Endpoint(
            owner,
            identity.identifier(body["instance"]),
            identity.identifier(body["launch"]),
            port,
            body["started"],
            bytes.fromhex(body["key"]),
            before,
        )
    except (Problem, ValueError, OverflowError):
        raise Problem(CHANGED, 3) from None


def fingerprint(address: Endpoint | None) -> str:
    """Bind a review to the exact observed marker, without retaining its private key."""
    if address is None:
        return digest([API, None])
    return digest([API, address.owner.scope, address.instance, address.launch, address.stamp])


def publish(owner: Scope, launch: str, port: int, *, previous: str | None = None) -> Endpoint:
    """Called under the lifetime workbench lock, after verifying the original ledger."""
    path = _path(owner)
    policy.tree(path.parent)
    identity.private(path.parent, directory=True)
    require(scope(owner.home) == owner, CHANGED, 3)
    before = endpoint(owner)
    require(previous is None or previous == fingerprint(before), "REVIEW_REQUIRED", 3)
    if before:
        retire(before)
    data = dict(
        api=API,
        scope=owner.scope,
        launch=identity.identifier(launch),
        instance=identity.new_id(),
        port=port,
        started=codec.now(),
        key=token_hex(32),
    )
    policy.publish(path, encode(data))
    result = endpoint(owner)
    if result is None or result.instance != data["instance"] or result.key.hex() != data["key"]:
        raise Problem(CHANGED, 3)
    result.check()
    return result


def retire(address: Endpoint) -> None:
    """Do not unlink a replacement or take over another build after a crash."""
    for attempt in range(12):
        try:
            address.check()
            _path(address.owner).unlink()
            return
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(0.025)


def request(address: Endpoint, action: str, *, remembered: bool | None = None) -> Record:
    require(action in ACTIONS, "INVALID_REQUEST")
    body = dict(
        scope=address.owner.scope,
        instance=address.instance,
        action=action,
        nonce=identity.new_id(),
        issued=time.monotonic_ns(),
    )
    if remembered is not None:
        require(type(remembered) is bool and action in ("pair", "stop"), "INVALID_REQUEST")
        body["remembered"] = remembered
    return dict(body=body, proof=client.sign(address.key, REQUEST, body))


def _reply(address: Endpoint, packet: Record, data: bytes) -> Record:
    message = decode(data, INVALID)
    body = message.get("body")
    if not isinstance(body, dict):
        raise Problem(INVALID, 4)
    require(
        message.keys() == {"body", "proof"}
        and client.authentic(address.key, REPLY, body, message["proof"])
        and body.get("request") == packet["proof"],
        INVALID,
        4,
    )
    if body.keys() == {"request", "error"} and body["error"] in ERRORS:
        raise Problem(body["error"], 3)
    result = body.get("result")
    if not isinstance(result, dict):
        raise Problem(INVALID, 4)
    action = packet["body"]["action"]
    require(
        body.keys() == {"request", "result"} and type(result.get("remembered")) is bool,
        INVALID,
        4,
    )
    expected = address.state(result["remembered"], stopping=action == "stop")
    if action in ("initial", "pair"):
        name = result.get("launcher", "")
        require(
            type(name) is str and re.fullmatch(r"research/sessions/open-[a-f0-9]{16}\.html", name),
            INVALID,
            4,
        )
        path = address.owner.home / name
        identity.private(path)
        fingerprint = policy.hash_bytes(policy.stable(path, 4096))
        require(result.get("page") == fingerprint, INVALID, 4)
        result = dict(result)
        del result["page"]
        expected["launcher"] = name
    require(result == expected and (action != "revisit" or result["remembered"]), INVALID, 4)
    if action != "stop":
        address.check()
    return expected


def exchange(address: Endpoint, action: str, *, remembered: bool | None = None) -> Record:
    """One request. A lost response never retries a state-changing operation."""
    address.check()
    packet = request(address, action, remembered=remembered)
    connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=6)
    try:
        connection.request(
            "POST",
            PATH,
            encode(packet),
            {"Content-Type": "application/json", "X-LabMoor": "desktop"},
        )
        response = connection.getresponse()
        require(
            response.status == 200
            and not response.headers.get_all("Transfer-Encoding")
            and len(response.headers.get_all("Content-Length") or []) == 1
            and response.length is not None
            and 0 < response.length <= LIMIT,
            UNAVAILABLE,
            4,
        )
        length = response.length
        data = response.read(LIMIT + 1)
        require(len(data) == length, UNAVAILABLE, 4)
    except (OSError, http.client.HTTPException, ValueError, OverflowError) as exc:
        raise Problem(UNAVAILABLE, 4) from exc
    finally:
        connection.close()
    try:
        return _reply(address, packet, data)
    except (ValueError, OverflowError, RecursionError) as exc:
        raise Problem(INVALID, 4) from exc
    except Problem as exc:
        if exc.status == 5 or exc.code == INVALID:
            raise Problem(INVALID, 4) from exc
        raise
