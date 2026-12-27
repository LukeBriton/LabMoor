"""Queue changes are separate operator decisions, fenced by request and revision."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_controller_decisions import approval, draft, project, queue, tree, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service

from labmoor.controller import backup, identity, operations, records, scheduling, store, worker
from labmoor.private import Problem, digest


def read(service, action, **params):
    return operations.handle(service, action, params)


def choose(service, task, rev=0, priority=5, held=True, **kwargs):
    return write(
        service, "schedule", task=task["id"], revision=rev, priority=priority, held=held, **kwargs
    )["task"]


def view(service, task):
    return read(service, "task", task=task["id"])["task"]


def counts(service, *, active=0, held=0, waiting=0, ready=0):
    expected = dict(
        pending=active + held + waiting + ready,
        running=active,
        held=held,
        ready=ready,
        waiting=waiting,
        limit=128,
    )
    assert read(service, "health")["queue"] == expected


def test_schedule_is_separate_from_consumed_plan_claim_and_receipt(root):
    with store.authority(root) as active:
        write(active, "pause")
        task = queue(active, project(active), priority=2)[0]
        base = records.plan_info(active.db, records.Scope(), task["plan"])
        key = identity.new_id()
        result = choose(active, task, priority=8, request=key)
        info = result.pop("dispatch")
        assert info == dict(
            priority=8, held=True, status="HELD", revision=1, changed=info["changed"]
        )
        assert info["changed"].endswith("+00:00")
        assert result == task and task["priority"] == base["priority"] == 2
        assert choose(active, task, 1, 2, False)["dispatch"]["status"] == "PAUSED"
        counts(active, ready=1)
        assert worker.claim(active) is None
    with store.authority(root) as active:
        assert choose(active, task, priority=8, request=key)["dispatch"] == info
        assert view(active, task)["dispatch"]["revision"] == 2
        with pytest.raises(Problem, match="REQUEST_CONFLICT"):
            choose(active, task, priority=7, request=key)
        with pytest.raises(Problem, match="SCHEDULE_CONFLICT"):
            choose(active, task, priority=7)
        with pytest.raises(Problem, match="SCHEDULE_UNCHANGED"):
            choose(active, task, 2, 2, False)
        assert choose(active, task, 2, 7, False)["dispatch"]["priority"] == 7
        write(active, "resume")
        assert worker.claim(active) == task
        assert view(active, task)["dispatch"]["status"] == "ACTIVE"
        counts(active, active=1)
        with pytest.raises(Problem, match="SCHEDULE_CONFLICT"):
            choose(active, task, 3)
        worker.execute(active, task)
        done = view(active, task)
        assert done["state"] == "SUCCEEDED" and done["dispatch"]["status"] == "TERMINAL"
        assert done["dispatch"]["priority"] == 7 and done["priority"] == 2
        assert records.plan_info(active.db, records.Scope(), task["plan"]) == base
        assert active.db.execute(
            "SELECT evidence FROM events WHERE kind='TASK' AND state='QUEUED'"
        ).fetchone()[0] == digest(task)
        assert len([e for e in read(active, "events")["items"] if e["kind"] == "SCHEDULE"]) == 3
        with pytest.raises(Problem, match="SCHEDULE_CONFLICT"):
            choose(active, task, 3)
        counts(active)
        store.verify(active.db)


def test_conflicting_writers_single_commit_and_exact_replay(service):
    item = queue(service, project(service))[0]
    barrier = Barrier(8)

    def run(n):
        barrier.wait(timeout=10)
        try:
            return choose(service, item, priority=n)
        except Problem as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=8) as group:
        values = list(group.map(run, range(8)))
    assert values.count("SCHEDULE_CONFLICT") == 7
    assert view(service, item) in values
    assert worker.claim(service) is None
    key = identity.new_id()
    with ThreadPoolExecutor(max_workers=8) as group:
        results = list(
            group.map(lambda _: choose(service, item, 1, 8, False, request=key), range(8))
        )
    assert all(item == results[0] for item in results)
    assert results[0]["dispatch"]["revision"] == 2
    assert service.db.execute("SELECT count(*) FROM schedules").fetchone()[0] == 2
    assert (
        service.db.execute("SELECT count(*) FROM requests WHERE action='schedule'").fetchone()[0]
        == 2
    )
    store.verify(service.db)


def test_claim_racing_hold_has_only_one_winner(service):
    key = project(service)
    with ThreadPoolExecutor(max_workers=2) as group:
        for _ in range(12):
            item = queue(service, key)[0]
            gate = Barrier(2)

            def claim():
                gate.wait(timeout=5)
                return worker.claim(service)

            pending = group.submit(claim)
            gate.wait(timeout=5)
            try:
                choose(service, item)
            except Problem as exc:
                assert exc.code == "SCHEDULE_CONFLICT" and pending.result() == item
                assert (
                    write(service, "cancel", task=item["id"])["task"]["state"] == "CANCEL_REQUESTED"
                )
                worker.execute(service, item)
            else:
                assert pending.result() is None
                assert write(service, "cancel", task=item["id"])["task"]["state"] == "CANCELLED"
            assert view(service, item)["state"] == "CANCELLED"
            counts(service)
    store.verify(service.db)


def test_draining_leaves_held_and_dependent_then_resumes_by_choice(root):
    with store.authority(root) as active:
        key = project(active)
        parent = queue(active, key)[0]
        first = queue(active, key, after=parent["id"], priority=8)[0]
        second = queue(active, key, after=first["id"], priority=9)[0]
        other = queue(active, key, priority=0)[0]
        choose(active, parent)
        choose(active, second, priority=9)
        counts(active, held=2, waiting=1, ready=1)
        assert view(active, first)["dispatch"]["status"] == "DEPENDENCY"
        assert view(active, second)["dispatch"]["status"] == "HELD"
        write(active, "drain")
        assert worker.claim(active) == other
        assert worker.claim(active) is None
        assert read(active, "health")["mode"] == "DRAINING"
        write(active, "cancel", task=other["id"])
        counts(active, active=1, held=2, waiting=1)
        worker.execute(active, other)
        assert worker.claim(active) is None
        assert read(active, "health")["mode"] == "PAUSED"
    with store.authority(root) as active:
        assert choose(active, parent, 1, 8, False)["dispatch"]["status"] == "PAUSED"
        assert worker.claim(active) is None
        write(active, "resume")
        assert worker.claim(active) == parent
        assert worker.claim(active) is None
        worker.execute(active, parent)
        assert worker.claim(active) == first
        worker.execute(active, first)
        assert worker.claim(active) is None
        counts(active, held=1)
        assert choose(active, second, 1, 9, False)["dispatch"]["status"] == "READY"
        assert worker.claim(active) == second
        worker.execute(active, second)
        counts(active)
        assert all(view(active, task)["state"] == "SUCCEEDED" for task in (parent, first, second))
        store.verify(active.db)


def test_failed_dependency_blocks_even_held_descendants_and_releases_slots(service):
    key = project(service)
    parent = queue(service, key)[0]
    child = queue(service, key, after=parent["id"])[0]
    final = queue(service, key, after=child["id"])[0]
    choose(service, parent)
    choose(service, child)
    counts(service, held=2, waiting=1)
    write(service, "cancel", task=parent["id"])
    assert worker.claim(service) is None
    assert read(service, "tasks", held=True)["items"] == []
    for task in (parent, child, final):
        item = view(service, task)
        assert item["dispatch"]["held"] is False and item["dispatch"]["status"] == "TERMINAL"
        if task == parent:
            assert item["state"] == "CANCELLED"
        else:
            assert item["state"] == "BLOCKED" and item["reason"] == "DEPENDENCY_FAILED"
    counts(service)
    store.verify(service.db)


def test_held_occupies_real_capacity_even_during_pause(service):
    key = project(service)
    write(service, "pause")
    groups = [queue(service, key, seeds=list(range(8)), rates=[20, 30]) for _ in range(8)]
    item = groups[0][0]
    choose(service, item)
    counts(service, ready=127, held=1)
    review = approval(draft(service, key))
    write(service, "approve", **review)
    with pytest.raises(Problem, match="QUEUE_FULL"):
        write(service, "enqueue", **review)
    counts(service, ready=127, held=1)
    write(service, "cancel", task=item["id"])
    assert len(write(service, "enqueue", **review)["tasks"]) == 1
    counts(service, ready=128)
    store.verify(service.db)


def test_age_turn_follows_real_claims_across_service_restart(root):
    with store.authority(root) as active:
        key = project(active)
        earliest, next_old = queue(active, key, seeds=[0, 1], priority=0)
        high = queue(active, key, seeds=list(range(8)), priority=8)
        later = queue(active, key, priority=2)[0]
        choose(active, earliest)
        choose(active, later, priority=9, held=False)
        for task in [later, *high[:6]]:
            assert worker.claim(active) == task
            write(active, "cancel", task=task["id"])
            worker.execute(active, task)
        counts(active, ready=3, held=1)
    with store.authority(root) as active:
        assert worker.claim(active) == next_old
        write(active, "cancel", task=next_old["id"])
        worker.execute(active, next_old)
        assert worker.claim(active) == high[6]
        write(active, "cancel", task=high[6]["id"])
        worker.execute(active, high[6])
        counts(active, ready=1, held=1)
        store.verify(active.db)


def test_age_turn_still_oldest_when_first_choice_cannot_run(service, monkeypatch):
    key = project(service)
    first, second = queue(service, key, seeds=[0, 1], priority=0)
    high = queue(service, key, priority=9)[0]
    monkeypatch.setattr(scheduling, "FAIR_INTERVAL", 1)
    check = operations.check_source
    count = 0

    def drift(db, source):
        nonlocal count
        count += 1
        if count == 1:
            raise Problem("INPUT_CHANGED", 3)
        check(db, source)

    monkeypatch.setattr(operations, "check_source", drift)
    assert worker.claim(service) == second
    assert view(service, first)["state"] == "BLOCKED"
    assert view(service, high)["state"] == "QUEUED"
    write(service, "cancel", task=second["id"])
    worker.execute(service, second)
    store.verify(service.db)


def test_held_filter_before_cursor_and_project_scope(service):
    a, b = project(service), project(service, "单独")
    group = queue(service, a, seeds=list(range(8)))
    other = queue(service, b)[0]
    for task in (group[0], group[4], group[6], other):
        choose(service, task)
    write(service, "cancel", task=group[5]["id"])
    first = read(service, "tasks", held=True, state="QUEUED", project=a, limit=2)
    assert [x["id"] for x in first["items"]] == [group[6]["id"], group[4]["id"]]
    newer = queue(service, a)[0]
    choose(service, newer)
    second = read(service, "tasks", held=True, project=a, limit=2, before=first["next"])
    assert [x["id"] for x in second["items"]] == [group[0]["id"]]
    assert second["next"] is None
    assert len(read(service, "tasks", held=True)["items"]) == 5
    assert read(service, "tasks", state="CANCELLED")["items"] == [view(service, group[5])]
    for args in (
        dict(held=1),
        dict(held=False),
        dict(held=True, state="BLOCKED"),
        dict(state="HELD"),
        dict(state=[]),
        dict(state=None),
        dict(held=None),
    ):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            read(service, "tasks", **args)


def test_operator_grid_filter_intersects_project_state_and_held_before_paging(service):
    a, b = project(service), project(service, "另一项目")
    tasks = queue(service, a, seeds=list(range(5)))
    plan = tasks[0]["plan"]
    other = queue(service, a)[0]
    for task in (tasks[0], tasks[2], tasks[4], other, queue(service, b)[0]):
        choose(service, task)
    write(service, "cancel", task=tasks[3]["id"])
    filters = dict(plan=plan, held=True, state="QUEUED", project=a, limit=2)
    first = read(service, "tasks", **filters)
    assert [x["id"] for x in first["items"]] == [tasks[4]["id"], tasks[2]["id"]]
    choose(service, queue(service, a)[0])
    second = read(service, "tasks", **filters, before=first["next"])
    assert second == dict(items=[view(service, tasks[0])], next=None)
    assert read(service, "tasks", plan=plan, project=b) == dict(items=[], next=None)
    failed = read(service, "tasks", plan=plan, state="CANCELLED")
    assert failed == dict(items=[view(service, tasks[3])], next=None)
    for invalid in (None, True, [], 1, "x", "a" * 33, plan + " "):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            read(service, "tasks", plan=invalid)


@pytest.mark.parametrize("role", ["read", "prepare", "execute"])
def test_role_has_no_operator_scheduling_data_even_on_retry(service, role):
    key = project(service)
    task = queue(service, key)[0]
    actor = write(service, "grant", project=key, role=role, seconds=600)["grant"]["id"]
    request = identity.new_id()
    choose(service, task, request=request)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        choose(service, task, actor=actor, request=request)
    for params in (dict(state="QUEUED"), dict(held=True), dict(plan=task["plan"])):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            operations.handle(service, "tasks", params, actor)
    assert "queue" not in operations.handle(service, "health", {}, actor)
    assert operations.handle(service, "tasks", {}, actor)["items"] == [task]
    assert operations.handle(service, "task", dict(task=task["id"]), actor)["task"] == task
    assert not any(
        e["kind"] == "SCHEDULE" for e in operations.handle(service, "events", {}, actor)["items"]
    )
    counts(service, held=1)


@pytest.mark.parametrize(
    "patch",
    [
        dict(priority=True),
        dict(priority=-1),
        dict(priority=10),
        dict(priority=0.0),
        dict(held=1),
        dict(held="false"),
        dict(revision=False),
        dict(revision=-1),
        dict(revision=129),
        dict(revision=1.0),
        dict(state="RUNNING"),
        dict(after="x"),
        dict(epochs=2),
    ],
)
def test_invalid_change_never_allocates_a_receipt_or_revision(service, patch):
    task = queue(service, project(service))[0]
    data = dict(task=task["id"], priority=6, held=True, revision=0)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        write(service, "schedule", **{**data, **patch})
    assert view(service, task)["dispatch"]["revision"] == 0
    assert not service.db.execute("SELECT 1 FROM requests WHERE action='schedule'").fetchone()


def test_last_revision_can_always_release_and_cannot_hold(service):
    task = queue(service, project(service))[0]
    for n in range(127):
        result = choose(service, task, n, held=n % 2 == 0)
        assert result["dispatch"]["revision"] == n + 1
    assert worker.claim(service) is None
    with pytest.raises(Problem, match="SCHEDULE_LIMIT"):
        choose(service, task, 127, priority=8)
    assert choose(service, task, 127, held=False)["dispatch"]["revision"] == 128
    with pytest.raises(Problem, match="SCHEDULE_LIMIT"):
        choose(service, task, 128, priority=8, held=False)
    assert worker.claim(service) == task
    write(service, "cancel", task=task["id"])
    worker.execute(service, task)
    store.verify(service.db)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM schedules",
        "DELETE FROM events WHERE kind='SCHEDULE'",
        "UPDATE schedules SET held=0",
        "UPDATE schedules SET priority=8",
        "UPDATE schedules SET revision=2",
        "UPDATE events SET evidence='bad' WHERE kind='SCHEDULE'",
        "UPDATE events SET stamp='bad' WHERE kind='SCHEDULE'",
        "UPDATE events SET subject='7' WHERE kind='SCHEDULE'",
    ],
)
def test_changed_schedule_prevents_claim_and_restart(root, sql):
    with store.authority(root) as active:
        task = queue(active, project(active))[0]
        choose(active, task)
        with active.db:
            active.db.execute(sql)
        with pytest.raises(Problem, match="SCHEDULE_CHANGED"):
            worker.claim(active)
        assert not active.db.execute(
            "SELECT 1 FROM events WHERE state='RUNNING' AND kind='TASK'"
        ).fetchone()
        with pytest.raises(Problem, match="SCHEDULE_CHANGED"):
            view(active, task)
    before = root.db.read_bytes()
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("corrupt queue started")
    assert before == root.db.read_bytes()


def test_cancelled_task_cannot_reenter_even_if_original_row_is_replayed(service):
    task = queue(service, project(service))[0]
    write(service, "cancel", task=task["id"])
    with service.db:
        service.db.execute("UPDATE tasks SET state='QUEUED',updated=created,reason=NULL")
    with pytest.raises(Problem, match="TASK_CHANGED"):
        worker.claim(service)
    with pytest.raises(Problem, match="TASK_CHANGED"):
        choose(service, task)


def test_restore_keeps_decisions_but_blocks_previous_queue(tmp_path, root):
    with store.authority(root) as active:
        first, last = queue(active, project(active), seeds=[4, 8])
        choose(active, first, priority=7)
        choose(active, last, priority=2, held=False)
    before = tree(root.home)
    package = tmp_path / "序列 & 备份.lmb"
    pin = backup.export(root.home, package)["sha256"]
    target = tmp_path / "恢复 & 隔离"
    backup.restore(target, package, pin, dry_run=True)
    assert not target.exists()
    backup.restore(target, package, pin, dry_run=False)
    assert tree(root.home) == before
    with store.authority(identity.load(target)) as active:
        assert read(active, "health")["mode"] == "PAUSED"
        counts(active)
        for task, priority in ((first, 7), (last, 2)):
            result = view(active, task)
            assert result["state"] == "BLOCKED" and result["reason"] == "RESTORED_REVIEW_REQUIRED"
            control = result["dispatch"]
            assert (
                control["revision"] == 1 and control["priority"] == priority and not control["held"]
            )
            with pytest.raises(Problem, match="SCHEDULE_CONFLICT"):
                choose(active, task, 1, 9, False)
        write(active, "resume")
        assert worker.claim(active) is None
        store.verify(active.db)
