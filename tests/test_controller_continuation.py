"""Local classifier restarts create a new reviewed attempt with a sealed measurement prefix."""

from contextlib import closing

import pytest
from test_controller_decisions import approval, project, queue, write

from labmoor.controller import continuation, identity, operations, records, store, training, worker
from labmoor.private import Problem, decode, digest, encode


def read(service, task):
    return operations.handle(service, "task", dict(task=task, limit=50))


def spawn(service, parent, target, priority=5):
    args = dict(task=parent, epochs=target, priority=priority, request=identity.new_id())
    result = operations.handle(service, "continuation", args)
    assert result == operations.handle(service, "continuation", args)
    assert result["plan"]["state"] == "DRAFT" and result["plan"]["expires"] is None
    review = approval(result["plan"])
    with pytest.raises(Problem, match="APPROVAL_REQUIRED"):
        write(service, "enqueue", **review)
    write(service, "approve", **review)
    (task,) = write(service, "enqueue", **review)["tasks"]
    with pytest.raises(Problem, match="ALREADY_CONSUMED"):
        write(service, "enqueue", **review)
    return result["plan"], task


def finish(service, task):
    item = worker.claim(service)
    assert item["id"] == task["id"]
    worker.execute(service, item)
    output = read(service, item["id"])
    assert output["task"]["state"] == "SUCCEEDED"
    return output


@pytest.fixture
def root(tmp_path):
    return store.initialize(tmp_path / "续训 & 比较")


@pytest.fixture
def service(root):
    with store.authority(root) as authority:
        yield authority


@pytest.mark.parametrize("state", ["SUCCEEDED", "INTERRUPTED", "CANCELLED", "FAILED"])
def test_exact_continuation_no_hidden_retrain_and_new_attempt(root, monkeypatch, state):
    direct = list(training.train(7, 30, 8))
    with store.authority(root) as active:
        settings = dict(seeds=[7], rates=[30], epochs=3 if state == "SUCCEEDED" else 7)
        (parent,) = queue(active, project(active), **settings)
        assert worker.claim(active) == parent
        for point, frame in direct[:3]:
            worker.persist(active, parent, point, frame)
        if state == "CANCELLED":
            decision = write(active, "cancel", task=parent["id"])
            assert decision["task"]["state"] == "CANCEL_REQUESTED"
            assert not worker.persist(active, parent, *direct[3])
            worker.settle(active, parent)
        if state == "FAILED":
            with active.transaction(write=True) as db:
                worker.transition(db, parent, "FAILED", "TIME_LIMIT")
        if state == "INTERRUPTED":
            active.shutdown(failed=True)
    with store.authority(root) as active:
        before = read(active, parent["id"])
        assert before["task"]["state"] == state
        assert before["task"]["epoch"] == 3
        assert before["can_continue"] and before["continuation_reason"] is None
        plan, child = spawn(active, parent["id"], 8, priority=9)
        assert plan["runtime"] == continuation.runtime()
        original_plan = records.plan_info(active.db, records.Scope(), parent["plan"])
        assert (
            plan["continuation"]
            == child["continuation"]
            == dict(
                task=parent["id"],
                run=parent["run"],
                attempt=parent["attempt"],
                plan=original_plan["digest"],
                epoch=3,
                checkpoint=digest(direct[2][1]),
                series=digest([row[0] for row in direct[:3]]),
            )
        )
        assert child["after"] is None and plan["priority"] == child["priority"] == 9
        assert all(child[k] != parent[k] for k in ("plan", "id", "run", "attempt"))
        assert child["epoch"] == 0 and not read(active, child["id"])["points"]
    with store.authority(root) as active:
        calls = []
        implementation = worker.persist

        def observed(service, task, point, frame):
            calls.append(point["epoch"])
            return implementation(service, task, point, frame)

        monkeypatch.setattr(worker, "persist", observed)
        after = finish(active, child)
        assert calls == [4, 5, 6, 7, 8]
        assert read(active, parent["id"]) == before
        assert after["points"] == [row[0] for row in direct]
        assert after["checkpoint"] == digest(direct[-1][1])
        assert (
            active.db.execute("SELECT count(*) FROM events WHERE kind='INHERITED'").fetchone()[0]
            == 1
        )
        assert store.verify(active.db) > 8
    assert store.offline(root)["service"] == "STOPPED"


