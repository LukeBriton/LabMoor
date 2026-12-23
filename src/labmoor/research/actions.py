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
from . import (
    access,
    control,
    deployment,
    object_transfer,
    planning,
    records,
    results,
    survey,
    usage,
    workspace,
)
from . import protocol as wire

SERIES = results.SERIES | {"download"}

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
    original_binding = None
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
            records.open_plan(db, plan["id"])
            scope = records.plan_digest(plan)
            require(scope == args["confirm"] and plan["ready"], "APPROVAL_MISMATCH", 3)
            now = codec.now()
            require(plan["created"] <= now < plan["expires"], "APPROVAL_EXPIRED", 3)
            require(now < planning.review_until(plan), "OBSERVATION_EXPIRED", 3)
            issue = planning.Review(home, db, now).issue(plan)
            if issue:
                raise Problem(issue, 3)
        name = plan["placement"]["host"]
        seconds = plan["settings"]["seconds"]
        actions = ["hello", "preflight", "submit"]
        details = dict(plan=plan)
    elif op == "inspect-absence":
        from . import absence

        codec.fields(args, "run")
        install, details = absence.review(home, args["run"])
        name, original_binding = install["host"], install["binding"]
        recovery = details["attempt"]
        actions = ["absence"]
        scope = wire.h("inspect-absence", details)
    elif op == "download":
        install, details = object_transfer.review(home, args)
        name, original_binding = install["host"], install["binding"]
        recovery = details["attempt"]
        actions = ["download"]
        scope = wire.h("download", details)
    elif op in RECOVERY or op == "route-status":
        alternate = op == "route-status"
        reading = RECOVERY.get(op) == "read"
        fields = "run route" if alternate else "run names" if reading else "run"
        if op == "follow" and "minutes" in args:
            fields += " minutes"
        codec.fields(args, fields)
        codec.uuid(args["run"])
        with records.transaction(home) as db:
            plan, entry = records.load(db, args["run"])
            require(records.addressable(entry), "NOT_SUBMITTED", 3)
            install = deployment.load(db, plan["deployment"])
            deployment.association(plan, install)
            deployment.recovery_target(home, db, install)
            original_binding = install["binding"]
            if alternate:
                from . import route_recovery

                details["via"] = route_recovery.selection(
                    home, db, args["route"], plan, entry, install
                )
            if reading:
                names = args["names"]
                require(
                    type(names) is list and all(isinstance(n, str) for n in names), "INVALID_READ"
                )
                details["reads"] = results.requests(db, entry, names)
                if op in results.SERIES:
                    details["window"] = results.window(
                        op, entry, details["reads"], minutes=args.get("minutes", 3)
                    )
                    if op == "follow":
                        require(
                            records.describe(plan, entry)["observation"] == "FRESH",
                            "FOLLOW_UNAVAILABLE",
                            3,
                        )
            if op == "cancel":
                control.cancellable(plan, entry)
            if op in ("cancel", "follow"):
                details["fresh_until"] = (
                    spec.timestamp(entry["status"]["observed_at"])
                    + timedelta(seconds=records.STATUS_AGE)
                ).isoformat()
        recovery = plan["attempt"]
        name = plan["placement"]["host"]
        actions = ["hello", "status" if alternate else RECOVERY[op]]
        scope = (
            route_recovery.authority(details["via"]) if alternate else control.recovery_scope(entry)
        )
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
    bound = access.endpoint(home, host)
    if recovery is not None:
        require(bound == original_binding, "IDENTITY_INVALIDATED", 3)
    return dict(
        operation=op,
        args=args,
        details=details,
        binding=bound,
        host=name,
        actions=actions,
        seconds=seconds,
        recovery=recovery,
        scope=scope,
    )


def preview(home: Path, op: str, args: Record) -> Record:
    issued = state.now()
    req = request(home, op, args)
    end = (issued + timedelta(seconds=90)).isoformat()
    if op == "launch":
        end = min(end, planning.review_until(req["details"]["plan"]))
    if op in ("cancel", "follow"):
        end = min(end, req["details"]["fresh_until"])
    require(end > codec.now(), "APPROVAL_EXPIRED", 3)
    return dict(
        id=codec.identifier(),
        issued=issued.isoformat(),
        expires=end,
        operator=ledger.actor(),
        home=str(home.absolute()),
        request=req,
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
    if req["operation"] == "inspect-absence":
        require(approval.channel == "terminal", "OPERATOR_REQUIRED", 3)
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
    launch = req["operation"] == "launch"
    # 3.3+ approvals cover the send and startup, independently of the optional deadline.
    startup_only = (
        launch and req["details"]["plan"]["contract"].get("runner") in wire.BUDGET_RUNNERS
    )
    duration = 0 if startup_only else req["seconds"]
    end = now + timedelta(seconds=duration + 300)
    if req["operation"] == "follow" and req["details"]["window"]["seconds"] > 180:
        require(approval.channel in ("workbench", "terminal"), "OPERATOR_REQUIRED", 3)
        duration = req["details"]["window"]["seconds"]
        # The last read must have room for its transport timeout before the grant expires.
        end = now + timedelta(seconds=duration + 120)
    if approval.channel == "private-policy":
        require(approval.expires, "INVALID_WINDOW", 3)
        assert approval.expires
        cutoff = spec.timestamp(approval.expires)
        if startup_only:
            # A bounded mandate must still cover the entire requested runtime.
            seconds = req["seconds"]
            require(
                seconds > 0 and (cutoff - now).total_seconds() > seconds + 95,
                "INSUFFICIENT_WINDOW",
                3,
            )
            cutoff -= timedelta(seconds=seconds)
        end = min(end, cutoff)
    else:
        require(approval == approved(review, approval.channel), "APPROVAL_MISMATCH", 3)
    require(end > now + timedelta(seconds=duration + 95), "INSUFFICIENT_WINDOW", 3)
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
        via=req["details"].get("via"),
    )
    require(grant["binding"] == req["binding"], "IDENTITY_INVALIDATED", 3)
    with records.transaction(home) as db:
        ledger.ensure(db, "research_decisions")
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
    require(review["request"]["operation"] not in SERIES, "SERIES_REQUIRED", 3)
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
        if op == "inspect-absence":
            from . import absence

            with access.writer(home):
                return absence.inspect(home, req, key)
        if op == "measure":
            with access.writer(home):
                return usage.measure(home, req["host"], key, req["scope"])
        if op == "route-status":
            from . import route_recovery

            return route_recovery.recover(home, req, key)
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
