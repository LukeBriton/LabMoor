"""Local operator decisions. Digests check bindings, they do not express consent."""

import json
import os
import re
import sys
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from pathlib import Path
from secrets import token_hex
from typing import Iterator

from . import _winstate, easytier, managed, state
from .inventory import Host
from .private import Problem, Record, digest, encode, require, write
from .provider import Provider, load, locked, path, registered, writer


def confirm(message: str, words: str) -> None:
    require(sys.stdin.isatty() and sys.stderr.isatty(), "OPERATOR_REQUIRED", 3)
    print(message, file=sys.stderr)
    print(f"Type {words} to confirm", file=sys.stderr, flush=True)
    try:
        require(input() == words, "OPERATION_DECLINED", 3)
    except (EOFError, KeyboardInterrupt):
        raise Problem("OPERATION_DECLINED", 3) from None


def exclusive(file: Path, data: Record) -> None:
    try:
        with file.open("xb") as stream:
            stream.write(encode(data))
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        raise Problem("APPROVAL_CLOSED", 3) from None


def identifier(record: Record) -> str:
    key = record.get("id")
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise Problem("INVALID_OPERATION", 3)
    return key


def decision(home: Path, key: str) -> Path:
    return home / "managed" / f"decision-{key}.json"


def pending(home: Path, host: Host) -> Record:
    file = path(home, host, "operation")
    require(file.is_file(), "NOT_AUTHORIZED", 3)
    record = load(file)
    closed = decision(home, identifier(record))
    if os.path.lexists(closed):
        if load(closed).get("decision") == "revoked":
            raise Problem("APPROVAL_REVOKED", 3)
        raise Problem("APPROVAL_CONSUMED", 3)
    return record


def revoke(home: Path, host: Host) -> Record:
    # Revocation must work even if the referenced files have disappeared.
    with writer(home):
        record = pending(home, host)
        key = identifier(record)
        exclusive(
            decision(home, key),
            dict(
                decision="revoked",
                at=state.now().isoformat(),
                operator=_winstate.token_state().operator,
                operation=record,
            ),
        )
    return dict(host=host.id, authorized=False, revoked=True)


def intent(p: Provider, key: str, start: datetime, seconds: int, scope: Record) -> Record:
    state.scope_info(scope)
    require(scope["system"] and not scope["envs"], "INVALID_SCOPE")
    require(type(seconds) is int and 90 <= seconds <= 1800, "INVALID_WINDOW")
    token = _winstate.token_state()
    require(
        token.operator == p.operator and token.elevated == (p.runtime.token is not None),
        "TOKEN_MISMATCH",
        3,
    )
    expiry = start + timedelta(seconds=seconds)
    return dict(
        version=1,
        policy="managed-cli-v1",
        id=key,
        provider=p.identity,
        host=p.host.id,
        token=asdict(token),
        issued=start.isoformat(),
        seconds=seconds,
        expires=expiry.isoformat(),
        trust=p.runtime.policy,
        network=True,
        inspection=scope,
        home=str(p.home),
        target=state.binding(p.host, scope),
    )


def verify(p: Provider) -> Record:
    record = pending(p.home, p.host)
    key = identifier(record)
    require(isinstance(record.get("inspection"), dict), "INVALID_OPERATION", 3)
    start = state.timestamp(record.get("issued"))
    expected = intent(p, key, start, record.get("seconds", 0), record["inspection"])
    require(digest(record) == digest(expected), "APPROVAL_MISMATCH", 3)
    receipt = p.runtime.root / f"approved-{key}.json"
    require(
        receipt.is_file() and load(receipt) == {"binding": digest(record)}, "APPROVAL_MISMATCH", 3
    )
    require(
        (datetime.fromisoformat(expected["expires"]) - state.now()).total_seconds() > 65,
        "APPROVAL_EXPIRED",
        3,
    )
    return record


def approve(home: Path, host: Host, scope: Record, seconds: int) -> Record:
    require(not locked(home), "CONTROLLER_LOCKED", 3)
    require(not path(home, host, "review").exists(), "MANAGED_REVIEW_REQUIRED", 5)
    p = registered(home, host)
    p.check_ready()
    prior = path(home, host, "operation")
    old = load(prior) if prior.exists() else None
    key = token_hex(16)
    record = intent(p, key, state.now(), seconds, scope)
    review = dict(**p.summary(), scope=state.scope_info(scope), expires=record["expires"])
    route = (
        "Dynamic 1-2 hops, unidentified intermediates, no packet path guarantee."
        if p.runtime.policy == "trusted-overlay"
        else "Direct one-hop route only."
    )
    confirm(
        json.dumps(review) + "\nTrust the reviewed network, configured TCP peers, DHCP and "
        "control traffic. " + route,
        "TRUST " + p.runtime.policy,
    )
    confirm(
        "Approve one Core, version checks, both loopback ports, writable RPC, route "
        "and forwarding checks, Windows audit, forced stop and owned cleanup. "
        "This replaces any pending approval.",
        "NETWORK " + host.id,
    )
    label = (
        "SYSTEM GPU DETAILS"
        if scope.get("gpu_details")
        else "SYSTEM GPU"
        if scope["gpu"]
        else "SYSTEM"
    )
    confirm(
        "Approve one strict SSH inspection of the reviewed account and trust references. "
        "No environments.",
        label + " " + host.id,
    )
    with writer(home):
        require((load(prior) if prior.exists() else None) == old, "OPERATION_CHANGED", 3)
        require(not path(home, host, "review").exists(), "MANAGED_REVIEW_REQUIRED", 5)
        current = registered(home, host)
        current.check_ready()
        require(
            record == intent(current, key, state.timestamp(record["issued"]), seconds, scope),
            "OPERATION_CHANGED",
            3,
        )
        require(
            (datetime.fromisoformat(record["expires"]) - state.now()).total_seconds() > 65,
            "APPROVAL_EXPIRED",
            3,
        )
        if old is not None:
            closed = decision(home, identifier(old))
            if not os.path.lexists(closed):
                exclusive(
                    closed,
                    dict(
                        decision="revoked",
                        operation=old,
                        operator=p.operator,
                        at=state.now().isoformat(),
                    ),
                )
        exclusive(current.runtime.root / f"approved-{key}.json", dict(binding=digest(record)))
        write(prior, record)
    return dict(**review, authorized=True, requires_presence=True)


