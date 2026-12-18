"""CPU execution of a frozen P01-backed queue item. No fixture callbacks."""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from .. import operation, transport
from ..execution import codec as c
from ..execution import controller, ledger, runtime
from ..inventory import Host
from ..private import Problem, Record, digest, encode, require
from ..snapshot import policy, wire
from . import authority, dispatch, queue, store


def evidence(check: Record) -> Record:
    return {k: v for k, v in check.items() if k != "checked_at"}


def claim(plan: Record, item: Record, attempt: str, created: str) -> Record:
    require(item["phase"] in ("QUEUED", "RESERVED"), "RECONCILE_FIRST", 3)
    if item["phase"] == "RESERVED":
        last = dispatch.current(item, attempt)
        require(last["state"] == "RESERVED" and "intent" not in last, "ATTEMPT_CONFLICT", 3)
        return last
    number = len(item["attempts"]) + 1
    require(number <= plan["input"]["job"]["max_attempts"], "ATTEMPT_LIMIT", 3)
    row = dict(
        run_id=plan["run_id"],
        attempt_id=attempt,
        number=number,
        approval_id=item["approval"]["approval_id"],
        plan_digest=store.plan_hash(plan),
        input_digest=plan["input_digest"],
        target=plan["selected"],
        observed_at=item["check"]["observed_at"],
        observation_digest=digest(evidence(item["check"])),
        proposed_at=created,
    )
    return dict(**row, binding=digest(["queue-cpu-claim", row]), state="RESERVED")


def proposal(plan: Record, item: Record, attempt: str, key: str, created: str) -> Record:
    last = claim(plan, item, attempt, created)
    job = plan["input"]["job"]
    grant = item["grants"][-1]
    body = item["contract"]
    source = plan["input"]["source"]
    ids = dict(run_id=plan["run_id"], attempt_id=attempt, runner=body["runner"])
    d = dict(
        entry=job["entry"],
        artifacts=body["artifacts"],
        manifest=source["manifest"],
        snapshot=source["snapshot"],
    )
    base = PurePosixPath(body["remote_home"]) / runtime.ROOT / ("job-" + attempt)
    spec = {
        k: body[k]
        for k in (
            "host",
            "uid",
            "executable",
            "executable_sha256",
            "env",
            "seconds",
            "output_bytes",
            "grace_seconds",
            "escalate",
        )
    }
    spec.update(
        entry=str(base / "launch.py"),
        entry_sha256=policy.hash_bytes(wire.launcher(ids, d)),
        cwd=str(base / "work"),
        argv=job["argv"],
    )
    c.validate_spec(spec)
    wire.verify_launch(dict(**ids, spec=spec), d)
    require(len(encode(d)) <= 21504, "MANIFEST_LIMIT")
    count = 2 + (d["manifest"]["bytes"] + policy.BLOCK - 1) // policy.BLOCK
    require(item["spent"] + count <= body["connections"], "CONNECTION_LIMIT", 3)
    expires = min(
        (datetime.fromisoformat(created) + timedelta(seconds=300)).isoformat(),
        grant["expires_at"],
        item["check"]["fresh_until"],
    )
    return dict(
        **ids,
        plan_id=key,
        mode="queue-cpu",
        protocol=2,
        action="freeze-upload-submit",
        created_at=created,
        expires_at=expires,
        operator=ledger.actor(),
        generation=1,
        queue_digest=store.plan_hash(plan),
        queue_input=plan["input_digest"],
        reservation=last["binding"],
        number=last["number"],
        target=plan["selected"],
        contract=body,
        grant=grant["grant_id"],
        evidence=evidence(item["check"]),
        binding=body["binding"],
        spec=spec,
        argv=c.command(spec),
        env=c.environment(spec),
        descriptor=d,
        request=job,
        input_digest=c.input_digest(spec),
        connections=count,
        spent=item["spent"],
    )


