"""Local approval, immutable queue inputs and manual cooperative reservations."""

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .. import operation
from ..execution import codec, ledger
from ..private import Problem, Record, digest, encode, local_file, require
from ..snapshot import policy
from . import planner, spec, store


def preview(home: Path, path: Path, fixture: Path | None = None) -> Record:
    origin = "synthetic" if fixture else "p01-cache"
    with store.transaction(home) as db:
        held = store.reservations(db, origin)
    inputs, _ = spec.inputs(home, path, fixture)
    job = inputs["job"]
    nodes = spec.observations(home, job["hosts"], fixture, gpu=bool(job["gpu_count"]))
    now = codec.now()
    evaluation = planner.evaluate(job, nodes, now, held)
    plan = dict(
        version=1,
        plan_id=codec.identifier(),
        run_id=codec.identifier(),
        created_at=now,
        expires_at=(datetime.fromisoformat(now) + timedelta(seconds=300)).isoformat(),
        operator=ledger.actor(),
        generation=1,
        action="freeze-local-queue",
        declaration=str(local_file(path).absolute()),
        fixture=str(fixture.absolute()) if fixture else None,
        observation_source=origin,
        input=inputs,
        input_digest=digest(["queue-input-v1", inputs]),
        **evaluation,
        dispatch_eligible=False,
        dispatch_blocks=planner.capabilities(job, fixture is not None),
        reservation="cooperative-local",
        requires_recheck=True,
    )
    key = store.plan_hash(plan)
    with store.transaction(home) as db:
        db.execute("INSERT INTO queue_plans VALUES(?,?,?)", (plan["plan_id"], key, encode(plan)))
        ledger.audit(db, plan["plan_id"], "queue/plan", key)
    return dict(plan=plan, plan_digest=key)


def fixture_of(plan: Record) -> Path | None:
    return Path(plan["fixture"]) if plan["fixture"] else None


def inspect_source(home: Path, plan: Record) -> bytes:
    actual, data = spec.inputs(home, Path(plan["declaration"]), fixture_of(plan))
    require(actual == plan["input"], "PREVIEW_CHANGED", 3)
    return data


def snapshot(home: Path, plan: Record, data: bytes | None = None) -> bytes:
    info = plan["input"]["source"]
    manifest = info["manifest"]
    require(info["snapshot"] == policy.manifest_id(manifest), "SNAPSHOT_MISMATCH", 5)
    folder = home.absolute() / "snapshots"
    if data is not None:
        folder = policy.folder(home.absolute(), "snapshots")
        policy.unpack(manifest, data)
        policy.publish(folder / info["snapshot"], data)
    raw = policy.stable(folder / info["snapshot"], policy.TOTAL)
    policy.unpack(manifest, raw)
    return raw


def evaluate(
    db: sqlite3.Connection, home: Path, plan: Record, previous: Record | None = None
) -> Record:
    target = plan["selected"]
    require(target, "NO_CANDIDATE", 3)
    host = target["host"]
    held = store.reservations(db, plan["observation_source"], plan["run_id"])
    job = plan["input"]["job"]
    gpu = bool(job["gpu_count"])
    nodes = spec.observations(home, job["hosts"] if gpu else [host], fixture_of(plan), gpu=gpu)
    now = codec.now()
    row = planner.candidate(
        job,
        host,
        nodes.get(host, {}),
        now,
        held,
        target,
        conflict=host in planner.gpu_conflicts(job, nodes),
    )
    return ordered(db, plan, row, now, target, previous)


def ordered(
    db: sqlite3.Connection,
    plan: Record,
    row: Record,
    now: str,
    target: Record,
    previous: Record | None = None,
) -> Record:
    """Keep the per-Run, per-endpoint floor even after a refused change of placement."""
    host = target["host"]
    original = next(r for r in plan["candidates"] if r["host"] == host)
    fields = ("host", "profile", "mode", "binding")
    floor = None
    sample: str | None = None
    if all(original["target"][k] == target[k] for k in fields) and not any(
        code in original["blocked"]
        for code in (
            "OBSERVATION_FUTURE",
            "TRUST_UNVERIFIED",
            "NOT_AUTHORIZED",
            "ISOLATED",
            "ISOLATION_UNKNOWN",
        )
    ):
        floor = original["observed_at"]
        sample = digest(original["observed"])
    if previous and previous["latest_observation"]:
        floor, sample = previous["latest_observation"], previous.get("latest_digest")
    key = digest(["queue-order-v1", plan["run_id"], [target[k] for k in fields]])
    # Also honor an unconsumed pre-D enqueue watermark.
    keys = [key]
    if plan["selected"]["host"] == host and target == plan["selected"]:
        keys.append(plan["plan_id"])
    for ident in keys:
        prior = db.execute("SELECT at,sample FROM queue_order WHERE plan=?", (ident,)).fetchone()
        if prior and (not floor or prior[0] > floor):
            floor, sample = prior
        elif prior and prior[0] == floor and prior[1] != sample:
            sample = None
    observed = row["observed"]
    at = row["observed_at"]
    if (
        at
        and at <= now
        and observed.get("trusted") is True
        and observed.get("authorized") is True
        and observed.get("isolated") is False
        and not observed.get("issue")
        and all(observed.get(k) == target[k] for k in ("host", "profile", "mode", "binding"))
    ):
        # Devices and capacity are measured facts. A negative sample is evidence too.
        identity = digest(observed)
        if not floor or at > floor:
            floor, sample = at, identity
        elif at < floor:
            row["blocked"].append("OBSERVATION_ROLLBACK")
        elif identity != sample:
            # No causal order within one clock tick. Require a strictly newer observation.
            sample = None
            row["blocked"].append("OBSERVATION_CONFLICT")
        db.execute("INSERT OR REPLACE INTO queue_order VALUES(?,?,?)", (key, floor, sample))
    if row["blocked"]:
        row["status"] = "BLOCKED"
    return dict(row, checked_at=now, latest_observation=floor, latest_digest=sample)


