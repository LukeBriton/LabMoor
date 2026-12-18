"""Preview and explicit, single-operation authority on the original direct endpoint."""

import hashlib
import json
import os
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from .. import operation, state, transport
from ..inventory import Host, inventory, local_path
from ..private import Problem, Record, read, require, write
from ..snapshot import planning, wire
from ..snapshot.policy import VERSION
from . import bundle, ledger
from .codec import (
    FRAME_LIMIT,
    RUNNER,
    command,
    environment,
    fields,
    fingerprint,
    frame,
    identifier,
    input_digest,
    integer,
    now,
    parse,
    reference,
    uuid,
    validate_request,
    validate_spec,
)


def target(home: Path, host_id: str) -> Host:
    for host in inventory(home):
        if host.id == host_id:
            return host
    raise Problem("UNKNOWN_HOST")


def binding(home: Path, host: Host, digest: str) -> str:
    for path in (
        state.record_path(home, host, "unverified"),
        home / "managed" / f"unverified-{host.id}.json",
    ):
        require(not os.path.lexists(path), "IDENTITY_UNVERIFIED", 3)
    trust = read(local_path(host.known_hosts), 1048576)
    require(trust.strip() and b"PRIVATE KEY" not in trust, "TRUST_UNAVAILABLE", 3)
    key = local_path(host.identity_file)
    require(
        key.is_file() and not key.samefile(local_path(host.known_hosts)),
        "CREDENTIAL_UNAVAILABLE",
        3,
    )
    st = key.stat()
    return fingerprint(
        "direct",
        [
            host.profile,
            transport.client_args(host),
            bundle.command(digest),
            hashlib.sha256(trust).hexdigest(),
            st.st_dev,
            st.st_ino,
            st.st_size,
            st.st_mtime_ns,
        ],
    )


def proposal(home: Path, source: Path, key: str, created: str) -> Record:
    try:
        spec = tomllib.loads(read(source, 16384).decode("utf-8-sig"))
        validate_spec(spec)
    except (Problem, ValueError, TypeError, RecursionError) as exc:
        raise Problem("INVALID_EXECUTION") from exc
    host = target(home, spec["host"])
    digest = bundle.build()["runner"]
    expires = (datetime.fromisoformat(created) + timedelta(seconds=300)).isoformat()
    return dict(
        plan_id=key,
        created_at=created,
        expires_at=expires,
        spec=spec,
        mode="existing",
        snapshot=None,
        argv=command(spec),
        env=environment(spec),
        input_digest=input_digest(spec),
        runner=digest,
        profile=host.profile,
        binding=binding(home, host, digest),
        operator=ledger.actor(),
        generation=1,
        changes=["one attempt", "receipt", "supervisor", "direct child", "stdout", "stderr"],
        constraints=[
            "single process",
            "mutable tree",
            "no dependency or data pinning",
            "deadline sends TERM",
            "no GPU reservation",
        ],
        endpoint=host.mode,
        connections=2,
    )


def plan(home: Path, source: Path) -> Record:
    return ledger.save(home, source, proposal(home, source, identifier(), now()))


def _exchange(
    home: Path,
    host: Host,
    bound: str,
    digest: str,
    op: str,
    payload: Record,
    *,
    snapshot: bool = False,
) -> Record:
    request = identifier()
    if snapshot:
        message = wire.frame(request, op, payload)
    else:
        validate_request(op, payload)
        message = frame(request, op, payload)
    require(host == target(home, host.id), "IDENTITY_INVALIDATED", 3)
    require(bound == binding(home, host, digest), "IDENTITY_INVALIDATED", 3)
    args = [*transport.client_args(host), bundle.command(digest)]
    try:
        raw = transport.bounded(args, message, request_limit=FRAME_LIMIT)
    except transport.TransportFailure as exc:
        if exc.code == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED":
            write(state.record_path(home, host, "unverified"), {"version": 1})
        if exc.code == "PROBE_UNAVAILABLE":
            raise Problem("RUNNER_UNAVAILABLE", 4) from exc
        raise
    result = (wire.parse if snapshot else parse)(raw, (request, op))
    return dict(result["payload"])


def _hello(home: Path, host: Host, bound: str, digest: str, *, snapshot: bool = False) -> Record:
    result = _exchange(home, host, bound, digest, "hello", {}, snapshot=snapshot)
    return verify_hello(result, digest, snapshot=snapshot)


def verify_hello(result: Record, digest: str, *, snapshot: bool) -> Record:
    fields(result, "runner version uid boot")
    integer(result["uid"], 1, 2**32 - 2)
    uuid(result["boot"])
    require(
        result["version"] == (VERSION if snapshot else RUNNER) and result["runner"] == digest,
        "INCOMPATIBLE",
        5,
    )
    return result