def refresh(
    db: sqlite3.Connection, home: Path, plan: Record, item: Record, review: Record | None = None
) -> bool:
    check = queue.evaluate(db, home, plan, item["check"])
    item["check"] = check
    if check["status"] != "ELIGIBLE" or (review and review["evidence"] != evidence(check)):
        item.pop("preview", None)
        store.save(db, plan, item, "cpu-defer")
        return False
    return True


def prepare(home: Path, run: str) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        authority.check(home, plan, item, 0)
        require(item["phase"] in ("QUEUED", "RESERVED"), "RECONCILE_FIRST", 3)
        queue.snapshot(home, plan)
        if refresh(db, home, plan, item):
            key = (
                item["attempts"][-1]["attempt_id"]
                if item["phase"] == "RESERVED"
                else c.identifier()
            )
            preview = proposal(plan, item, key, c.identifier(), c.now())
            queue.unexpired(preview, c.now())
            item["preview"] = preview
            store.save(db, plan, item, "cpu-plan")
            return dict(plan=preview, plan_digest=c.fingerprint("plan", preview))
    raise Problem("RESOURCE_RECHECK", 3)


def _review_plan(home: Path, run: str, expected: str, approved: Record | None = None) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        authority.production(plan)
        if any(a.get("intent", {}).get("plan_digest") == expected for a in item["attempts"]):
            return {}
        review = item.get("preview")
        require(review and expected == c.fingerprint("plan", review), "APPROVAL_MISMATCH", 3)
        assert review is not None
        authority.check(home, plan, item, review["connections"], review["grant"])
        queue.unexpired(review, c.now())
        raw = queue.snapshot(home, plan)
        if refresh(db, home, plan, item, review):
            key, created = review["attempt_id"], review["created_at"]
            require(
                encode(proposal(plan, item, key, review["plan_id"], created)) == encode(review),
                "PREVIEW_CHANGED",
                3,
            )
            if approved is None:
                store.save(db, plan, item, "cpu-review")
                return dict(review=review)
            require(approved == review, "PREVIEW_CHANGED", 3)
            if item["phase"] == "QUEUED":
                last = claim(plan, item, key, created)
                item["attempts"].append(dict(last, reserved_at=c.now()))
            sub = dispatch.consume(db, plan, item, review, expected)
            return dict(sub=sub, raw=raw)
    raise Problem("RESOURCE_RECHECK", 3)


def active(db: sqlite3.Connection, run: str, attempt: str) -> tuple[Record, Record, Record, Record]:
    plan, item = store.load(db, run)
    authority.production(plan)
    last = dispatch.current(item, attempt)
    require("intent" in last, "ATTEMPT_CONFLICT", 3)
    sub, state = ledger.load_current(db, run)
    require(state.get("queue_cpu") and sub["attempt_id"] == attempt, "ATTEMPT_CONFLICT", 3)
    return plan, item, sub, state


def accept(home: Path, sub: Record, data: Record, op: str) -> Record:
    with store.transaction(home) as db:
        plan, item, saved, state = active(db, sub["run_id"], sub["attempt_id"])
        require(saved == sub and data.get("boot") == state["boot_expected"], "BOOT_CHANGED", 5)
        if item["phase"] != "IN_FLIGHT":
            require(
                state["receipt"]
                and encode(data) == encode(dict(state["receipt"], verified=state["verified"])),
                "ATTEMPT_CONFLICT",
                3,
            )
            return queue.view(plan, item)
        ledger.merge_observation(sub, state, op, data)
        require(state["boot"] == state["boot_expected"], "BOOT_CHANGED", 5)
        if state["receipt"]["events"][-1]["kind"] == "exited":
            require(state["verified"], "INPUT_CHANGED", 5)
            dispatch.finish(plan, item, state["execution"])
        dispatch.persist(db, plan, item, state, "cpu-receipt")
        return queue.view(plan, item)


