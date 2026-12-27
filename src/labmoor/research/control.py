"""One irreversible send fence. Recovery can only address the original Attempt."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from .. import state
from ..execution import codec, controller, ledger
from ..private import Problem, Record, decode, digest, encode, require
from ..scheduling import spec
from . import (
    access,
    deployment,
    evidence,
    limits,
    offline,
    planning,
    provenance,
    records,
    refusals,
    results,
    workspace,
)
from . import protocol as wire


def prepare(
    home: Path, settings: Record, *, baseline: Record | None = None, checked: str | None = None
) -> Record:
    with access.writer(home):
        return planning.prepare(home, settings, baseline, checked=checked)


def existing(home: Path, key: str) -> tuple[Record, Record]:
    with offline.view(home) as db:
        return records.load(db, key)


def check_window(plan: Record, authority: Record) -> None:
    contract = plan["contract"]
    require(
        plan["choice"]["candidates"][0]["budget"]["limit"] == authority["max_storage"],
        "APPROVAL_MISMATCH",
        3,
    )
    # For 3.3+ the expiring grant is checked by access.check at each send gate.
    if contract.get("runner") not in wire.BUDGET_RUNNERS:
        duration = contract["inputs"]["seconds"]
        require(
            state.now() + timedelta(seconds=duration + 30) < spec.timestamp(authority["expires"]),
            "INSUFFICIENT_WINDOW",
            3,
        )


def reservation(
    home: Path, plan_id: str, confirm: str, grant: str
) -> tuple[Record, Record, Record | None]:
    with records.transaction(home) as db:
        plan = records.plan(db, plan_id)
        require(records.plan_digest(plan) == confirm, "APPROVAL_MISMATCH", 3)
        if db.execute("SELECT 1 FROM research_runs WHERE id=?", (plan["run"],)).fetchone():
            return plan, records.load(db, plan["run"])[1], None
        records.open_plan(db, plan_id)
    require(plan["ready"], "NO_PLACEMENT", 3)
    settings = plan["settings"]
    source, raw = provenance.select(home, settings, provenance.choice(plan))
    target = controller.target(home, plan["placement"]["host"])
    with records.transaction(home) as db:
        planning.verify(home, db, plan, confirm, source)
        authority = access.check(db, home, target, grant, "submit", confirm, plan["attempt"], 90)
        require({"hello", "preflight", "submit"} <= set(authority["actions"]), "NOT_AUTHORIZED", 3)
        check_window(plan, authority)
    workspace.freeze(home, plan["contract"]["inputs"], raw)
    with records.transaction(home) as db:
        planning.verify(home, db, plan, confirm, source)
        auth = access.check(db, home, target, grant, "submit", confirm, plan["attempt"], 90)
        check_window(plan, auth)
        stamp = codec.now()
        approval = dict(
            plan=confirm,
            grant=grant,
            operator=ledger.actor(),
            at=stamp,
            action="v3-launch",
            authority=digest(auth),
            id=codec.identifier(),
        )
        sub = dict(
            run=plan["run"],
            attempt=plan["attempt"],
            approval=wire.h("approval", approval),
            plan=confirm,
            expires=min(plan["expires"], auth["expires"]),
            contract=plan["contract"],
        )
        entry = dict(
            submission=sub,
            submission_digest=wire.submission(sub),
            approval=approval,
            phase="PREPARING",
            status=None,
            error=None,
            cancel=None,
            copies={},
            preflight=None,
        )
        db.execute(
            "INSERT INTO research_runs VALUES(?,?,?,?,?)",
            (plan["run"], sub["attempt"], plan_id, digest(entry), encode(entry)),
        )
        records.save(db, entry, "reserve")
    return plan, entry, source


def fail(home: Path, run: str, action: str, code: str) -> None:
    with records.transaction(home) as db:
        _, entry = records.load(db, run)
        if action == "submit":
            if entry["phase"] == "PREPARING":
                entry["phase"] = "NOT_SENT"
            elif entry["phase"] == "IN_FLIGHT":
                entry["phase"] = "AMBIGUOUS"
        entry["error"] = code
        records.save(db, entry, action + "-uncertain")


def record(
    home: Path,
    run: str,
    observation: Record,
    action: str,
    *,
    reads: list[Record] | None = None,
    chunks: list[Record] | None = None,
) -> Record:
    with records.transaction(home) as db:
        plan, entry = records.load(db, run)
        require(records.addressable(entry), "NOT_SUBMITTED", 3)
        current = evidence.reconcile(
            entry["submission"], plan["node"], entry["status"], observation
        )
        entry.update(
            status=current,
            error=None,
            phase=current["phase"] if current["phase"] in evidence.TERMINAL else "OBSERVED",
        )
        if reads is not None:
            require(chunks is not None, "INVALID_CHUNK", 5)
            assert chunks is not None
            results.accept(db, entry, reads, chunks)
        records.save(db, entry, action)
        return records.describe(plan, entry)


def apply(home: Path, plan_id: str, confirm: str, grant: str) -> Record:
    with access.writer(home):
        plan, entry, source = reservation(home, plan_id, confirm, grant)
        if source is None:
            return records.describe(plan, entry)
        run = plan["run"]
        try:
            host = controller.target(home, plan["placement"]["host"])
            with records.transaction(home) as db:
                install = deployment.load(db, plan["deployment"])
            sub = entry["submission"]
            contract = sub["contract"]
            attempt = sub["attempt"]
            deployment.rpc(home, host, install, grant, confirm, "hello", {}, attempt=attempt)
            capacity = deployment.rpc(
                home,
                host,
                install,
                grant,
                confirm,
                "preflight",
                dict(contract=contract),
                attempt=attempt,
            )
            codec.fields(capacity, "contract observed")
            require(capacity["contract"] == wire.h("contract", contract), "PREFLIGHT_MISMATCH", 5)
            evidence.admission(contract, capacity["observed"])
            source_bytes = workspace.frozen(home, contract["inputs"])
            payload = dict(submission=sub, source=wire.b64(source_bytes))
            with records.transaction(home) as db:
                fresh, current = records.load(db, run)
                require(
                    fresh == plan and current == entry and current["phase"] == "PREPARING",
                    "SEND_FENCE",
                    3,
                )
                planning.verify(home, db, plan, confirm, source, exclude=run)
                limits.check_cpu(plan, capacity["observed"])
                authority = access.check(db, home, host, grant, "submit", confirm, attempt, 90)
                check_window(plan, authority)
                current.update(phase="IN_FLIGHT", preflight=capacity, release_at=codec.now())
                records.save(db, current, "send-fence")
            response = deployment.rpc(
                home, host, install, grant, confirm, "submit", payload, attempt=attempt
            )
            return record(home, run, response, "submit")
        except (Problem, OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
            error = exc.code if isinstance(exc, Problem) else "CLIENT_ERROR"
            fail(home, run, "submit", error)
            refusals.automatic(home, run, error)
            raise Problem(error, 5) from exc


def recovery_scope(entry: Record) -> str:
    return wire.h("recovery", wire.reference(entry["submission"]))


def cancellable(plan: Record, entry: Record) -> None:
    view = records.describe(plan, entry)
    require(
        view["execution"] == "RUNNING"
        and view["observation"] == "FRESH"
        and not entry["cancel"]
        and not entry["status"]["pending"]
        and not entry["status"]["reason"],
        "CANCEL_UNVERIFIED",
        3,
    )


def recover(
    home: Path,
    run: str,
    op: str,
    grant: str,
    *,
    names: list[str] | None = None,
    expected: str | None = None,
) -> Record:
    """Explicit single status, cursor-bounded read or independently approved cancellation."""
    require(op in ("status", "read", "cancel"), "RECOVERY_ONLY", 3)
    with access.writer(home):
        return _recover(home, run, op, grant, names, expected)


def read_round(
    home: Path,
    run: str,
    grant: str,
    scope: str,
    names: list[str],
    expected: str,
    completed: int,
) -> Record:
    """Continue only after this same lease completed its handshake and all previous reads."""
    require(type(completed) is int and 0 <= completed < results.MAX_ROUNDS, "SERIES_CLOSED", 3)
    with access.writer(home):
        with records.transaction(home) as db:
            # The in-memory reader cannot enlarge the durable approval's round budget.
            row = db.execute(
                "SELECT digest,body FROM research_grants WHERE id=?", (grant,)
            ).fetchone()
            require(row, "SERIES_CLOSED", 3)
            authority = decode(row[1])
            require(row[0] == digest(authority), "SERIES_CLOSED", 3)
            decision = db.execute(
                "SELECT digest,body FROM research_decisions WHERE digest=?",
                (authority["authority"],),
            ).fetchone()
            require(decision, "SERIES_CLOSED", 3)
            body = decode(decision[1])
            req = body["review"]["request"]
            require(
                digest(body) == decision[0]
                and req["operation"] in results.SERIES
                and req["scope"] == scope
                and req["args"]["run"] == run
                and (
                    names == req["args"]["names"]
                    if req["operation"] == "follow"
                    else set(names) <= set(req["args"]["names"])
                )
                and completed < req["details"]["window"]["rounds"],
                "SERIES_CLOSED",
                3,
            )
            calls = db.execute(
                "SELECT intent,outcome FROM research_calls WHERE grant_id=? ORDER BY rowid",
                (grant,),
            ).fetchall()
            previous = ["hello", *(["read"] * completed)] if completed else []
            require(
                len(calls) == len(previous)
                and all(
                    outcome == "TRANSPORT_OK"
                    and decode(raw)["operation"] == op
                    and decode(raw)["scope"] == scope
                    for (raw, outcome), op in zip(calls, previous, strict=True)
                ),
                "SERIES_CLOSED",
                3,
            )
        _recover(
            home, run, "read", grant, names, expected, series_scope=scope, continuing=completed > 0
        )
        return existing(home, run)[1]


def _recover(
    home: Path,
    run: str,
    op: str,
    grant: str,
    names: list[str] | None,
    expected: str | None,
    *,
    series_scope: str | None = None,
    continuing: bool = False,
) -> Record:
    require(not continuing or (op == "read" and series_scope and expected), "RECOVERY_ONLY", 3)
    with records.transaction(home) as db:
        plan, entry = records.load(db, run)
        require(records.addressable(entry), "NOT_SUBMITTED", 3)
        require(expected is None or expected == digest(entry), "REVIEW_REQUIRED", 3)
        sub = entry["submission"]
        attempt = sub["attempt"]
        install = deployment.load(db, plan["deployment"])
        deployment.association(plan, install)
        host = deployment.recovery_target(home, db, install)
        scope = series_scope or recovery_scope(entry)
        auth = access.check(db, home, host, grant, op, scope, attempt, 95)
        require(auth["recovery"] == attempt, "RECOVERY_ONLY", 3)
        body: Record = dict(ref=wire.reference(sub))
        if op == "read":
            body["reads"] = results.requests(db, entry, names or list(wire.LOGS))
        if op == "cancel":
            cancellable(plan, entry)
            entry["cancel"] = dict(requested_at=codec.now(), grant=grant)
            records.save(db, entry, "cancel-intent")
    try:
        if not continuing:
            deployment.rpc(home, host, install, grant, scope, "hello", {}, attempt=attempt)
        response = deployment.rpc(home, host, install, grant, scope, op, body, attempt=attempt)
        if op == "read":
            codec.fields(response, "status chunks")
            return record(
                home,
                run,
                response["status"],
                op,
                reads=body["reads"],
                chunks=response["chunks"],
            )
        return record(home, run, response, op)
    except (Problem, OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        error = exc.code if isinstance(exc, Problem) else "CLIENT_ERROR"
        fail(home, run, op, error)
        raise Problem(error, 5) from exc


def abandon_unsent(home: Path, run: str) -> None:
    """A dead controller can release only its own PREPARING row, never a passed fence."""
    with access.writer(home), records.transaction(home) as db:
        _, entry = records.load(db, run)
        require(entry["phase"] == "PREPARING" and "release_at" not in entry, "RECONCILE_FIRST", 3)
        # A surviving submit intent contradicts a partially rolled-back PREPARING row.
        records.keys(db)
        entry.update(phase="NOT_SENT", error="PREPARATION_ABORTED")
        records.save(db, entry, "abandon-preparation")