def test_no_auto_reissue_after_inherited_prefix_is_committed(root):
    with store.authority(root) as active:
        (parent,) = queue(active, project(active), epochs=2)
        before = finish(active, parent)
        _, child = spawn(active, parent["id"], 5)
        assert worker.claim(active) == child
        now = read(active, child["id"])
        assert now["task"]["state"] == "RUNNING"
        assert now["points"] == before["points"] and now["checkpoint"] == before["checkpoint"]
        active.shutdown(failed=True)
    with store.authority(root) as active:
        assert worker.claim(active) is None
        item = read(active, child["id"])
        assert item["task"]["state"] == "INTERRUPTED" and item["task"]["epoch"] == 2
        _, next_trial = spawn(active, child["id"], 5)
        assert next_trial["continuation"]["task"] == child["id"]
        result = finish(active, next_trial)
        assert result["points"] == [point for point, _ in training.train(2, 80, 5)]
        assert read(active, child["id"]) == item
    assert store.offline(root)["counts"] == {"INTERRUPTED": 1, "SUCCEEDED": 2}


def test_cannot_treat_queued_or_unconfirmed_or_empty_as_valid(service):
    (task,) = queue(service, project(service))
    key = task["id"]

    def denied(code):
        assert read(service, key)["continuation_reason"] == code
        with pytest.raises(Problem, match=code):
            write(service, "continuation", task=key, epochs=3)

    denied("TASK_NOT_TERMINAL")
    item = worker.claim(service)
    denied("TASK_NOT_TERMINAL")
    write(service, "cancel", task=key)
    denied("TASK_NOT_TERMINAL")
    worker.execute(service, item)
    denied("CHECKPOINT_MISSING")
    assert len(operations.handle(service, "plans", {})["items"]) == 1


def test_no_new_execution_under_agent_or_override(service):
    key = project(service)
    (parent,) = queue(service, key)
    finish(service, parent)
    actor = write(service, "grant", project=key, role="execute", seconds=180)["grant"]["id"]
    metadata = operations.handle(service, "task", {"task": parent["id"]}, actor)
    assert "can_continue" not in metadata and "continuation_reason" not in metadata
    args = dict(task=parent["id"], epochs=3)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        write(service, "continuation", actor=actor, **args)
    for invalid in [
        dict(epochs=2),
        dict(epochs=True),
        dict(epochs=201),
        dict(priority=10),
        dict(project=key),
        dict(rates=[1]),
        dict(checkpoint="0" * 64),
        dict(after=parent["id"]),
        dict(runtime=continuation.runtime()),
    ]:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            write(service, "continuation", **{**args, **invalid})
    plan = write(service, "continuation", **args)["plan"]
    review = approval(plan)
    write(service, "approve", **review)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        write(service, "enqueue", actor=actor, **review)
    assert worker.claim(service) is None
    assert write(service, "enqueue", **review)["tasks"][0]["seed"] == parent["seed"]


def test_drift_propagates_to_dependents_before_a_draining_consumer_sleeps(service, monkeypatch):
    key = project(service)
    (parent,) = queue(service, key)
    finish(service, parent)
    plan, child = spawn(service, parent["id"], 4)
    (dependent,) = queue(service, key, after=child["id"])
    (last,) = queue(service, key, after=dependent["id"])
    write(service, "drain")
    monkeypatch.setattr(continuation, "runtime", lambda: digest("new"))
    assert read(service, parent["id"])["continuation_reason"] == "RUNTIME_CHANGED"
    with pytest.raises(Problem, match="RUNTIME_CHANGED"):
        write(service, "continuation", task=parent["id"], epochs=5)
    assert worker.claim(service) is None
    assert store.mode(service.db) == "PAUSED"
    for row in (child, dependent, last):
        info = read(service, row["id"])["task"]
        assert info["epoch"] == 0 and info["state"] == "BLOCKED"
        assert info["reason"] == ("RUNTIME_CHANGED" if row == child else "DEPENDENCY_FAILED")
    assert plan["runtime"] != continuation.runtime()
    store.verify(service.db)