def presence(p: Provider, record: Record) -> None:
    review = dict(
        **p.summary(), expires=record["expires"], scope=state.scope_info(record["inspection"])
    )
    confirm(
        json.dumps(review) + "\nConfirm no external path or other instance, free ports, "
        "approved private directory and start now.",
        "START " + p.host.id,
    )
    if p.runtime.token:
        confirm(
            "Accept elevated local vendor code and DLLs, raw sockets, network input, "
            "writable RPC, forced stop and incomplete isolation for this operation only. "
            "No system changes.",
            "ELEVATED " + p.host.id,
        )


@contextmanager
def claim(p: Provider) -> Iterator[tuple[Provider, Record, managed.Preflight]]:
    """Ask without holding the lock so a competing revocation can win."""
    home, host = p.home, p.host
    require(not locked(home), "CONTROLLER_LOCKED", 3)
    require(not path(home, host, "review").exists(), "MANAGED_REVIEW_REQUIRED", 5)
    p.check_ready()
    reviewed = verify(p)
    presence(p, reviewed)
    with writer(home):
        current = registered(home, host)
        require(not path(home, host, "review").exists(), "MANAGED_REVIEW_REQUIRED", 5)
        grant = _consume(current, reviewed)
        write(path(home, host, "review"), dict(version=1, id=reviewed["id"]))
        yield current, reviewed, grant


def _consume(p: Provider, reviewed: Record) -> managed.Preflight:
    """Under the home lock, compare again after interactive review and close before launch."""
    record = verify(p)
    require(record == reviewed, "OPERATION_CHANGED", 3)
    p.check_ready()
    scope = record["inspection"]
    runtime = replace(
        p.runtime,
        operation=digest(record),
        controller=_winstate.Token(**record["token"]),
        directory_id=p.directory,
        ssh_invocation=p.ssh,
    )
    expires = datetime.fromisoformat(record["expires"]).timestamp()
    network = runtime.binding(p.plan, expires)
    raised = runtime.token is not None
    grant = managed.Preflight(
        p.plan.approval,
        easytier.VERSION,
        expires,
        "absent",
        runtime,
        network,
        opt_in=True,
        no_other_instance=True,
        ports_free=True,
        ordinary_user=not raised,
        enrollment_approved=True,
        rpc_approved=True,
        forwarding_approved=True,
        risks_accepted=raised,
        private_acl_verified=True,
        forced_shutdown_accepted=True,
        overlay_approval=managed.overlay_binding(network)
        if runtime.policy == "trusted-overlay"
        else None,
        privilege_approval=managed.elevated_binding(network, gpu=scope["gpu"]) if raised else None,
        gpu_approval=digest(["managed-gpu-v2", network, scope]) if scope["gpu"] else None,
    )
    exclusive(
        decision(p.home, identifier(record)),
        dict(
            decision="consumed",
            operation=record,
            at=state.now().isoformat(),
            network=network,
            overlay=grant.overlay_approval,
            elevation=grant.privilege_approval,
            inspection=grant.inspection(scope),
        ),
    )
    return grant


def status(home: Path, host: Host) -> Record:
    facts: Record = dict(
        host=host.id,
        registered=path(home, host, "provider").is_file(),
        controller_locked=locked(home),
        authorized=False,
        network="unknown",
    )
    facts["review_required"] = bool(
        facts["controller_locked"] or path(home, host, "review").exists()
    )
    if not facts["registered"]:
        return facts
    try:
        p = registered(home, host)
        facts.update(p.summary(), configuration_available=True, residual=p.residual())
        record = verify(p)
        facts.update(
            expires=record["expires"],
            scope=state.scope_info(record["inspection"]),
            authorized=True,
            requires_presence=True,
        )
    except (OSError, ValueError, Problem) as exc:
        facts["reason"] = exc.code if isinstance(exc, Problem) else "LOCAL_IO"
        facts.setdefault("configuration_available", False)
    facts["review_required"] = bool(
        facts["controller_locked"]
        or facts.get("residual")
        or path(home, host, "review").exists()
        or not facts["configuration_available"]
    )
    return facts
