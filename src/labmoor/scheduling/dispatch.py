"""Explicit CPU rehearsal against an injected local fixture. No SSH implementation."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .. import operation
from ..execution import bundle, controller, ledger, runtime
from ..execution import codec as c
from ..private import Record, decode, digest, encode, require
from ..snapshot import policy, results, wire
from . import queue, store


@dataclass(frozen=True)
class Fixture:
    host: str
    profile: str
    home: str
    uid: int
    executable: str
    executable_sha256: str
    exchange: Callable[[bytes], bytes]

    def identity(self) -> Record:
        c.path(self.home)
        return dict(
            host=self.host,
            profile=self.profile,
            home=self.home,
            uid=self.uid,
            executable=self.executable,
            executable_sha256=self.executable_sha256,
        )


def current(item: Record, attempt: str) -> Record:
    attempts = item["attempts"]
    require(attempts and attempts[-1]["attempt_id"] == attempt, "ATTEMPT_CONFLICT", 3)
    return dict(attempts[-1])


def proposal(
    plan: Record, last: Record, fixture: Fixture, artifacts: Record, key: str, created: str
) -> Record:
    job = plan["input"]["job"]
    require(
        plan["observation_source"] == "synthetic"
        and not job["gpu_count"]
        and not job["resources"]
        and not job["environment"],
        "UNSUPPORTED_BINDING",
        3,
    )
    target = plan["selected"]
    require(
        fixture.host == target["host"]
        and fixture.profile == target["profile"]
        and target == last["target"]
        and not target["devices"],
        "TARGET_CHANGED",
        3,
    )
    require(
        last["input_digest"] == plan["input_digest"]
        and last["plan_digest"] == store.plan_hash(plan),
        "QUEUE_LEDGER_CONFLICT",
        5,
    )
    queue.unexpired(plan, created)
    source = plan["input"]["source"]
    d = dict(
        entry=job["entry"],
        artifacts=artifacts,
        manifest=source["manifest"],
        snapshot=source["snapshot"],
    )
    ids = dict(
        run_id=plan["run_id"],
        attempt_id=last["attempt_id"],
        runner=bundle.build(snapshot=True)["runner"],
    )
    base = PurePosixPath(fixture.home) / runtime.ROOT / ("job-" + last["attempt_id"])
    spec = dict(
        host=fixture.host,
        uid=fixture.uid,
        executable=fixture.executable,
        executable_sha256=fixture.executable_sha256,
        entry=str(base / "launch.py"),
        entry_sha256=policy.hash_bytes(wire.launcher(ids, d)),
        cwd=str(base / "work"),
        argv=job["argv"],
        env={"OMP_NUM_THREADS": "1"},
        seconds=30,
        output_bytes=65536,
        grace_seconds=2,
        escalate=False,
    )
    c.validate_spec(spec)
    wire.verify_launch(dict(**ids, spec=spec), d)
    require(len(encode(d)) <= 21504, "MANIFEST_LIMIT")
    return dict(
        **ids,
        plan_id=key,
        mode="queue-fixture",
        protocol=2,
        action="local-fixture",
        created_at=created,
        expires_at=plan["expires_at"],
        operator=ledger.actor(),
        generation=1,
        queue_digest=store.plan_hash(plan),
        queue_input=plan["input_digest"],
        reservation=last["binding"],
        number=last["number"],
        target=target,
        fixture=fixture.identity(),
        binding=c.fingerprint("local-fixture", [target, fixture.identity()]),
        spec=spec,
        argv=c.command(spec),
        env=c.environment(spec),
        descriptor=d,
        request=job,
        input_digest=c.input_digest(spec),
        connections=2 + (d["manifest"]["bytes"] + policy.BLOCK - 1) // policy.BLOCK,
    )


def prepare(home: Path, run: str, attempt: str, fixture: Fixture, artifacts: Record) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        last = current(item, attempt)
        require(item["phase"] == last["state"] == "RESERVED", "ATTEMPT_CONFLICT", 3)
        queue.snapshot(home, plan)
        preview = proposal(plan, last, fixture, artifacts, c.identifier(), c.now())
        if any("intent" in a for a in item["attempts"]):
            _, previous = ledger.load(db, run)
            require(
                previous["fixture"] == fixture.identity()
                and previous["workflow"] == preview["descriptor"],
                "TARGET_CHANGED",
                3,
            )
        check = queue.evaluate(db, home, plan, item["check"])
        item["check"] = check
        if check["status"] == "ELIGIBLE":
            item["preview"] = preview
        store.save(db, plan, item, "prepare")
    require(check["status"] == "ELIGIBLE", "RESOURCE_RECHECK", 3)
    return dict(plan=preview, plan_digest=c.fingerprint("plan", preview))


def persist(db: sqlite3.Connection, plan: Record, item: Record, state: Record, op: str) -> None:
    run = item["run_id"]
    db.execute("UPDATE runs SET state=? WHERE id=?", (encode(state), run))
    row = db.execute("SELECT approval,submission FROM runs WHERE id=?", (run,)).fetchone()
    item["attempts"][-1]["intent"].update(
        execution=state["execution"], record_digest=digest([decode(row[0]), decode(row[1]), state])
    )
    store.save(db, plan, item, op)
    store.verify_attempts(db, plan, item)


def consume(
    db: sqlite3.Connection, plan: Record, item: Record, preview: Record, expected: str
) -> Record:
    approval, sub, state = ledger.build_intent(preview, expected)
    run = sub["run_id"]
    state.update(target=plan["selected"])
    if preview["mode"] == "queue-cpu":
        state.update(
            queue_cpu=True, grant=preview["grant"], boot_expected=preview["contract"]["boot"]
        )
    else:
        state.update(local_fixture=True, fixture=preview["fixture"])
    key = preview["plan_id"]
    db.execute(
        "INSERT INTO plans VALUES(?,?,?,?)", (key, expected, preview["mode"], encode(preview))
    )
    # The previous terminal row stays immutable and remains bound to its original plan.
    if db.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
        _, old = ledger.load(db, run)
        require(old["execution"] in ("FAILED", "NOT_SENT"), "RECONCILE_FIRST", 3)
        db.execute("INSERT INTO queue_history SELECT * FROM runs WHERE id=?", (run,))
        db.execute("DELETE FROM runs WHERE id=?", (run,))
    db.execute(
        "INSERT INTO runs VALUES(?,?,?,?,?,?)",
        (run, sub["attempt_id"], key, encode(approval), encode(sub), encode(state)),
    )
    item["phase"] = "PREPARING"
    item.pop("preview")
    item["attempts"][-1].update(
        state="PREPARING",
        intent=dict(
            plan_id=key,
            plan_digest=expected,
            approval_id=approval["approval_id"],
            submission_digest=sub["submission_digest"],
        ),
    )
    persist(db, plan, item, state, "execution-intent")
    return sub


def validate_preview(
    plan: Record, item: Record, attempt: str, fixture: Fixture, expected: str
) -> Record:
    require(plan["observation_source"] == "synthetic", "FIXTURE_REQUIRED", 3)
    last = current(item, attempt)
    if "intent" in last:
        require(last["intent"]["plan_digest"] == expected, "APPROVAL_MISMATCH", 3)
        return {}
    preview = item.get("preview")
    require(preview and item["phase"] == last["state"] == "RESERVED", "ATTEMPT_CONFLICT", 3)
    assert preview is not None
    require(expected == c.fingerprint("plan", preview), "APPROVAL_MISMATCH", 3)
    queue.unexpired(preview, c.now())
    candidate = proposal(
        plan,
        last,
        fixture,
        preview["descriptor"]["artifacts"],
        preview["plan_id"],
        preview["created_at"],
    )
    require(encode(preview) == encode(candidate), "PREVIEW_CHANGED", 3)
    return candidate


def apply(home: Path, run: str, attempt: str, expected: str, fixture: Fixture) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        review = validate_preview(plan, item, attempt, fixture, expected)
        if not review:
            return queue.view(plan, item)
    operation.confirm(
        json.dumps(dict(plan=review, digest=expected), sort_keys=True)
        + "\nApprove one local fixture execution. No SSH. No isolation.",
        "EXECUTE LOCAL " + attempt,
    )
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        preview = validate_preview(plan, item, attempt, fixture, expected)
        if not preview:
            return queue.view(plan, item)
        require(preview == review, "PREVIEW_CHANGED", 3)
        raw = queue.snapshot(home, plan)
        item["check"] = queue.evaluate(db, home, plan, item["check"])
        queue.unexpired(plan, item["check"]["checked_at"])
        if item["check"]["status"] != "ELIGIBLE":
            store.save(db, plan, item, "defer")
            return queue.view(plan, item)
        sub = consume(db, plan, item, preview, expected)
    return _send(home, sub, preview["descriptor"], raw, fixture)


def rpc(fixture: Fixture, op: str, payload: Record) -> Record:
    request = c.identifier()
    raw = fixture.exchange(wire.frame(request, op, payload))
    return dict(wire.parse(raw, (request, op))["payload"])


def hello(fixture: Fixture, sub: Record) -> str:
    response = controller.verify_hello(rpc(fixture, "hello", {}), sub["runner"], snapshot=True)
    require(response["uid"] == sub["spec"]["uid"], "IDENTITY_MISMATCH", 5)
    return str(response["boot"])


def _send(home: Path, sub: Record, d: Record, raw: bytes, fixture: Fixture) -> Record:
    run, attempt = sub["run_id"], sub["attempt_id"]
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        current(item, attempt)
        saved, state = ledger.load(db, run)
        require(
            item["phase"] == "PREPARING"
            and saved == sub
            and state.get("fixture") == fixture.identity()
            and d == state["workflow"]
            and queue.snapshot(home, plan) == raw,
            "ATTEMPT_CONFLICT",
            3,
        )
    boot = hello(fixture, sub)
    for offset in range(0, len(raw), policy.BLOCK):
        # A fence cannot recall an outstanding put. Check again before each new block.
        with store.transaction(home) as db:
            _, item = store.load(db, run)
            current(item, attempt)
            require(item["phase"] == "PREPARING", "ATTEMPT_CONFLICT", 3)
        require(c.now() < sub["expires_at"], "APPROVAL_EXPIRED", 3)
        chunk = wire.block(offset, raw[offset : offset + policy.BLOCK])
        reply = rpc(fixture, "put", dict(submission=sub, descriptor=d, block=chunk))
        end = offset + chunk["length"]
        expected = dict(
            **c.reference(sub), boot=boot, snapshot=d["snapshot"], end=end, ready=end == len(raw)
        )
        require(encode(reply) == encode(expected), "CONFLICT", 5)
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        current(item, attempt)
        saved, state = ledger.load(db, run)
        require(
            item["phase"] == "PREPARING"
            and sub == saved
            and state.get("fixture") == fixture.identity(),
            "ATTEMPT_CONFLICT",
            3,
        )
        queue.unexpired(plan, c.now())
        item["check"] = queue.evaluate(db, home, plan, item["check"])
        if item["check"]["status"] != "ELIGIBLE":
            store.save(db, plan, item, "defer-submit")
            return queue.view(plan, item)
        queue.unexpired(plan, c.now())
        state["fixture_boot"] = boot
        item["phase"] = item["attempts"][-1]["state"] = "IN_FLIGHT"
        persist(db, plan, item, state, "submit-intent")
    # Only this transaction winner may cross the submission boundary.
    require(c.now() < sub["expires_at"], "APPROVAL_EXPIRED", 3)
    return _accept(home, run, attempt, rpc(fixture, "submit", sub))


def finish(plan: Record, item: Record, outcome: str) -> None:
    last = item["attempts"][-1]
    last.update(state=outcome, changed_at=c.now())
    phase = outcome
    if outcome in ("NOT_SENT", "FAILED"):
        phase = "QUEUED" if last["number"] < plan["input"]["job"]["max_attempts"] else "EXHAUSTED"
    item["phase"] = phase


def abort_unsent(home: Path, run: str, attempt: str) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        require(plan["observation_source"] == "synthetic", "FIXTURE_REQUIRED", 3)
        current(item, attempt)
        require(item["phase"] == "PREPARING", "RECONCILE_FIRST", 3)
    operation.confirm(
        "Fence this local sender before submission. Temporary files may remain.",
        "ABORT UNSENT " + attempt,
    )
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        current(item, attempt)
        require(item["phase"] == "PREPARING", "RECONCILE_FIRST", 3)
        _, state = ledger.load(db, run)
        state.update(execution="NOT_SENT", reason="FENCED_BEFORE_SUBMIT")
        finish(plan, item, "NOT_SENT")
        persist(db, plan, item, state, "abort-unsent")
        return queue.view(plan, item)


def _accept(home: Path, run: str, attempt: str, data: Record) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        current(item, attempt)
        sub, state = ledger.load(db, run)
        require(state.get("local_fixture"), "FIXTURE_REQUIRED", 3)
        if item["phase"] != "IN_FLIGHT":
            require(
                state["receipt"]
                and encode(data) == encode(dict(state["receipt"], verified=state["verified"])),
                "ATTEMPT_CONFLICT",
                3,
            )
            return queue.view(plan, item)
        require(state["fixture_boot"] == data.get("boot"), "BOOT_CHANGED", 5)
        ledger.merge_observation(sub, state, "reconcile", data)
        require(state["boot"] == state["fixture_boot"], "BOOT_CHANGED", 5)
        if state["receipt"]["events"][-1]["kind"] == "exited":
            finish(plan, item, state["execution"])
        persist(db, plan, item, state, "receipt")
        return queue.view(plan, item)


def reconcile(home: Path, run: str, attempt: str, fixture: Fixture) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        last = current(item, attempt)
        require("intent" in last, "ATTEMPT_CONFLICT", 3)
        sub, state = ledger.load(db, run)
        require(state.get("fixture") == fixture.identity(), "TARGET_CHANGED", 3)
        if item["phase"] != "IN_FLIGHT":
            return queue.view(plan, item)
    require(hello(fixture, sub) == state["fixture_boot"], "BOOT_CHANGED", 5)
    return _accept(home, run, attempt, rpc(fixture, "reconcile", c.reference(sub)))


def recover(home: Path, run: str, attempt: str, fixture: Fixture) -> Record:
    with store.transaction(home) as db:
        _, item = store.load(db, run)
        last = current(item, attempt)
        require(last["state"] in ("SUCCEEDED", "FAILED", "CANCELLED"), "ARTIFACT_DENIED", 3)
        sub, state = ledger.load(db, run)
        require(
            state["verified"] and state.get("fixture") == fixture.identity(), "ARTIFACT_DENIED", 3
        )
    rule = state["workflow"]["artifacts"]
    review = dict(selection=rule, reference=c.reference(sub), fixture=fixture.identity())
    operation.confirm(json.dumps(review, sort_keys=True), "RECOVER LOCAL " + attempt)

    def recheck() -> None:
        with store.transaction(home) as db:
            _, latest = store.load(db, run)
            current(latest, attempt)
            saved, _ = ledger.load_current(db, run)
            require(saved == sub, "ATTEMPT_CONFLICT", 3)

    recheck()
    boot = hello(fixture, sub)
    require(boot == state["fixture_boot"], "BOOT_CHANGED", 5)

    def fetch(req: Record) -> Record:
        recheck()
        reply = rpc(fixture, "pull", req)
        require(reply.get("boot") == boot, "BOOT_CHANGED", 5)
        return reply

    used = 0
    for name in rule["paths"]:
        body, stamp = results.read_artifact(sub, rule, name, fetch, used)
        used += len(body)
        with store.transaction(home) as db:
            plan, item = store.load(db, run)
            current(item, attempt)
            _, latest = ledger.load(db, run)
            old = latest["artifacts"].get(name)
            require(not old or all(old[k] == v for k, v in stamp.items()), "ARTIFACT_CHANGED", 5)
            parts = name.split("/")
            path = policy.folder(results.location(home, sub), "artifacts", *parts[:-1]) / parts[-1]
            policy.publish(path, body)
            require(policy.stable(path, len(body)) == body, "ARTIFACT_CHANGED", 5)
            latest["artifacts"][name] = dict(
                **stamp, path=str(path), status="VERIFIED", synced_at=c.now()
            )
            persist(db, plan, item, latest, "artifact")
    result = results.summary(home, run)
    require(result["run"]["attempt_id"] == attempt, "ATTEMPT_CONFLICT", 3)
    return result
