"""Operator approval, backpressure and worker scheduling on disposable local CPU roots."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from test_controller_decisions import project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_lifecycle import online as online
from test_controller_lifecycle import wait_for
from test_controller_plan_watch import complete, copy_ledger
from test_controller_reviews import grant

from labmoor.controller import client, continuation, identity, operations, racing, store, worker
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest


def design(key, **changes):
    base = dict(
        project=key, seeds=[2, 5], rates=[20, 80], epochs=[1, 2], metric="val_loss", target=None
    )
    return dict(base, **changes)


def consent(service, key, **changes):
    spec = design(key, **changes)
    before = service.db.total_changes
    preview = operations.handle(service, "race-preview", spec)["preview"]
    assert service.db.total_changes == before
    return dict(spec, reviewed=preview["digest"], request=identity.new_id())


def launch(service, key, **changes):
    payload = consent(service, key, **changes)
    return operations.handle(service, "race-start", payload)["race"]


def detail(service, receipt):
    return operations.handle(service, "race", dict(race=receipt["id"]))["race"]


def finish_first(service):
    for _ in range(4):
        task = worker.claim(service)
        assert task and task["epochs"] == 1
        complete(service, task)


def counts(service):
    return {
        name: service.db.execute("SELECT count(*) FROM " + name).fetchone()[0]
        for name in ("races", "race_rounds", "race_ends", "events", "tasks", "plans", "requests")
    }


def test_worker_resolves_fully_blocked_grid_before_going_idle(service, monkeypatch):
    receipt = launch(service, project(service))
    monkeypatch.setattr(continuation, "runtime", lambda: "b" * 64)
    # The final queued task became BLOCKED during this pass. No client or timer should be
    # needed to settle the now-terminal grid and release an active slot.
    assert worker.claim(service) is None
    info = detail(service, receipt)
    assert {t["state"] for t in info["rounds"][0]["trials"]} == {"BLOCKED"}
    assert info["state"] == "INCOMPLETE"
    assert racing.next_expiry(service) is None
    store.verify(service.db)


def test_operator_read_is_private_and_rechecks_unchanged_consent(service, monkeypatch):
    key = project(service)
    params = consent(service, key)
    before = counts(service)
    with pytest.raises(Problem, match="RACE_REVIEW_REQUIRED"):
        operations.handle(service, "race-start", dict(params, target=0))
    with monkeypatch.context() as m:
        m.setattr(continuation, "runtime", lambda: "f" * 64)
        with pytest.raises(Problem, match="RACE_REVIEW_REQUIRED"):
            operations.handle(service, "race-start", params)
    assert counts(service) == before
    receipt = operations.handle(service, "race-start", params)["race"]
    with pytest.raises(Problem, match="REQUEST_CONFLICT"):
        operations.handle(service, "race-start", dict(params, target=0))
    for role in ("read", "prepare", "execute"):
        actor = grant(service, key, role)
        for operation, fields in (
            ("race-preview", design(key)),
            ("race-start", params),
            ("race", dict(race=receipt["id"])),
            ("races", dict(project=key)),
            (
                "race-close",
                dict(race=receipt["id"], revision=receipt["revision"], request=identity.new_id()),
            ),
        ):
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                operations.handle(service, operation, fields, actor)
        events = operations.handle(service, "events", dict(limit=50), actor)["items"]
        assert any(e["kind"] == "TASK" for e in events)
        assert all(not e["kind"].startswith("RACE_") for e in events)
    assert any(e["kind"] == "RACE_ROUND" for e in operations.handle(service, "events", {})["items"])
    store.verify(service.db)


def test_paged_history_is_pinned_to_project_and_four_global_slots(service):
    left, right = project(service), project(service, "第二组")
    created = [launch(service, key) for key in (left, right, left, right)]
    assert 0 < racing.next_expiry(service) <= 300
    before = counts(service)
    with pytest.raises(Problem, match="RACE_LIMIT"):
        launch(service, left)
    assert counts(service) == before
    page = operations.handle(service, "races", dict(project=left, limit=1))
    assert [x["id"] for x in page["items"]] == [created[2]["id"]]
    assert page["next"]
    item = created[0]
    with pytest.raises(Problem, match="RACE_REVIEW_REQUIRED"):
        write(service, "race-close", race=item["id"], revision=item["revision"] - 1)
    closed = write(service, "race-close", race=item["id"], revision=item["revision"])["race"]
    assert closed["state"] == "CLOSED"
    launch(service, left)
    rest = operations.handle(service, "races", dict(project=left, limit=1, before=page["next"]))
    assert rest["next"] is None
    assert [x["id"] for x in rest["items"]] == [item["id"]]
    assert rest["items"][0]["state"] == "CLOSED"
    assert counts(service)["tasks"] == 20
    store.verify(service.db)


@pytest.mark.parametrize("action", ["race-start", "race-close"])
def test_duplicate_request_keys_for_one_issuance_cannot_survive_audit(service, action):
    receipt = launch(service, project(service))
    write(service, "race-close", race=receipt["id"], revision=receipt["revision"])
    store.verify(service.db)
    with closing(copy_ledger(service)) as db:
        row = dict(db.execute("SELECT * FROM requests WHERE action=?", (action,)).fetchone())
        row["request"] = identity.new_id()
        row["stamp"] = digest(
            [row["actor"], row["request"], row["args_digest"], decode(row["response"])]
        )
        db.execute(
            "INSERT INTO requests VALUES(:actor,:request,:action,:args_digest,:response,:stamp)",
            row,
        )
        with pytest.raises(Problem, match="REQUEST_CHANGED"):
            store.verify(db)


def test_queue_pressure_rolls_back_all_drafts_and_promotes_once_on_resume(service, monkeypatch):
    key = project(service)
    before = counts(service)
    with monkeypatch.context() as m:
        m.setattr(operations, "MAX_QUEUE", 3)
        with pytest.raises(Problem, match="QUEUE_FULL"):
            launch(service, key)
    assert counts(service) == before
    receipt = launch(service, key)
    finish_first(service)
    assert detail(service, receipt)["rounds"][0]["decision"]["outcome"] == "PROMOTE"
    before = counts(service)
    with monkeypatch.context() as m:
        m.setattr(operations, "MAX_QUEUE", 1)
        for _ in range(2):
            assert worker.claim(service) is None
            assert counts(service) == before
    write(service, "pause")
    assert worker.claim(service) is None
    write(service, "drain")
    with pytest.raises(Problem, match="DRAINING"):
        launch(service, key)
    assert worker.claim(service) is None and store.mode(service.db) == "PAUSED"
    assert counts(service)["plans"] == 1
    write(service, "resume")
    job = worker.claim(service)
    assert job["epochs"] == 2
    with pytest.raises(Problem, match="RACE_REVIEW_REQUIRED"):
        write(service, "race-close", race=receipt["id"], revision=receipt["revision"])
    complete(service, job)
    complete(service, worker.claim(service))
    assert worker.claim(service) is None
    data = detail(service, receipt)
    assert data["state"] == "COMPLETE" and len(data["plans"]) == 2
    assert data["used_trials"] == 6 and data["used_work"] == 8
    assert counts(service)["plans"] == 2
    store.verify(service.db)


@pytest.mark.parametrize("when", ["paused", "waiting", "after-insert", "runtime"])
def test_deadline_or_environment_change_never_leaves_extra_plans(service, monkeypatch, when):
    if when == "paused":
        write(service, "pause")
    receipt = launch(service, project(service))
    if when != "paused":
        finish_first(service)
    if when == "runtime":
        monkeypatch.setattr(continuation, "runtime", lambda: "f" * 64)
    elif when == "after-insert":
        original = operations.enqueue

        def cross_deadline(db, scope, args):
            result = original(db, scope, args)
            monkeypatch.setattr(codec, "now", lambda: receipt["expires"])
            return result

        monkeypatch.setattr(operations, "enqueue", cross_deadline)
    else:
        monkeypatch.setattr(codec, "now", lambda: receipt["expires"])
    assert worker.claim(service) is None
    result = detail(service, receipt)
    assert result["state"] == ("INPUT_CHANGED" if when == "runtime" else "EXPIRED")
    assert result["plans"] == receipt["plans"]
    assert counts(service)["tasks"] == 4 and counts(service)["plans"] == 1
    assert racing.next_expiry(service) is None
    if when == "paused":
        write(service, "resume")
        finish_first(service)
        assert worker.claim(service) is None
        assert detail(service, receipt)["state"] == "EXPIRED"
    store.verify(service.db)


def test_interrupted_claim_is_never_recreated_on_restart(root):
    with store.authority(root) as active:
        receipt = launch(active, project(active))
        job = worker.claim(active)
        active.shutdown(failed=True)
    with store.authority(root) as restarted:
        while item := worker.claim(restarted):
            assert item["id"] != job["id"]
            complete(restarted, item)
        result = detail(restarted, receipt)
        assert result["state"] == "INCOMPLETE" and result["plans"] == receipt["plans"]
        assert counts(restarted)["tasks"] == 4
        states = {row["id"]: row["state"] for row in result["rounds"][0]["trials"]}
        assert states.pop(job["id"]) == "INTERRUPTED" and set(states.values()) == {"SUCCEEDED"}
        store.verify(restarted.db)


def test_two_independent_authenticated_clients_consume_one_receipt_and_rejoin(online):
    home = online.home
    key = client.call(home, "register", dict(name="独立并发", request=identity.new_id()))[
        "project"
    ]["id"]
    spec = design(key, target=1000000)
    preview = client.call(home, "race-preview", spec)["preview"]
    params = dict(spec, reviewed=preview["digest"], request=identity.new_id())
    barrier = Barrier(2)

    def send():
        barrier.wait(timeout=10)
        return client.call(home, "race-start", params)["race"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = (pool.submit(send) for _ in range(2))
        original = left.result(timeout=20)
        assert right.result(timeout=20) == original
    assert original["state"] == "ACTIVE"

    def finished():
        record = client.call(home, "race", dict(race=original["id"]))["race"]
        return record if record["state"] != "ACTIVE" else None

    observed = wait_for(finished, 40)
    assert observed["state"] == "TARGET_MET"
    assert observed["used_trials"] == 4 and observed["used_work"] == 4
    assert len(client.call(home, "races", dict(project=key))["items"]) == 1
    assert client.call(home, "race-start", params)["race"] == original
    assert len(client.call(home, "tasks", dict(project=key))["items"]) == 4