def unexpired(plan: Record, now: str) -> None:
    require(plan["created_at"] <= now < plan["expires_at"], "APPROVAL_EXPIRED", 3)


def view(plan: Record, item: Record, *, detail: bool = True) -> Record:
    now = codec.now()
    check = item["check"]
    phase = item["phase"]
    status = phase
    resource_state = check["status"]
    if resource_state == "ELIGIBLE" and not check["observed_at"] <= now < check["fresh_until"]:
        resource_state = "WAITING"
    valid_window = plan["created_at"] <= now < plan["expires_at"]
    if phase == "QUEUED":
        status = resource_state if valid_window else "EXPIRED"
    result: Record = dict(
        run_id=plan["run_id"],
        plan_id=plan["plan_id"],
        phase=phase,
        status=status,
        resource_state=resource_state,
        approval_in_window=valid_window,
        reservation="cooperative-local",
        target=plan["selected"],
        input_digest=plan["input_digest"],
        observation_source=plan["observation_source"],
        checked_at=check["checked_at"],
        expires_at=plan["expires_at"],
        dispatch_eligible=False,
        dispatch_blocks=plan["dispatch_blocks"],
        requires_recheck=True,
        attempts_used=len(item["attempts"]),
        max_attempts=plan["input"]["job"]["max_attempts"],
    )
    if resource_state == "WAITING":
        result["waiting"] = check["waiting"] or ["STALE"]
    if check["blocked"]:
        result["blocked"] = check["blocked"]
    if phase in ("IN_FLIGHT", "AMBIGUOUS"):
        result["required_action"] = "RECONCILE_ORIGINAL_ATTEMPT"
    if phase == "PREPARING":
        result["required_action"] = "CHECK_UNSENT_INTENT"
    if item["attempts"] and "intent" in item["attempts"][-1]:
        last = item["attempts"][-1]
        kind = "queue_cpu" if plan["observation_source"] == "p01-cache" else "local_fixture"
        result[kind] = dict(attempt_id=last["attempt_id"], **last["intent"])
    if detail:
        result.update(
            placement_history=item.get("placement_history", []),
            approval=item["approval"],
            attempts=item["attempts"],
            last_check=check,
            frozen_input=plan["input"],
        )
    return result


def show(home: Path, key: str) -> Record:
    with store.transaction(home) as db:
        return view(*store.load(db, key))


def listing(home: Path) -> Record:
    with store.transaction(home) as db:
        return dict(items=[view(*store.load(db, k), detail=False) for k in store.keys(db)])


def explain(home: Path, key: str) -> Record:
    with store.transaction(home) as db:
        plan = store.load_plan(db, key)
        return dict(plan=plan, plan_digest=store.plan_hash(plan))


def confirm(body: Record, words: str) -> None:
    operation.confirm(
        json.dumps(body, sort_keys=True) + "\nLocal queue only. No remote execution. "
        "Reservations are cooperative and best effort.",
        words,
    )


def enqueue(home: Path, key: str, expected: str) -> Record:
    with store.transaction(home) as db:
        plan = store.load_plan(db, key)
        require(plan["action"] == "freeze-local-queue", "NOT_ENQUEUE_PLAN", 3)
        require(store.plan_hash(plan) == expected, "APPROVAL_MISMATCH", 3)
        run = plan["run_id"]
        if db.execute("SELECT 1 FROM queue_runs WHERE plan=?", (key,)).fetchone():
            return view(*store.load(db, run))
        unexpired(plan, codec.now())
        initial = evaluate(db, home, plan)
    require(not initial["blocked"], "REPLAN_REQUIRED", 3)
    inspect_source(home, plan)
    confirm(dict(plan=plan, plan_digest=expected), "ENQUEUE " + key)
    with store.transaction(home) as db:
        require(store.load_plan(db, key) == plan, "PREVIEW_CHANGED", 3)
        if db.execute("SELECT 1 FROM queue_runs WHERE plan=?", (key,)).fetchone():
            return view(*store.load(db, run))
        unexpired(plan, codec.now())
        data = inspect_source(home, plan)
        require(inspect_source(home, plan) == data, "PREVIEW_CHANGED", 3)
        check = evaluate(db, home, plan)
        if not check["blocked"]:
            return freeze(db, home, plan, data, check, expected)
    raise Problem("REPLAN_REQUIRED", 3)