@pytest.mark.parametrize("boundary", ["review", "submit", "claim"])
def test_changed_intermediate_point_cannot_be_used_even_with_refreshed_point_stamp(
    service, boundary
):
    (parent,) = queue(service, project(service), epochs=3)
    finish(service, parent)
    key = parent["id"]
    decision = approval(write(service, "continuation", task=key, epochs=5)["plan"])
    if boundary != "review":
        write(service, "approve", **decision)
    if boundary == "claim":
        (child,) = write(service, "enqueue", **decision)["tasks"]
    db = service.db
    point = decode(
        db.execute("SELECT body FROM points WHERE task=? AND epoch=1", (key,)).fetchone()[0]
    )
    point["accuracy"] = 0.0
    db.execute(
        "UPDATE points SET body=?,stamp=? WHERE task=? AND epoch=1",
        (encode(point), digest([key, point]), key),
    )
    with pytest.raises(Problem, match="METRICS_CHANGED"):
        if boundary == "claim":
            worker.claim(service)
        else:
            write(service, "approve" if boundary == "review" else "enqueue", **decision)
    if boundary == "claim":
        assert read(service, child["id"])["task"]["state"] == "QUEUED"
    with pytest.raises(Problem, match="METRICS_CHANGED"):
        store.verify(db)


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE tasks SET run=lower(hex(randomblob(16)))",
        "UPDATE tasks SET state='CANCELLED',reason='CANCELLED_BY_OPERATOR'",
        "UPDATE plans SET state='APPROVED'",
        "UPDATE requests SET response=x'7b7d'",
        "UPDATE projects SET name='change'",
        "UPDATE sources SET content=x'676f'",
        "DELETE FROM points WHERE epoch=1",
        "UPDATE tasks SET checkpoint=x'7b7d'",
        "UPDATE grants SET role='execute'",
        "DELETE FROM grants",
        "UPDATE controller SET mode='PAUSED'",
        "UPDATE controller SET instance=lower(hex(randomblob(16)))",
        "UPDATE requests SET action='grant' WHERE action='register'",
    ],
)
def test_damaged_root_cannot_become_authority_or_pass_offline(root, change):
    with store.authority(root) as active:
        key = project(active)
        (task,) = queue(active, key)
        finish(active, task)
        write(active, "grant", project=key, role="read", seconds=90)
    with closing(store.connect(root.db)) as db:
        db.execute(change)
    raw = root.db.read_bytes()
    with pytest.raises(Problem):
        store.offline(root)
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("damaged root was activated")
    assert root.db.read_bytes() == raw


def test_signed_scope_keeps_old_fields_and_redacts_new_provenance_on_retry(service):
    key = project(service)
    grant = write(service, "grant", project=key, role="execute", seconds=120)["grant"]["id"]
    args = dict(request=identity.new_id(), project=key, seeds=[77], rates=[30], epochs=2)
    proposed = operations.handle(service, "draft", args, grant)
    assert "runtime" not in proposed["plan"] and proposed["plan"]["actor"] == grant
    assert operations.handle(service, "draft", args, grant) == proposed
    review = approval(proposed["plan"])
    write(service, "approve", **review)
    (task,) = write(service, "enqueue", actor=grant, **review)["tasks"]
    finish(service, task)
    _, follow = spawn(service, task["id"], 3)
    finish(service, follow)
    report = write(service, "report-save", tasks=[task["id"], follow["id"]])["report"]
    for name, options in (
        ("plans", {}),
        ("tasks", {}),
        ("task", {"task": follow["id"]}),
        ("events", {"limit": 50}),
    ):
        data = encode(operations.handle(service, name, options, grant))
        assert all(
            field not in data
            for field in (
                b"runtime",
                b"continuation",
                b"INHERITED",
                b"REPORT",
                report["id"].encode(),
            )
        )
    assert operations.handle(service, "plans", {})["items"][0]["continuation"]["task"] == task["id"]


def test_plan_page_reads_source_once_without_reusing_evidence_on_approval(service, monkeypatch):
    key = project(service)
    for _ in range(21):
        write(service, "draft", project=key, seeds=[1], rates=[2], epochs=1)
    source = training.source()
    calls = []

    def changing():
        calls.append(1)
        return source if len(calls) == 1 else "b" * 64

    monkeypatch.setattr(training, "source", changing)
    first = operations.handle(service, "plans", {"limit": 20})
    assert len(calls) == 1 and len(first["items"]) == 20
    assert all(row["review_blocker"] is None for row in first["items"])
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        write(service, "approve", **approval(first["items"][0]))
    assert len(calls) == 2
    second = operations.handle(service, "plans", {"before": first["next"]})
    assert len(calls) == 3 and second["items"][0]["review_blocker"] == "INPUT_CHANGED"
    assert not operations.handle(service, "plans", {"before": 1})["items"] and len(calls) == 3
