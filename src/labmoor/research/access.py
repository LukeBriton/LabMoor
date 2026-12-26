"""Local, expiring authority and per-connection intent in the controller ledger."""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from secrets import token_hex

from .. import observations, state, transport
from ..execution import codec, controller, ledger
from ..inventory import Host
from ..private import Problem, Record, decode, digest, encode, require, write
from ..scheduling import spec, store
from ..snapshot import policy

INSPECT = frozenset({"observe", "survey", "measure"})
RECOVER = frozenset({"hello", "status", "read", "cancel", "download", "absence"})
OPERATIONS = INSPECT | RECOVER | {"install", "submit", "preflight", "validate"}
MAX_STORAGE = 100 * 1024**3


@contextmanager
def transaction(home: Path) -> Iterator[sqlite3.Connection]:
    with store.transaction(home) as db:
        ledger.ensure(db, "research_grants", "research_calls", "research_observations")
        yield db


def endpoint(home: Path, host: Host) -> str:
    """Reuse credential *metadata*, strict argv and isolation checks. Never open a key."""
    require(host == controller.target(home, host.id), "IDENTITY_INVALIDATED", 3)
    return controller.binding(home, host, "0" * 64)


def declaration(
    home: Path,
    host: Host,
    actions: list[str],
    issued: str,
    expires: str,
    source: str,
    scope: str,
    *,
    recovery: str | None = None,
    via: Record | None = None,
) -> Record:
    """Build the exact grant that a trusted local operator or private mandate covers."""
    codec.sha(scope)
    codec.sha(source)
    start, end = spec.timestamp(issued), spec.timestamp(expires)
    require(start < end <= start + timedelta(hours=8), "INVALID_WINDOW", 3)
    if "absence" in actions:
        require(actions == ["absence"] and recovery is not None, "RECOVERY_ONLY", 3)
        codec.uuid(recovery)
    elif "download" in actions:
        require(actions == ["download"] and recovery is not None, "RECOVERY_ONLY", 3)
        codec.uuid(recovery)
    elif recovery is not None:
        codec.uuid(recovery)
        require(set(actions) <= RECOVER and "hello" in actions, "RECOVERY_ONLY", 3)
    require(actions and set(actions) <= OPERATIONS, "INVALID_SCOPE", 3)
    alternate: Record = {}
    if via is not None:
        from . import route_recovery

        require(
            actions == ["hello", "status"]
            and scope == route_recovery.authority(via)
            and recovery == via["attempt"],
            "RECOVERY_ONLY",
            3,
        )
        alternate["via"] = via
    binding = endpoint(home, host)
    limit = MAX_STORAGE
    if {"submit", "install"}.intersection(actions):
        from . import offline, storage_budget

        with offline.calls(home) as db:
            limit = storage_budget.grant_limit(db, host, binding, home=home)
    return dict(
        **alternate,
        policy="route-status-1" if via is not None else "research-v1",
        operator=ledger.actor(),
        home=str(home.absolute()),
        host=host.id,
        binding=binding,
        actions=sorted(set(actions)),
        issued=issued,
        expires=expires,
        authority=source,
        scope=scope,
        recovery=recovery,
        max_storage=limit,
    )


def record(home: Path, grant: Record) -> str:
    """Persist an already approved declaration. This function never prompts or connects."""
    expected = declaration(
        home,
        controller.target(home, grant["host"]),
        grant["actions"],
        grant["issued"],
        grant["expires"],
        grant["authority"],
        grant["scope"],
        recovery=grant["recovery"],
        via=grant.get("via"),
    )
    require(digest(expected) == digest(grant), "APPROVAL_MISMATCH", 3)
    require(grant["issued"] <= codec.now() < grant["expires"], "APPROVAL_EXPIRED", 3)
    key = token_hex(16)
    with transaction(home) as db:
        require(
            not db.execute(
                "SELECT id FROM research_grants WHERE digest=?", (digest(grant),)
            ).fetchone(),
            "APPROVAL_RECORDED",
            3,
        )
        db.execute(
            "INSERT INTO research_grants VALUES(?,?,?,NULL)", (key, digest(grant), encode(grant))
        )
        ledger.audit(db, key, "research-authority", digest(grant))
    return key


