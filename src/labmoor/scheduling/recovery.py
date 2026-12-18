"""Explicit operations against one CPU Attempt, including offline historical evidence."""

from datetime import datetime
from pathlib import Path

from .. import operation
from ..execution import codec as c
from ..execution import ledger, runtime
from ..private import Problem, Record, decode, encode, require
from ..snapshot import policy, results
from . import authority, dispatch, production, queue, store


def status(home: Path, run: str) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        authority.production(plan)
        last = item["attempts"][-1] if item["attempts"] else {}
        return dict(
            execution_record=ledger.render(*ledger.load_current(db, run))
            if "intent" in last
            else None,
            queue=queue.view(plan, item),
            grants=item.get("grants", []),
            connections_charged=item.get("spent", 0),
            cleanup="NOT_INSPECTED",
        )


def history(home: Path, run: str, attempt: str) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        authority.production(plan)
        row = next((a for a in item["attempts"] if a["attempt_id"] == attempt), None)
        require(row, "ATTEMPT_CONFLICT", 3)
        assert row is not None
        out = dict(attempt=row, queue_approval=item["approval"])
        if "intent" in row:
            data = db.execute(
                "SELECT approval,submission,state FROM runs WHERE id=? AND attempt=? "
                "UNION ALL SELECT approval,submission,state FROM queue_history "
                "WHERE id=? AND attempt=?",
                (run, attempt, run, attempt),
            ).fetchone()
            preview = db.execute(
                "SELECT body FROM plans WHERE id=?", (row["intent"]["plan_id"],)
            ).fetchone()
            approval, sub, state = map(decode, data)
            out.update(
                approval=approval, submission=sub, recorded_state=state, plan=decode(preview[0])
            )
        return out


def residuals(home: Path, run: str) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        authority.production(plan)
        candidates = []
        for row in item["attempts"]:
            if "intent" in row:
                key = row["attempt_id"]
                candidates.append(
                    dict(
                        attempt=key,
                        job="job-" + key,
                        state=row["state"],
                        submission_digest=row["intent"]["submission_digest"],
                    )
                )
        return dict(
            run_id=run,
            target=plan["selected"],
            root=runtime.ROOT,
            possibly_shared=[
                authority.RUNNER + ".pyz",
                "source-" + plan["input"]["source"]["snapshot"],
            ],
            candidates=candidates,
            observed=False,
            cleanup_authorized=False,
        )


def abort(home: Path, run: str, attempt: str) -> Record:
    with store.transaction(home) as db:
        _, item, sub, _ = production.active(db, run, attempt)
        require(item["phase"] == "PREPARING", "RECONCILE_FIRST", 3)
    operation.confirm(
        encode(c.reference(sub)).decode()
        + "\nFence submission. Transfers may finish and leave files.",
        "ABORT UNSENT " + attempt,
    )
    with store.transaction(home) as db:
        plan, item, saved, state = production.active(db, run, attempt)
        require(item["phase"] == "PREPARING" and saved == sub, "RECONCILE_FIRST", 3)
        state.update(execution="NOT_SENT", reason="FENCED_BEFORE_SUBMIT")
        dispatch.finish(plan, item, "NOT_SENT")
        dispatch.persist(db, plan, item, state, "cpu-abort")
        return queue.view(plan, item)


def cancellable(state: Record) -> None:
    require(
        state["execution"] == "RUNNING"
        and state["control"] == "NONE"
        and state["observation"] == "FRESH"
        and state["verified"]
        and state["child"]
        and 0
        <= (
            datetime.fromisoformat(c.now()) - datetime.fromisoformat(state["observed_at"])
        ).total_seconds()
        < 60,
        "RECONCILE_FIRST",
        3,
    )


def observable(item: Record, state: Record, action: str) -> None:
    # A short job may have exited by the time submit returns. Only compare its exact receipt.
    terminal = (
        action == "reconcile"
        and state["execution"] in ("SUCCEEDED", "FAILED", "CANCELLED")
        and state["verified"]
        and state["receipt"]
    )
    require(item["phase"] == "IN_FLIGHT" or terminal, "RECONCILE_FIRST", 3)


def review(home: Path, run: str, attempt: str, action: str, blocks: int) -> Record:
    with store.transaction(home) as db:
        plan, item, sub, state = production.active(db, run, attempt)
        count = 2
        selection: Record = {}
        if action in ("cancel", "reconcile"):
            observable(item, state, action)
            if action == "cancel":
                cancellable(state)
                selection = dict(
                    child=state["child"],
                    supervisor=state["supervisor"],
                    grace_seconds=sub["spec"]["grace_seconds"],
                    escalate=sub["spec"]["escalate"],
                )
        else:
            require(state["verified"], "RECONCILE_SNAPSHOT_FIRST", 3)
            if action == "sync":
                c.integer(blocks, 1, 4)
                count = 1 + 2 * blocks
                selection = dict(
                    streams=list(results.STREAMS), blocks=blocks, block_bytes=policy.BLOCK
                )
            else:
                rule = state["workflow"]["artifacts"]
                require(
                    action == "artifacts" and state.get("output") and rule["paths"],
                    "ARTIFACT_DENIED",
                    3,
                )
                count = 1 + len(rule["paths"]) * (
                    1 + (rule["file_bytes"] + policy.BLOCK - 1) // policy.BLOCK
                )
                selection = rule
        _, grant = authority.check(home, plan, item, count)
        return dict(
            **c.reference(sub),
            action=action,
            connections=count,
            spent=item["spent"],
            grant=grant["grant_id"],
            contract=item["contract"],
            selection=selection,
            at=c.now(),
        )