def _send(home: Path, review: Record, sub: Record, raw: bytes, op: str, payload: Record) -> Record:
    with store.transaction(home) as db:
        plan, item, saved, state = active(db, sub["run_id"], sub["attempt_id"])
        require(
            item["phase"] == "PREPARING"
            and saved == sub
            and state["grant"] == review["grant"]
            and c.fingerprint("plan", review) == sub["plan_digest"],
            "ATTEMPT_CONFLICT",
            3,
        )
        host, _ = authority.check(home, plan, item, 1, review["grant"])
        require(queue.snapshot(home, plan) == raw, "INPUT_CHANGED", 5)
        ok = refresh(db, home, plan, item, review)
        if ok:
            queue.unexpired(review, c.now())
            step = item["spent"] - review["spent"]
            final = review["connections"] - 1
            require(
                0 <= step <= final
                and op == ("hello" if step == 0 else "submit" if step == final else "put"),
                "ATTEMPT_CONFLICT",
                3,
            )
            item["spent"] += 1
            if op == "submit":
                require(payload == sub, "CONFLICT", 5)
                item["phase"] = item["attempts"][-1]["state"] = "IN_FLIGHT"
            dispatch.persist(db, plan, item, state, "cpu-intent/" + op)
    require(ok, "RESOURCE_RECHECK", 3)
    queue.unexpired(review, c.now())
    return exchange(home, host, sub, state, item["spent"], op, payload, review["grant"])


def exchange(
    home: Path,
    host: Host,
    sub: Record,
    state: Record,
    ordinal: int,
    op: str,
    payload: Record,
    grant: str,
) -> Record:
    context = dict(
        **c.reference(sub),
        ordinal=ordinal,
        grant=grant,
        operation=op,
        binding=sub["binding"],
        profile=host.profile,
    )
    with transport.recording(home, context):
        if op == "hello":
            result = controller._hello(home, host, sub["binding"], sub["runner"], snapshot=True)
            require(result["uid"] == sub["spec"]["uid"], "IDENTITY_MISMATCH", 5)
        else:
            result = controller._exchange(
                home, host, sub["binding"], sub["runner"], op, payload, snapshot=True
            )
        require(result.get("boot") == state["boot_expected"], "BOOT_CHANGED", 5)
        return result


def apply(home: Path, run: str, expected: str) -> Record:
    initial = _review_plan(home, run, expected)
    if not initial:
        return queue.show(home, run)
    review = initial["review"]
    operation.confirm(
        encode(dict(plan=review, digest=expected)).decode()
        + "\nApprove one CPU execution, SSH, upload, deadline TERM and possible residual files.",
        "UPLOAD AND SUBMIT " + review["attempt_id"],
    )
    intent = _review_plan(home, run, expected, review)
    if not intent:
        return queue.show(home, run)
    sub, raw = intent["sub"], intent["raw"]
    try:
        return _transfer(home, review, sub, raw)
    except (OSError, Problem, ValueError) as exc:
        code = exc.code if isinstance(exc, Problem) else "LOCAL_IO"
        with store.transaction(home) as db:
            plan, item = store.load(db, run)
            last = item["attempts"][-1]
            if last["attempt_id"] == sub["attempt_id"] and item["phase"] in (
                "PREPARING",
                "IN_FLIGHT",
            ):
                _, state = ledger.load_current(db, run)
                if not state["receipt"]:
                    state["failure"] = dict(code=code, at=c.now())
                    dispatch.persist(db, plan, item, state, "cpu-error/" + code)
        raise


def _transfer(home: Path, review: Record, sub: Record, raw: bytes) -> Record:
    d = review["descriptor"]
    _send(home, review, sub, raw, "hello", {})
    for offset in range(0, len(raw), policy.BLOCK):
        block = wire.block(offset, raw[offset : offset + policy.BLOCK])
        payload = dict(submission=sub, descriptor=d, block=block)
        reply = _send(home, review, sub, raw, "put", payload)
        end = offset + block["length"]
        ack = dict(
            **c.reference(sub),
            boot=review["contract"]["boot"],
            snapshot=d["snapshot"],
            end=end,
            ready=end == len(raw),
        )
        require(encode(reply) == encode(ack), "CONFLICT", 5)
    return accept(home, sub, _send(home, review, sub, raw, "submit", sub), "submit")