def inspect(home: Path, host_id: str, *, snapshot: bool = False) -> Record:
    host = target(home, host_id)
    digest = bundle.build(snapshot=snapshot)["runner"]
    bound = binding(home, host, digest)
    operation.confirm(
        json.dumps(dict(host=host.summary(), binding=bound, runner=digest))
        + "\nInspect the installed Runner over one SSH connection.",
        "INSPECT " + host.id,
    )
    with ledger.transaction(home) as db:
        ledger.audit(db, host.id, "hello", bound)
    return _hello(home, host, bound, digest, snapshot=snapshot)


def apply(home: Path, key: str, confirm: str) -> tuple[Record, int]:
    plan, source, prior = ledger.preview(home, key, confirm)
    require(plan.get("mode") != "queue-fixture", "LOCAL_FIXTURE_ONLY", 3)
    require(plan.get("mode") != "queue-cpu", "QUEUE_CONTROL_REQUIRED", 3)
    if prior:
        return dict(run=ledger.view(home, prior), repeated=True), 0
    require(plan["created_at"] <= now() < plan["expires_at"], "APPROVAL_EXPIRED", 3)
    if plan["mode"] == "snapshot":
        frozen = planning.approve(home, source, plan, confirm)
        run, first = ledger.consume(home, plan, confirm)
        if not first:
            return dict(run=ledger.view(home, run), repeated=True), 0
        return _remote(home, run, "submit", frozen=frozen)
    require(proposal(home, source, key, plan["created_at"]) == plan, "PREVIEW_CHANGED", 3)
    operation.confirm(
        json.dumps(dict(plan=plan, plan_digest=confirm), sort_keys=True)
        + "\nApprove one existing program, output, deadline signals and two SSH "
        "connections on the reviewed account. No source snapshot.",
        "SUBMIT " + plan["spec"]["host"] + " " + key,
    )
    require(proposal(home, source, key, plan["created_at"]) == plan, "PREVIEW_CHANGED", 3)
    run, first = ledger.consume(home, plan, confirm)
    if not first:
        return dict(run=ledger.view(home, run), repeated=True), 0
    return _remote(home, run, "submit")


def query(
    home: Path, run: str, op: str, *, stream: str = "stdout", offset: int = 0, limit: int = 4096
) -> tuple[Record, int]:
    require(
        op in ("receipt", "status", "events", "logs", "cancel", "reconcile"), "INVALID_OPERATION"
    )
    sub, current = ledger.read_run(home, run)
    ledger.standalone(current)
    request = reference(sub)
    if op == "logs":
        request.update(stream=stream, offset=offset, limit=limit)
    validate_request(op, request)
    view = ledger.view(home, run)
    if op == "cancel":
        require(
            view["execution"] == "RUNNING"
            and view["observation"] == "FRESH"
            and view["control"] == "NONE",
            "RECONCILE_FIRST",
            3,
        )
    operation.confirm(
        json.dumps(
            dict(
                operation=op,
                host=view["host"],
                request=request,
                binding=sub["binding"],
                runner=sub["runner"],
                grace_seconds=sub["spec"]["grace_seconds"],
                escalate=sub["spec"]["escalate"],
            )
        )
        + "\nApprove handshake and this operation on the original account.",
        op.upper() + " " + run,
    )
    ledger.intent(home, run, op)
    return _remote(home, run, op, request)


def _remote(
    home: Path, run: str, op: str, request: Record | None = None, *, frozen: bytes | None = None
) -> tuple[Record, int]:
    sub, state = ledger.read_run(home, run)
    ledger.standalone(state)
    snapshot = "workflow" in state
    spec = sub["spec"]
    try:
        host = target(home, spec["host"])
        hello = _hello(home, host, sub["binding"], sub["runner"], snapshot=snapshot)
        require(hello["uid"] == spec["uid"], "IDENTITY_MISMATCH", 3)
        if op == "submit":
            if snapshot:
                require(frozen is not None, "INPUT_CHANGED", 5)
                assert frozen is not None
                planning.transfer(home, host, sub, state["workflow"], frozen, hello["boot"])
            require(now() < sub["expires_at"], "APPROVAL_EXPIRED", 3)
        data = _exchange(
            home, host, sub["binding"], sub["runner"], op, request or sub, snapshot=snapshot
        )
        require(hello["boot"] == data.get("boot"), "BOOT_CHANGED", 5)
        ledger.record(home, run, op, data, request if op == "logs" else None)
    except (OSError, Problem) as exc:
        problem = exc if isinstance(exc, Problem) else Problem("LOCAL_IO", 5)
        ledger.failure(home, run, op, problem.code)
        return dict(
            run=ledger.view(home, run),
            error=dict(
                code=problem.code,
                retryable=False,
                message="Check identity and reconcile the original run. Never resubmit.",
            ),
        ), problem.status
    result: Record = dict(
        run=ledger.view(home, run, events=op in ("receipt", "events", "reconcile"))
    )
    if op == "submit" and data["events"][-1]["kind"] == "launch_error":
        result["error"] = dict(
            code=data["events"][-1]["payload"]["reason"],
            retryable=False,
            message="Launch unconfirmed. Reconcile this attempt.",
        )
        return result, 5
    if op == "logs":
        result["log"] = data["log"]
    return result, 0