def revoke(home: Path, key: str) -> None:
    with transaction(home) as db:
        row = db.execute("SELECT body,revoked FROM research_grants WHERE id=?", (key,)).fetchone()
        require(row and decode(row[0])["operator"] == ledger.actor(), "NOT_AUTHORIZED", 3)
        if row[1] is not None:
            return
        db.execute("UPDATE research_grants SET revoked=? WHERE id=?", (codec.now(), key))
        ledger.audit(db, key, "research-revoke", "REVOKED")


def check(
    db: sqlite3.Connection,
    home: Path,
    host: Host,
    key: str,
    action: str,
    scope: str,
    attempt: str | None = None,
    seconds: int = 0,
) -> Record:
    row = db.execute(
        "SELECT digest,body,revoked FROM research_grants WHERE id=?", (key,)
    ).fetchone()
    require(row and row[2] is None, "NOT_AUTHORIZED", 3)
    grant = decode(row[1])
    require(
        row[0] == digest(grant)
        and grant["policy"] == ("route-status-1" if "via" in grant else "research-v1")
        and grant["operator"] == ledger.actor()
        and grant["home"] == str(home.absolute())
        and grant["host"] == host.id
        and grant["scope"] == scope
        and action in OPERATIONS
        and action in grant["actions"],
        "APPROVAL_MISMATCH",
        3,
    )
    if grant["recovery"] is not None:
        require(action in RECOVER and attempt == grant["recovery"], "RECOVERY_ONLY", 3)
    now = state.now()
    require(
        spec.timestamp(grant["issued"]) <= now
        and now + timedelta(seconds=seconds) < spec.timestamp(grant["expires"]),
        "APPROVAL_EXPIRED",
        3,
    )
    require(grant["binding"] == endpoint(home, host), "IDENTITY_INVALIDATED", 3)
    return grant


def exchange(
    home: Path,
    host: Host,
    grant_id: str,
    action: str,
    scope: str,
    command: str,
    payload: bytes,
    *,
    attempt: str | None = None,
    timeout: int = 20,
    object_limit: int = 0,
) -> bytes:
    """Transport primitive for fixed internal adapters. Never expose command to a client."""
    require(type(timeout) is int and 1 <= timeout <= 120, "INVALID_WINDOW", 3)
    require(
        type(object_limit) is int
        and (
            0 < object_limit <= transport.OBJECT_OUT and attempt is not None
            if action == "download"
            else object_limit == 0
        ),
        "INVALID_SCOPE",
        3,
    )
    # Keep legacy read-only timeline semantics, with a distinct non-interchangeable grant.
    operation = "read" if action == "download" else action
    bulk = action in ("install", "submit", "read")
    limit = transport.RESEARCH_IN if bulk else 65536
    require(len(payload) <= limit, "REQUEST_LIMIT")
    key = token_hex(16)
    with transaction(home) as db:
        grant = check(db, home, host, grant_id, action, scope, attempt, timeout)
        if action == "absence":
            from . import absence

            absence.authorize(db, grant, grant_id, attempt, command, payload)
        destination = host
        channel = host.id
        if "via" in grant:
            from . import route_recovery

            destination = route_recovery.destination(
                home, db, grant, grant_id, action, command, payload
            )
            channel = route_recovery.channel(grant["via"]["key"])
        argv = [*transport.client_args(destination), command]
        intent = dict(
            id=key,
            host=channel,
            operation=operation,
            grant=grant_id,
            at=codec.now(),
            binding=grant["binding"],
            scope=scope,
            attempt=attempt,
            timeout=timeout,
            argv=digest(argv),
            stdin=policy.hash_bytes(payload),
            sent_bytes=len(payload),
            response_limit=transport.RESEARCH_OUT if bulk else 65536,
            stderr_limit=8192,
        )
        if "via" in grant:
            intent.update(
                protocol="route-status-1", logical=host.id, endpoint=grant["via"]["alternate"]
            )
        if object_limit:
            intent.update(
                protocol="object-1",
                authorization="download",
                response_limit=object_limit,
                program=digest(command),
            )
        db.execute(
            "INSERT INTO research_calls VALUES(?,?,?,?,NULL,NULL,NULL)",
            (key, channel, grant_id, encode(intent)),
        )
        ledger.audit(db, key, "research-" + operation, digest(intent))
    result = "UNKNOWN"
    size: int | None = None
    try:
        with transport.recording(home, intent):
            with transaction(home) as db:
                again = check(db, home, host, grant_id, action, scope, attempt, timeout)
                require(again == grant, "APPROVAL_MISMATCH", 3)
                if "via" in again:
                    require(
                        route_recovery.destination(
                            home, db, again, grant_id, action, command, payload, started=key
                        )
                        == destination,
                        "ROUTE_CHANGED",
                        3,
                    )
            if object_limit:
                raw = transport.bounded(
                    argv, payload, timeout, request_limit=limit, object_limit=object_limit
                )
            elif bulk:
                raw = transport.bounded(argv, payload, timeout, request_limit=limit, bulk=True)
            else:
                raw = transport.bounded(argv, payload, timeout, request_limit=limit)
        size = len(raw)
        result = "TRANSPORT_OK"
        return raw
    except Problem as exc:
        result = exc.code
        if result == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED" and "via" not in grant:
            write(state.record_path(home, host, "unverified"), {"version": 1})
        raise
    finally:
        with transaction(home) as db:
            db.execute(
                "UPDATE research_calls SET outcome=?,received=?,finished=? WHERE id=?",
                (result, size, codec.now(), key),
            )
            ledger.audit(db, key, "research-transport", result)


