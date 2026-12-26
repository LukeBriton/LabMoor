"""Decision boundaries in real local SQLite roots. No API listener or remote worker."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from shutil import copytree

import pytest

from labmoor.controller import identity, operations, records, store, worker
from labmoor.execution import codec, ledger
from labmoor.private import Problem, digest


def write(service, action, *, actor="operator", **args):
    return operations.handle(service, action, {"request": identity.new_id(), **args}, actor)


def project(service, name="分类 基线"):
    return write(service, "register", name=name)["project"]["id"]


def draft(service, key, **options):
    values = {"seeds": [2], "rates": [80], "epochs": 2, **options}
    return write(service, "draft", project=key, **values)["plan"]


def approval(plan):
    return dict(plan=plan["id"], digest=plan["digest"])


def queue(service, key, **options):
    review = approval(draft(service, key, **options))
    write(service, "approve", **review)
    return write(service, "enqueue", **review)["tasks"]


@pytest.fixture
def root(tmp_path):
    return store.initialize(tmp_path / "研究 & 任务")


@pytest.fixture
def service(root):
    with store.authority(root) as active:
        yield active


def test_root_is_opt_in_bound_and_non_migrating(tmp_path, root):
    with pytest.raises(Problem, match="ROOT_EXISTS"):
        store.initialize(root.home)
    with pytest.raises(Problem, match="CONTROLLER_MISSING"):
        identity.load(tmp_path / "missing")
    assert not (tmp_path / "missing").exists()
    other = copytree(root.home, tmp_path / "detached")
    with pytest.raises(Problem, match="CONTROLLER_CHANGED"):
        identity.load(other)
    before = root.db.read_bytes()
    with pytest.raises(Problem, match="LEDGER_VERSION"), ledger.transaction(root.home):
        pytest.fail("legacy writer entered a service root")
    assert before == root.db.read_bytes()
    with ledger.transaction(tmp_path / "legacy"):
        pass
    old = tmp_path / "legacy"
    original = tree(old)
    with pytest.raises(Problem, match="ROOT_EXISTS"):
        store.initialize(old)
    with pytest.raises(Problem, match="CONTROLLER_MISSING"):
        identity.load(old)
    assert tree(old) == original


def tree(path: Path):
    return {p.relative_to(path): p.read_bytes() for p in path.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "sql",
    [
        "PRAGMA user_version=8002",
        "DROP INDEX project_tasks",
        "CREATE TABLE other(k BLOB)",
        "UPDATE controller SET identity='bad'",
        "UPDATE events SET at='1970-01-01'",
    ],
)
def test_unknown_schema_or_damaged_audit_never_accepted(root, sql):
    with closing(sqlite3.connect(root.db)) as db, db:
        db.execute(sql)
    before = root.db.read_bytes()
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("incompatible controller accepted")
    with pytest.raises(Problem):
        store.offline(root)
    assert root.db.read_bytes() == before


def test_lock_and_transaction_fence(service, root):
    with pytest.raises(Problem, match="CONTROLLER_BUSY"), store.authority(root):
        pytest.fail("second service accepted")
    stale = store.Store(root, service.db, identity.new_id())
    with pytest.raises(Problem, match="STALE_INSTANCE"):
        project(stale)
    assert not operations.handle(service, "projects", {})["projects"]


@pytest.mark.parametrize(
    "options",
    [
        {"epochs": True},
        {"epochs": 0},
        {"epochs": 201},
        {"seeds": []},
        {"seeds": [1, 1]},
        {"rates": [0]},
        {"rates": [True]},
        {"rates": [1.5]},
        {"seeds": [[1]]},
        {"seeds": [0, 1, 2, 3, 4], "rates": [100, 200, 300, 400]},
        {"priority": 10},
        {"project_path": "."},
        {"target": "remote"},
        {"argv": ["test"]},
    ],
)
def test_no_implicit_resources_or_commands(service, options):
    key = project(service)
    with pytest.raises(Problem):
        draft(service, key, **options)
    assert operations.handle(service, "plans", {})["items"] == []
    assert not worker.claim(service)


def test_immutable_decision_and_expiry(service, monkeypatch):
    key = project(service)
    args = approval(draft(service, key))
    with pytest.raises(Problem, match="APPROVAL_REQUIRED"):
        write(service, "enqueue", **args)
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        write(service, "approve", **{**args, "digest": "0" * 64})
    plan = write(service, "approve", **args)["plan"]
    with pytest.raises(Problem, match="ALREADY_APPROVED"):
        write(service, "approve", **args)
    with monkeypatch.context() as clock:
        clock.setattr(codec, "now", lambda: plan["expires"])
        with pytest.raises(Problem, match="APPROVAL_EXPIRED"):
            write(service, "enqueue", **args)
    assert not worker.claim(service)
    assert operations.handle(service, "plans", {})["items"][0]["state"] == "APPROVED"


def test_approval_and_request_consumed_once_even_across_restart(root):
    with store.authority(root) as service:
        key = project(service)
        plan = draft(service, key, seeds=[1, 2], rates=[25, 50])
        args = approval(plan)
        write(service, "approve", **args)

        def submit(req):
            try:
                return operations.handle(service, "enqueue", dict(request=req, **args))
            except Problem as exc:
                return exc.code

        requests = [identity.new_id() for _ in range(8)]
        with ThreadPoolExecutor(max_workers=8) as group:
            outcomes = list(group.map(submit, requests))
        assert outcomes.count("ALREADY_CONSUMED") == 7
        index = next(i for i, v in enumerate(outcomes) if isinstance(v, dict))
        request, result = requests[index], outcomes[index]
        assert len({t["run"] for t in result["tasks"]}) == 4
        assert len({t["attempt"] for t in result["tasks"]}) == 4
        assert submit(request) == result
        with pytest.raises(Problem, match="REQUEST_CONFLICT"):
            operations.handle(service, "pause", dict(request=request))
    with store.authority(root) as service:
        assert submit(request) == result
        assert len(operations.handle(service, "tasks", {})["items"]) == 4
        service.db.execute("UPDATE plans SET state='APPROVED'")
        assert submit(identity.new_id()) == "ALREADY_CONSUMED"


def test_grant_scoped_checked_before_replay_and_tamper_closed(service):
    key = project(service)
    other = project(service, "其他")
    grant = write(service, "grant", project=key, role="prepare", seconds=180)["grant"]["id"]
    args = dict(request=identity.new_id(), project=key, seeds=[1], rates=[25], epochs=1)
    saved = operations.handle(service, "draft", args, grant)
    assert saved["plan"]["actor"] == grant
    for op in (
        "grant",
        "approve",
        "register",
        "enqueue",
        "revoke",
        "stop",
        "cancel",
        "open",
        "grants",
    ):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            operations.handle(service, op, {}, grant)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        operations.handle(service, "tasks", dict(project=other), grant)
    service.db.execute("UPDATE grants SET role='execute'")
    with pytest.raises(Problem, match="GRANT_DENIED"):
        operations.handle(service, "health", {}, grant)
    service.db.execute("UPDATE grants SET role='prepare'")
    write(service, "revoke", grant=grant)
    with pytest.raises(Problem, match="GRANT_REVOKED"):
        operations.handle(service, "draft", args, grant)
    service.db.execute("UPDATE grants SET revoked=NULL")
    with pytest.raises(Problem, match="GRANT_DENIED"):
        operations.handle(service, "health", {}, grant)


def test_capacity_atomic_when_grid_does_not_fit(service, monkeypatch):
    monkeypatch.setattr(operations, "MAX_QUEUE", 2)
    key = project(service)
    task = queue(service, key)[0]
    args = approval(draft(service, key, seeds=[2, 3]))
    write(service, "approve", **args)
    with pytest.raises(Problem, match="QUEUE_FULL"):
        write(service, "enqueue", **args)
    assert operations.handle(service, "plans", {})["items"][0]["state"] == "APPROVED"
    assert len(operations.handle(service, "tasks", {})["items"]) == 1
    assert write(service, "cancel", task=task["id"])["task"]["state"] == "CANCELLED"
    assert len(write(service, "enqueue", **args)["tasks"]) == 2


def test_dependency_chain_priority_pause_cancel_and_drain(service):
    key = project(service)
    write(service, "pause")
    low, high = [queue(service, key, priority=n)[0] for n in (1, 8)]
    first = queue(service, key, after=high["id"], priority=5)[0]
    second = queue(service, key, after=first["id"], priority=9)[0]
    assert worker.claim(service) is None
    write(service, "drain")
    item = worker.claim(service)
    assert item["id"] == high["id"]
    assert write(service, "cancel", task=item["id"])["task"]["state"] == "CANCEL_REQUESTED"
    worker.execute(service, item)
    item = worker.claim(service)
    assert item["id"] == low["id"]
    worker.execute(service, item)
    assert worker.claim(service) is None
    assert operations.handle(service, "health", {})["mode"] == "PAUSED"
    result = {k["id"]: k for k in operations.handle(service, "tasks", {})["items"]}
    assert result[low["id"]]["state"] == "SUCCEEDED"
    assert result[high["id"]]["state"] == "CANCELLED"
    assert result[first["id"]]["reason"] == result[second["id"]]["reason"] == "DEPENDENCY_FAILED"
    with pytest.raises(Problem, match="TASK_TERMINAL"):
        write(service, "cancel", task=low["id"])


def test_stable_pages_dependency_and_metric_evidence(service):
    key = project(service)
    head = queue(service, key, epochs=3)[0]
    tail = queue(service, key, after=head["id"], priority=9)[0]
    assert worker.claim(service)["id"] == head["id"]
    assert worker.claim(service) is None
    worker.execute(service, head)
    assert worker.claim(service)["id"] == tail["id"]
    worker.execute(service, tail)
    first = operations.handle(service, "tasks", dict(limit=1))
    queue(service, key)
    last = operations.handle(service, "tasks", dict(limit=1, before=first["next"]))
    assert first["items"][0]["id"] == tail["id"]
    assert last["items"][0]["id"] == head["id"] and last["next"] is None
    page = operations.handle(service, "task", dict(task=head["id"], limit=2))
    rest = operations.handle(service, "task", dict(task=head["id"], after=page["next"]))
    assert [p["epoch"] for p in page["points"] + rest["points"]] == [1, 2, 3]
    assert rest["next"] is None and len(rest["checkpoint"]) == 64
    events = operations.handle(service, "events", dict(latest=True, milestones=True, limit=3))
    assert not events["more"] and len(events["items"]) == 3
    assert all(e["kind"] != "PROGRESS" for e in events["items"])
    assert events["next"] == max(e["seq"] for e in events["items"])
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        operations.handle(service, "events", dict(latest=True, after=0))
    service.db.execute("UPDATE tasks SET stamp=? WHERE id=?", (digest("bad"), head["id"]))
    with pytest.raises(Problem, match="CHECKPOINT_CHANGED"):
        records.task_info(service.db, records.Scope(), head["id"])
    service.db.execute("DELETE FROM points WHERE task=? AND epoch=1", (tail["id"],))
    with pytest.raises(Problem, match="METRICS_GAP"):
        operations.handle(service, "compare", dict(tasks=[tail["id"]]))