def freeze(
    db: sqlite3.Connection, home: Path, plan: Record, data: bytes, check: Record, expected: str
) -> Record:
    run = plan["run_id"]
    snapshot(home, plan, data)
    at = codec.now()
    unexpired(plan, at)
    approval = dict(
        approval_id=codec.identifier(),
        plan_digest=expected,
        operator=ledger.actor(),
        generation=1,
        action=plan["action"],
        consumed_at=at,
        expires_at=plan["expires_at"],
        target=plan["selected"],
    )
    item: Record = dict(run_id=run, phase="QUEUED", attempts=[], approval=approval, check=check)
    store.save(db, plan, item, "enqueue")
    return view(plan, item)


def reconcile(home: Path, key: str) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, key)
        if item["phase"] in ("QUEUED", "RESERVED"):
            snapshot(home, plan)
            item["check"] = evaluate(db, home, plan, item["check"])
            store.save(db, plan, item, "reconcile")
        return view(plan, item)


def reserve(home: Path, key: str, number: int, expected: str) -> Record:
    """Allocate an unsent local attempt. The caller supplies the next number for deduplication."""
    with store.transaction(home) as db:
        plan, item = store.load(db, key)
        require(expected == store.plan_hash(plan), "APPROVAL_MISMATCH", 3)
        require(item["phase"] not in ("AMBIGUOUS", "PREPARING", "IN_FLIGHT"), "RECONCILE_FIRST", 3)
        if 1 <= number <= len(item["attempts"]):
            return view(plan, item)
        require(item["phase"] != "EXHAUSTED", "ATTEMPT_LIMIT", 3)
        require(
            item["phase"] == "QUEUED" and number == len(item["attempts"]) + 1, "ATTEMPT_CONFLICT", 3
        )
        unexpired(plan, codec.now())
        snapshot(home, plan)
        current = evaluate(db, home, plan, item["check"])
        item["check"] = current
        unexpired(plan, current["checked_at"])
        if current["status"] == "ELIGIBLE":
            require(number <= plan["input"]["job"]["max_attempts"], "ATTEMPT_LIMIT", 3)
            attempt = dict(
                run_id=key,
                attempt_id=codec.identifier(),
                number=number,
                approval_id=item["approval"]["approval_id"],
                plan_digest=expected,
                input_digest=plan["input_digest"],
                target=plan["selected"],
                observed_at=current["observed_at"],
                observation_digest=digest(current),
                reserved_at=current["checked_at"],
            )
            item["attempts"].append(
                dict(**attempt, binding=digest(["queue-attempt-v1", attempt]), state="RESERVED")
            )
            item["phase"] = "RESERVED"
        store.save(db, plan, item, "reserve")
        return view(plan, item)


def manage(home: Path, key: str, action: str, attempt: str | None = None) -> Record:
    require(action in ("cancel", "release", "hold"), "INVALID_ACTION")
    with store.transaction(home) as db:
        plan, item = store.load(db, key)
        phase = item["phase"]
        if phase == "CANCELLED" and action == "cancel":
            return view(plan, item)
        require(phase not in ("AMBIGUOUS", "PREPARING", "IN_FLIGHT"), "RECONCILE_FIRST", 3)
        require(phase in ("QUEUED", "RESERVED"), "QUEUE_CLOSED", 3)
        if action != "cancel":
            require(
                phase == "RESERVED" and item["attempts"][-1]["attempt_id"] == attempt,
                "ATTEMPT_CONFLICT",
                3,
            )
    confirm(view(plan, item), action.upper() + " " + key)
    with store.transaction(home) as db:
        require(store.load(db, key) == (plan, item), "QUEUE_CHANGED", 3)
        if phase == "RESERVED":
            last = item["attempts"][-1]
            last.update(
                state={"release": "RELEASED", "cancel": "CANCELLED", "hold": "AMBIGUOUS"}[action],
                changed_at=codec.now(),
            )
        if action == "hold":
            item["phase"] = "AMBIGUOUS"
        elif action == "cancel":
            item["phase"] = "CANCELLED"
        else:
            item["phase"] = (
                "EXHAUSTED"
                if len(item["attempts"]) >= plan["input"]["job"]["max_attempts"]
                else "QUEUED"
            )
        store.save(db, plan, item, action)
        return view(plan, item)