def keep(
    home: Path,
    host: Host,
    kind: str,
    binding: str,
    body: Record,
    error: str | None = None,
    *,
    at: str | None = None,
    seal: str | None = None,
) -> str:
    key = token_hex(16)
    at = at or codec.now()
    checksum = digest(body)
    with transaction(home) as db:
        db.execute(
            "INSERT INTO research_observations VALUES(?,?,?,?,?,?,?,?)",
            (host.id, kind, key, at, binding, checksum, encode(body), error),
        )
        ledger.audit(db, key, "research-" + kind, error or "VERIFIED")
        if seal:
            ledger.audit(db, key, seal, digest([key, at, host.id, binding, checksum, error]))
    return key


def latest(db: sqlite3.Connection, host: str, kind: str) -> Record | None:
    row = db.execute(
        "SELECT id,at,binding,digest,body,error FROM research_observations "
        "WHERE host=? AND kind=? ORDER BY rowid DESC LIMIT 1",
        (host, kind),
    ).fetchone()
    if row is None:
        return None
    body = decode(row[4])
    require(digest(body) == row[3], "CORRUPT_OBSERVATION", 5)
    return dict(id=row[0], at=row[1], binding=row[2], body=body, error=row[5])


def observe(home: Path, host: Host, grant_id: str, scope: str) -> Record:
    """Fixed system + GPU observation, without granting permanent P01 permissions."""
    request = dict(system=True, gpu=True, envs=[])
    binding = endpoint(home, host)
    at = codec.now()
    try:
        raw = exchange(
            home, host, grant_id, "observe", scope, transport.invocation(host)[-1], encode(request)
        )
        data = decode(raw, "INVALID_OBSERVATION")
        observations.validate(data, state.scope_info(request))
        require(binding == endpoint(home, host), "IDENTITY_INVALIDATED", 3)
    except Problem as exc:
        if exc.code.startswith("SSH_") or exc.code in {
            "INVALID_OBSERVATION",
            "OUTPUT_LIMIT",
            "PROBE_UNAVAILABLE",
            "UNEXPECTED_STDERR",
            "INCOMPLETE_RESPONSE",
            "TRANSPORT_EVIDENCE",
        }:
            keep(home, host, "system", binding, {}, exc.code, at=at)
        raise
    keep(home, host, "system", binding, data, at=at)
    return data


@contextmanager
def local_lock(home: Path, kind: str) -> Iterator[None]:
    """One holder across CLI, workbench and restart. OS drops this lock on exit."""
    require(kind in ("writer", "workbench", "study"), "INVALID_SCOPE")
    folder = policy.folder(home.absolute(), "research")
    path = folder / (kind + ".lock")
    if os.path.lexists(path):
        policy.plain(path)
    with path.open("a+b") as stream:
        try:
            if sys.platform == "win32":
                import msvcrt

                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_NB | fcntl.LOCK_EX)
        except OSError as exc:
            raise Problem("CONTROLLER_BUSY", 3) from exc
        yield


@contextmanager
def writer(home: Path) -> Iterator[None]:
    with local_lock(home, "writer"):
        yield
