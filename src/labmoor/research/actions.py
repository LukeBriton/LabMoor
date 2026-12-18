"""Explicit, one-use decisions for the CLI and local workbench.

Adapters authenticate and display a review. They never take a grant, a transport
command, an endpoint or an expiry from a client.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from .. import state
from ..execution import codec, controller, ledger
from ..private import Problem, Record, digest, encode, require
from ..scheduling import spec
from . import access, control, records, results, survey, usage, workspace
from . import protocol as wire

RECOVERY = {
    "status": "status",
    "sync": "read",
    "cancel": "cancel",
    "follow": "read",
    "collect": "read",
}


@dataclass(frozen=True)
class Decision:
    """Produced by the trusted local adapter, never deserialized from the wire."""

    channel: str
    review: str
    source: str
    expires: str | None = None


def request(home: Path, op: str, args: Record) -> Record:
    """Build an offline, private request. Bind mutable inputs again at consumption."""
    require(isinstance(op, str) and type(args) is dict, "INVALID_REQUEST")
    details: Record = {}
    seconds = 0
    recovery = None
    if op in ("observe", "refresh"):
        codec.fields(args, "host")
        name = args["host"]
        profile = workspace.host_profile(home, name)
        scope = digest(profile["target"])
        actions = ["observe"] + (["survey"] if op == "refresh" else [])
        details = dict(profile=digest(profile), target=profile["target"])
    elif op == "measure":
        codec.fields(args, "host")
        name = args["host"]
        details = usage.selection(home, name)
        scope = wire.h("retained", details)
        actions = ["hello", "measure"]
    elif op == "launch":
        codec.fields(args, "plan confirm")
        codec.uuid(args["plan"])
        with records.transaction(home) as db:
            plan = records.plan(db, args["plan"])
        scope = records.plan_digest(plan)
        require(scope == args["confirm"] and plan["ready"], "APPROVAL_MISMATCH", 3)
        require(plan["created"] <= codec.now() < plan["expires"], "APPROVAL_EXPIRED", 3)
        name = plan["placement"]["host"]
        seconds = plan["settings"]["seconds"]
        actions = ["hello", "preflight", "submit"]
        details = dict(plan=plan)
    elif op in RECOVERY:
        reading = RECOVERY[op] == "read"
        codec.fields(args, "run names" if reading else "run")
        codec.uuid(args["run"])
        with records.transaction(home) as db:
            plan, entry = records.load(db, args["run"])
            require(entry["phase"] not in ("PREPARING", "NOT_SENT"), "NOT_SUBMITTED", 3)
            if reading:
                names = args["names"]
                require(
                    type(names) is list and all(isinstance(n, str) for n in names), "INVALID_READ"
                )
                details["reads"] = results.requests(db, entry, names)
                if op in results.SERIES:
                    details["window"] = results.window(op, entry, details["reads"])
                    if op == "follow":
                        require(
                            records.describe(plan, entry)["observation"] == "FRESH",
                            "FOLLOW_UNAVAILABLE",
                            3,
                        )
            if op == "cancel":
                control.cancellable(plan, entry)
        recovery = plan["attempt"]
        name = plan["placement"]["host"]
        actions = ["hello", RECOVERY[op]]
        scope = control.recovery_scope(entry)
        if op in results.SERIES:
            scope = wire.h("series", [scope, op, details])
        details.update(
            state=digest(entry),
            submission=entry["submission_digest"],
            run=plan["run"],
            project=plan["settings"]["project"],
            placement=plan["placement"],
        )
    else:
        raise Problem("UNSUPPORTED_OPERATION", 3)
    host = controller.target(home, name)
    return dict(
        operation=op,
        args=args,
        details=details,
        binding=access.endpoint(home, host),
        host=name,
        actions=actions,
        seconds=seconds,
        recovery=recovery,
        scope=scope,
    )


def preview(home: Path, op: str, args: Record) -> Record:
    issued = state.now()
    return dict(
        id=codec.identifier(),
        issued=issued.isoformat(),
        expires=(issued + timedelta(seconds=90)).isoformat(),
        operator=ledger.actor(),
        home=str(home.absolute()),
        request=request(home, op, args),
    )


def approved(review: Record, channel: str) -> Decision:
    require(channel in ("terminal", "workbench"), "OPERATOR_REQUIRED", 3)
    return Decision(channel, digest(review), digest(dict(id=review["id"], channel=channel)))


def consume(home: Path, review: Record, approval: Decision) -> str:
    """Exact decision, durable replay fence and expiring per-operation grant."""
    require(
        approval.review == digest(review)
        and review["operator"] == ledger.actor()
        and review["home"] == str(home.absolute()),
        "APPROVAL_MISMATCH",
        3,
    )
    req = review["request"]
    fresh = request(home, req["operation"], req["args"])
    require(encode(fresh) == encode(req), "REVIEW_REQUIRED", 3)
    now = state.now()
    require(
        spec.timestamp(review["issued"])
        <= now
        < spec.timestamp(review["expires"])
        <= spec.timestamp(review["issued"]) + timedelta(seconds=90),
        "APPROVAL_EXPIRED",
        3,
    )
    end = now + timedelta(seconds=req["seconds"] + 300)
    if approval.channel == "private-policy":
        require(approval.expires, "INVALID_WINDOW", 3)
        assert approval.expires
        end = min(end, spec.timestamp(approval.expires))
    else:
        require(approval == approved(review, approval.channel), "APPROVAL_MISMATCH", 3)
    require(end > now + timedelta(seconds=req["seconds"] + 95), "INSUFFICIENT_WINDOW", 3)
    codec.sha(approval.source)
    body = dict(
        review=review, channel=approval.channel, source=approval.source, until=end.isoformat()
    )
    grant = access.declaration(
        home,
        controller.target(home, req["host"]),
        req["actions"],
        now.isoformat(),
        end.isoformat(),
        digest(body),
        req["scope"],
        recovery=req["recovery"],
    )
    require(grant["binding"] == req["binding"], "IDENTITY_INVALIDATED", 3)
    with records.transaction(home) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS research_decisions "
            "(id TEXT PRIMARY KEY, digest TEXT UNIQUE, body BLOB)"
        )
        require(
            db.execute(
                "INSERT OR IGNORE INTO research_decisions VALUES(?,?,?)",
                (review["id"], digest(body), encode(body)),
            ).rowcount
            == 1,
            "APPROVAL_CLOSED",
            3,
        )
        ledger.audit(db, review["id"], "research-decision", digest(body))
    return access.record(home, grant)


def perform(home: Path, review: Record, approval: Decision) -> Record:
    require(review["request"]["operation"] not in results.SERIES, "SERIES_REQUIRED", 3)
    key = consume(home, review, approval)
    req = review["request"]
    args = req["args"]
    op = req["operation"]
    try:
        if op in ("observe", "refresh"):
            with access.writer(home):
                host = controller.target(home, req["host"])
                require(
                    digest(workspace.host_profile(home, host.id)) == req["details"]["profile"],
                    "REVIEW_REQUIRED",
                    3,
                )
                access.observe(home, host, key, req["scope"])
                if op == "refresh":
                    survey.inspect(home, host, key, req["details"]["target"])
                return dict(updated=True)
        if op == "measure":
            with access.writer(home):
                return usage.measure(home, req["host"], key, req["scope"])
        if op == "launch":
            return control.apply(home, args["plan"], args["confirm"], key)
        return control.recover(
            home,
            args["run"],
            RECOVERY[op],
            key,
            names=args.get("names"),
            expected=req["details"]["state"],
        )
    finally:
        access.revoke(home, key)