def charge(home: Path, ticket: Record, op: str) -> tuple[Record, Record]:
    with store.transaction(home) as db:
        plan, item, sub, state = production.active(db, ticket["run_id"], ticket["attempt_id"])
        host, _ = authority.check(home, plan, item, 1, ticket["grant"])
        require(
            0
            <= (
                datetime.fromisoformat(c.now()) - datetime.fromisoformat(ticket["at"])
            ).total_seconds()
            < 300,
            "APPROVAL_EXPIRED",
            3,
        )
        step = ticket["used"]
        require(
            item["spent"] == ticket["spent"] + step
            and step < ticket["connections"]
            and sub["submission_digest"] == ticket["submission_digest"],
            "OPERATION_CHANGED",
            3,
        )
        action = ticket["action"]
        require(
            op == ("hello" if not step else "pull" if action in ("sync", "artifacts") else action)
            and op in ("hello", "reconcile", "cancel", "pull"),
            "INVALID_OPERATION",
        )
        if not step:
            state.setdefault("operation_approvals", []).append(
                dict(
                    **ticket,
                    approval_id=c.identifier(),
                    approved_at=c.now(),
                    operator=ledger.actor(),
                )
            )
        if action in ("cancel", "reconcile"):
            observable(item, state, action)
        if action == "cancel":
            cancellable(state)
            require(
                state["child"] == ticket["selection"]["child"]
                and state["supervisor"] == ticket["selection"]["supervisor"],
                "IDENTITY_MISMATCH",
                5,
            )
            if op == "cancel":
                state["control"] = "CANCEL_REQUESTED"
        item["spent"] += 1
        dispatch.persist(db, plan, item, state, "cpu-" + ticket["action"] + "/" + op)
    ticket["used"] += 1
    payload = ticket["request"] if op == "pull" else {} if op == "hello" else c.reference(sub)
    data = production.exchange(home, host, sub, state, item["spent"], op, payload, ticket["grant"])
    return sub, data


def execute(home: Path, run: str, attempt: str, action: str, blocks: int = 1) -> Record:
    ticket = review(home, run, attempt, action, blocks)
    operation.confirm(
        encode(ticket).decode() + "\nApprove this bounded operation on the original account.",
        action.upper() + " " + attempt,
    )
    ticket["used"] = 0
    name = ""
    try:
        sub, _ = charge(home, ticket, "hello")
        if action in ("cancel", "reconcile"):
            _, data = charge(home, ticket, action)
            return production.accept(home, sub, data, action)

        def fetch(req: Record) -> Record:
            ticket["request"] = req
            return charge(home, ticket, "pull")[1]

        if action == "sync":
            for name in results.STREAMS:
                for _ in range(blocks):
                    with store.transaction(home) as db:
                        _, _, _, state = production.active(db, run, attempt)
                        offset = state["streams"].get(name, {}).get("offset", 0)
                    part = fetch(results.request(sub, "log", name, offset))
                    with store.transaction(home) as db:
                        plan, item, _, state = production.active(db, run, attempt)
                        done = results.save_log(home, sub, state, name, part)
                        dispatch.persist(db, plan, item, state, "cpu-log")
                    if done:
                        break
        else:
            rule = ticket["selection"]
            used = 0
            for name in rule["paths"]:
                body, stamp = results.read_artifact(sub, rule, name, fetch, used)
                used += len(body)
                with store.transaction(home) as db:
                    plan, item, _, state = production.active(db, run, attempt)
                    results.save_artifact(home, sub, state, rule, name, body, stamp)
                    dispatch.persist(db, plan, item, state, "cpu-artifact")
        with store.transaction(home) as db:
            plan, item, _, state = production.active(db, run, attempt)
            if state.get("retrieval_error", {}).get("operation") == action:
                state.pop("retrieval_error")
                dispatch.persist(db, plan, item, state, "cpu-recovered")
    except (OSError, Problem, ValueError) as exc:
        code = exc.code if isinstance(exc, Problem) else "LOCAL_IO"
        with store.transaction(home) as db:
            plan, item, _, state = production.active(db, run, attempt)
            if ticket["used"] and item["spent"] == ticket["spent"] + ticket["used"]:
                if action in ("sync", "artifacts"):
                    results.mark_failed(state, action, name, code)
                elif item["phase"] == "IN_FLIGHT":
                    state.update(observation="STALE", failure=dict(code=code, at=c.now()))
                dispatch.persist(db, plan, item, state, "cpu-error/" + code)
        raise
    summary = results.summary(home, run)
    require(summary["run"]["attempt_id"] == attempt, "ATTEMPT_CONFLICT", 3)
    return summary
