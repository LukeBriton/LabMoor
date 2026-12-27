"""Watch projections over isolated local ledgers. No listeners, jobs, or granted secrets."""

from __future__ import annotations

import math
import sqlite3
import statistics
from contextlib import closing
from unittest.mock import patch

import pytest
from test_controller_decisions import approval, draft, project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_grid_templates import make, save

from labmoor.controller import (
    backup,
    continuation,
    operations,
    permits,
    plan_watch,
    records,
    store,
    training,
    worker,
)
from labmoor.private import Problem, decode, digest, encode

WATCH = set(
    "format plan_digest metric threshold direction epochs total finished succeeded held "
    "completed_epochs total_epochs verdict next_step groups trials evidence".split()
)


def enqueue(service, key, **options):
    plan = draft(service, key, **options)
    write(service, "approve", **approval(plan))
    tasks = write(service, "enqueue", **approval(plan))["tasks"]
    return dict(approval(plan), metric="accuracy", threshold=500), tasks


def status(db, key, binding):
    before = db.total_changes
    result = plan_watch.status(db, key, binding)
    assert db.total_changes == before
    assert set(result) == {"watch"}
    watch = result["watch"]
    assert set(watch) == WATCH and watch["format"] == plan_watch.FORMAT
    assert watch["plan_digest"] == binding["digest"]
    assert watch["metric"] == binding["metric"] and watch["threshold"] == binding["threshold"]
    assert watch["evidence"] == digest({k: v for k, v in watch.items() if k != "evidence"})
    assert all(
        set(t) == {"rate", "seed", "state", "epoch", "held", "value"} for t in watch["trials"]
    )
    assert all(set(g) == {"rate", "n", "mean", "stdev", "reached"} for g in watch["groups"])
    assert len(watch["trials"]) == watch["total"]
    assert watch["total_epochs"] == watch["epochs"] * watch["total"]
    return watch


def deferred(watch, verdict, next_step):
    assert (watch["verdict"], watch["next_step"]) == (verdict, next_step)
    for group in watch["groups"]:
        assert group["mean"] is group["stdev"] is group["reached"] is None


def curve(db, project_id, binding, seed=1, rate=20, **options):
    before = db.total_changes
    result = plan_watch.curve(db, project_id, binding, dict(seed=seed, rate=rate, **options))
    assert db.total_changes == before
    assert set(result) == {"curve"}
    item = result["curve"]
    assert set(item) == {"seed", "rate", "metric", "plan_digest", "points", "next"}
    assert item["plan_digest"] == binding["digest"] and item["metric"] == binding["metric"]
    assert item["seed"] == seed and item["rate"] == rate
    assert all(set(p) == {"epoch", "value"} for p in item["points"])
    return item


def complete(service, task):
    """Use real in-process classifier output with the ordinary worker persistence path."""
    points = []
    for point, frame in training.train(task["seed"], task["rate"], task["epochs"]):
        more = worker.persist(service, task, point, frame)
        assert more == (point["epoch"] < task["epochs"])
        points.append(point)
    return points


@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    root = store.initialize(tmp_path_factory.mktemp("observed") / "合成 分类")
    with store.authority(root) as active:
        key = project(active, "Private 研究")
        binding, tasks = enqueue(active, key, seeds=[9, 1], rates=[80, 20], epochs=3)
        points = {}
        while item := worker.claim(active):
            points[item["rate"], item["seed"]] = complete(active, item)
        assert len(points) == 4
        yield active, key, binding, tasks, points


def copy_ledger(service):
    # Only alter a disposable in-memory copy when testing damaged or historical rows.
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    service.db.backup(db)
    return db


@pytest.fixture
def snapshot(measured):
    active, key, binding, _, _ = measured
    with closing(copy_ledger(active)) as db:
        yield db, key, dict(binding)


@pytest.mark.parametrize("metric", plan_watch.METRICS)
def test_exact_whitelist_real_points_and_statistics(measured, metric):
    service, key, selection, tasks, history = measured
    binding = dict(selection, metric=metric)
    with (
        service.transaction() as db,
        patch.object(training, "train", side_effect=AssertionError),
        patch.object(worker, "claim", side_effect=AssertionError),
        patch.object(operations, "write", side_effect=AssertionError),
        patch.object(permits, "issued", side_effect=AssertionError),
    ):
        before = db.total_changes
        assert plan_watch.selection(binding) == binding["plan"]
        assert plan_watch.validate(db, key, binding) is None
        view = status(db, None, binding)
        assert view == status(db, key, binding)
        assert view["total"] == view["finished"] == view["succeeded"] == 4
        assert view["completed_epochs"] == view["total_epochs"] == 12
        assert view["held"] == 0
        assert view["direction"] == ("minimize" if metric == "val_loss" else "maximize")
        assert [g["rate"] for g in view["groups"]] == [20, 80]
        assert view["trials"] == [
            dict(
                rate=r,
                seed=s,
                state="SUCCEEDED",
                epoch=3,
                held=False,
                value=history[r, s][-1][metric],
            )
            for r, s in sorted(history)
        ]
        for group in view["groups"]:
            values = [history[group["rate"], seed][-1][metric] for seed in (1, 9)]
            assert group["n"] == 2
            assert group["mean"] == statistics.fmean(values)
            assert group["stdev"] == statistics.stdev(values)
            assert group["reached"] is (
                group["mean"] <= 0.5 if metric == "val_loss" else group["mean"] >= 0.5
            )
        page = curve(db, key, binding)
        assert page["points"] == [dict(epoch=p["epoch"], value=p[metric]) for p in history[20, 1]]
        assert page["next"] is None and db.total_changes == before
    payload = encode([view, page])
    private = [key, binding["plan"], "Private", "weights", "source", "project", "actor", "updated"]
    private.extend(t[k] for t in tasks for k in ("id", "attempt", "run"))
    assert all(text.encode() not in payload for text in private)
    for excluded in {"accuracy", "f1", "uar", "val_loss", "loss", "lr", "samples"} - {metric}:
        assert encode(excluded) not in payload


def test_hold_release_cancellation_and_partial_progress_never_fill_gaps(service):
    key = project(service)
    binding, tasks = enqueue(service, key, seeds=[2, 1], rates=[20])
    held, other = tasks
    db = service.db
    start = status(db, key, binding)
    deferred(start, "IN_PROGRESS", "WAIT")
    assert not start["held"] and start["completed_epochs"] == 0
    assert all(t["value"] is None for t in start["trials"])
    assert curve(db, key, binding)["points"] == []
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        curve(db, key, binding, after=1)
    write(service, "schedule", task=held["id"], priority=9, revision=0, held=True)
    paused = status(db, key, binding)
    deferred(paused, "IN_PROGRESS", "REVIEW_HOLDS")
    assert paused["evidence"] != start["evidence"]
    assert paused["held"] == 1 and [t["held"] for t in paused["trials"]] == [False, True]
    assert worker.claim(service) == other
    complete(service, other)
    first = status(db, key, binding)
    assert first["groups"][0]["n"] == first["succeeded"] == first["finished"] == 1
    deferred(first, "IN_PROGRESS", "REVIEW_HOLDS")
    write(service, "schedule", task=held["id"], priority=9, revision=1, held=False)
    assert worker.claim(service) == held
    point, frame = next(training.train(held["seed"], held["rate"], held["epochs"]))
    assert worker.persist(service, held, point, frame)
    write(service, "cancel", task=held["id"])
    pending = status(db, key, binding)
    deferred(pending, "IN_PROGRESS", "WAIT")
    assert pending["finished"] == 1 and pending["held"] == 0
    assert pending["trials"][1]["state"] == "CANCEL_REQUESTED"
    worker.settle(service, held)
    final = status(db, key, binding)
    deferred(final, "INCOMPLETE", "CHECK_TRIALS")
    assert final["finished"] == 2 and final["succeeded"] == 1
    assert final["completed_epochs"] == 3 and final["total_epochs"] == 4
    assert final["trials"][1] == dict(
        state="CANCELLED", rate=20, seed=2, epoch=1, held=False, value=point["accuracy"]
    )
    assert curve(db, key, binding, seed=2)["points"] == [dict(epoch=1, value=point["accuracy"])]


def test_final_states_and_suppression_even_when_a_rate_group_succeeded(service):
    key = project(service)
    binding, tasks = enqueue(service, key, seeds=[0, 1], rates=[1, 2, 3], epochs=1)
    for index in (0, 3):
        write(service, "schedule", task=tasks[index]["id"], revision=0, held=False, priority=9)
    for _ in range(2):
        complete(service, worker.claim(service))
    failed = worker.claim(service)
    worker.settle(service, failed, "PRIVATE_FAILURE")
    worker.claim(service)
    store.mark_interrupted(service.db)
    write(service, "schedule", task=tasks[4]["id"], revision=0, held=True, priority=5)
    write(service, "cancel", task=tasks[4]["id"])
    pending = status(service.db, key, binding)
    deferred(pending, "IN_PROGRESS", "WAIT")
    assert pending["held"] == 0 and pending["finished"] == 5
    with service.transaction(write=True) as db:
        worker.transition(db, tasks[5], "BLOCKED", "INPUT_CHANGED")
    end = status(service.db, key, binding)
    deferred(end, "INCOMPLETE", "CHECK_TRIALS")
    assert end["finished"] == 6 and end["succeeded"] == end["completed_epochs"] == 2
    assert [g["n"] for g in end["groups"]] == [2, 0, 0]
    assert {t["state"] for t in end["trials"]} == {
        "FAILED",
        "CANCELLED",
        "SUCCEEDED",
        "INTERRUPTED",
        "BLOCKED",
    }
    assert b"PRIVATE_FAILURE" not in encode(end)


def test_only_consumed_direct_plans_and_exact_project_can_be_observed(service):
    db, key = service.db, project(service)
    other = project(service, "Other")
    plan = draft(service, key, epochs=1)
    binding = dict(approval(plan), metric="f1", threshold=900)
    with pytest.raises(Problem, match="WATCH_UNAVAILABLE"):
        plan_watch.status(db, None, binding)
    write(service, "approve", **approval(plan))
    with pytest.raises(Problem, match="WATCH_UNAVAILABLE"):
        plan_watch.validate(db, key, binding)
    (task,) = write(service, "enqueue", **approval(plan))["tasks"]
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        plan_watch.validate(db, other, binding)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        plan_watch.status(db, other, binding)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        plan_watch.curve(db, other, binding, dict(seed=2, rate=80))
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        plan_watch.status(db, key, dict(binding, digest="0" * 64))
    complete(service, worker.claim(service))
    first = status(db, key, binding)
    deferred(first, "INSUFFICIENT_SEEDS", "ADD_SEEDS")
    assert first["groups"][0]["n"] == 1 and first["trials"][0]["value"] is not None
    follow = write(service, "continuation", task=task["id"], epochs=2)["plan"]
    write(service, "approve", **approval(follow))
    write(service, "enqueue", **approval(follow))
    with pytest.raises(Problem, match="WATCH_UNAVAILABLE"):
        plan_watch.status(db, None, dict(approval(follow), metric="f1", threshold=0))
    # A dependency alone does not inherit weights. Other plans must not affect the first.
    child, _ = enqueue(service, key, after=task["id"])
    assert status(db, key, child)["total"] == 1
    assert status(db, key, binding) == first


@pytest.mark.parametrize(
    "options",
    [
        {"metric": "loss"},
        {"metric": "Accuracy"},
        {"metric": []},
        {"metric": None},
        {"threshold": False},
        {"threshold": True},
        {"threshold": 0.5},
        {"threshold": "500"},
        {"threshold": -1},
        {"threshold": 1001},
        {"metric": "val_loss", "threshold": 1000001},
        {"digest": "F" * 64},
        {"digest": ["0" * 64]},
        {"plan": "short"},
        {"direction": "maximize"},
        {"project": "0" * 32},
        {"request": "0" * 32},
        {"seeds": [1]},
        {"task": "0" * 32},
    ],
)
def test_invalid_bindings_rejected_before_a_read(measured, options):
    _, key, selection, _, _ = measured
    invalid = dict(selection, **options)
    with patch.object(records, "plan_info", side_effect=AssertionError):
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            plan_watch.selection(invalid)
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            plan_watch.validate(None, key, invalid)
        with pytest.raises(Problem, match="^INVALID_REQUEST$"):
            plan_watch.status(None, None, invalid)


def test_direct_template_variant_exposes_only_the_frozen_grid(service):
    key = project(service)
    original = draft(service, key, seeds=[0, 8])
    template = save(service, original)
    plan = make(service, template, rates=[50], epochs=4)
    write(service, "approve", **approval(plan))
    write(service, "enqueue", **approval(plan))
    binding = dict(approval(plan), metric="f1", threshold=100)
    with patch.object(permits, "issued", side_effect=AssertionError):
        view = status(service.db, key, binding)
    assert view["total_epochs"] == 8
    assert [t["rate"] for t in view["trials"]] == [50, 50]
    for private in ("id", "digest", "name", "plan"):
        assert template[private].encode() not in encode(view)


def test_missing_binding_fields_and_invalid_scope_do_not_fall_back_to_operator(measured):
    active, key, binding, _, _ = measured
    db = active.db
    for selector in (
        None,
        [],
        *({k: v for k, v in binding.items() if k != drop} for drop in binding),
    ):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            plan_watch.validate(db, key, selector)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        plan_watch.validate(db, None, binding)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        plan_watch.status(db, "wrong", binding)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        plan_watch.curve(db, None, binding, dict(seed=1, rate=20))
    for metric, high in (("val_loss", 1000000), ("accuracy", 1000)):
        for threshold in (0, high):
            selection = dict(binding, metric=metric, threshold=threshold)
            plan_watch.validate(db, key, selection)


@pytest.mark.parametrize(
    "options",
    [
        {"after": True},
        {"after": -1},
        {"after": 4},
        {"after": 201},
        {"after": 0.0},
        {"limit": 51},
        {"limit": False},
        {"limit": 0},
        {"limit": None},
        {"seed": False},
        {"seed": -1},
        {"seed": 1000000},
        {"seed": 2},
        {"seed": "1"},
        {"rate": True},
        {"rate": 0},
        {"rate": 1001},
        {"rate": 60},
        {"task": "0" * 32},
        {"metric": "uar"},
        {"threshold": 0},
        {"project": "0" * 32},
        {"plan": "0" * 32},
        {"request": "0" * 32},
    ],
)
def test_curve_rejects_out_of_scope_or_invalid_arguments(measured, options):
    service, key, binding, _, _ = measured
    with pytest.raises(Problem, match="^INVALID_REQUEST$"):
        plan_watch.curve(service.db, key, binding, dict({"seed": 1, "rate": 20}, **options))


def reseal(db):
    """Synthetic histories for exercising semantic checks beyond stale outer digests."""
    previous = ""
    for row in db.execute("SELECT * FROM events ORDER BY seq").fetchall():
        previous = digest([previous, *row[:-1]])
        db.execute("UPDATE events SET stamp=? WHERE seq=?", (previous, row["seq"]))


def change_plan(db, binding, **options):
    row = db.execute("SELECT * FROM plans WHERE id=?", (binding["plan"],)).fetchone()
    body = dict(decode(row["body"]), **options)
    if body.get("runtime") is None:
        body.pop("runtime", None)
        db.execute("UPDATE events SET subject=NULL WHERE kind='PROGRESS'")
    stamp = digest(body)
    binding["digest"] = stamp
    db.execute("UPDATE plans SET body=?,digest=?", (encode(body), stamp))
    db.execute("UPDATE events SET evidence=? WHERE kind IN ('DRAFT','CONSUMED')", (stamp,))
    db.execute(
        "UPDATE events SET evidence=? WHERE kind='APPROVED'", (digest([stamp, row["expires"]]),)
    )
    reseal(db)


def replace_metric(db, key, epoch, field, value):
    row = db.execute("SELECT body FROM points WHERE task=? AND epoch=?", (key, epoch)).fetchone()
    point = decode(row[0])
    point[field] = value
    stamp = digest([key, point])
    db.execute(
        "UPDATE points SET body=?,stamp=? WHERE task=? AND epoch=?",
        (encode(point), stamp, key, epoch),
    )
    proof = db.execute(
        "SELECT seq,subject FROM events WHERE task=? AND kind='PROGRESS' "
        "ORDER BY seq LIMIT 1 OFFSET ?",
        (key, epoch - 1),
    ).fetchone()
    db.execute("UPDATE events SET evidence=? WHERE seq=?", (digest([stamp, proof[1]]), proof[0]))


@pytest.mark.parametrize("metric", plan_watch.METRICS)
@pytest.mark.parametrize("change", ["lower", "equal", "higher"])
def test_inclusive_unrounded_threshold_applies_to_the_last_epoch_only(snapshot, metric, change):
    db, key, binding = snapshot
    value = {"lower": math.nextafter(0.5, 0), "equal": 0.5, "higher": math.nextafter(0.5, 1)}[
        change
    ]
    for task, rate in db.execute("SELECT id,rate FROM tasks").fetchall():
        # The earlier point would reverse the answer if a best epoch were selected.
        replace_metric(db, task, 1, metric, 0.0 if metric == "val_loss" else 1.0)
        other = 0.7 if metric == "val_loss" else 0.3
        replace_metric(db, task, 3, metric, value if rate == 20 else other)
    reseal(db)
    watch = status(db, key, dict(binding, metric=metric, threshold=500))
    reached = value <= 0.5 if metric == "val_loss" else value >= 0.5
    assert watch["groups"][0] == dict(rate=20, n=2, mean=value, stdev=0.0, reached=reached)
    assert watch["groups"][1]["reached"] is False
    assert (watch["verdict"], watch["next_step"]) == (
        ("MET", "REVIEW_RESULTS") if reached else ("MISSED", "REVISIT_GRID")
    )


def test_missing_historical_runtime_cannot_be_filled_from_current_machine(snapshot):
    db, key, binding = snapshot
    change_plan(db, binding, runtime=None)
    # A restored legacy plan retained latest-step provenance without a runtime field.
    view = status(db, key, binding)
    deferred(view, "UNVERIFIED", "CHECK_RUNTIME")
    assert view["succeeded"] == 4 and all(g["n"] == 2 for g in view["groups"])
    assert len(curve(db, key, binding)["points"]) == 3
    assert all(t["value"] is not None for t in view["trials"])


def test_recorded_runtime_remains_eligible_across_a_change_of_reader(snapshot):
    db, key, binding = snapshot
    original = status(db, key, binding)
    with (
        patch.object(continuation, "runtime", side_effect=AssertionError),
        patch.object(training, "source", side_effect=AssertionError),
    ):
        assert status(db, key, binding) == original


@pytest.mark.parametrize(
    "change",
    [
        {"target": "ssh"},
        {"template": {}},
        {"unrecognized": True},
        {"runtime": "invalid"},
        {"seeds": [True, 9]},
        {"rates": [20.0, 80]},
        {"rates": [20, 20]},
        {"seeds": [1, 9, 8]},
        {"epochs": True},
        {"epochs": 201},
        {"priority": -1},
        {"after": "0" * 32},
        {"source": "b" * 64},
    ],
)
def test_parameters_are_validated_even_if_the_plan_and_approval_digests_agree(snapshot, change):
    db, key, binding = snapshot
    change_plan(db, binding, **change)
    with pytest.raises(Problem) as caught:
        plan_watch.validate(db, key, binding)
    assert caught.value.code != "INVALID_REQUEST"


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM tasks WHERE rate=80 AND seed=9",
        "UPDATE tasks SET seed=999 WHERE seed=9",
        "UPDATE tasks SET run=replace(run,substr(run,1,1),'z') WHERE rate=80",
        "UPDATE tasks SET attempt='11111111111111111111111111111111' WHERE rate=80 AND seed=9",
        "UPDATE tasks SET priority=4 WHERE rate=80",
        "UPDATE tasks SET project='foreign' WHERE rate=80",
        "UPDATE tasks SET epochs=4 WHERE rate=80",
        "UPDATE tasks SET state='CANCELLED' WHERE rate=80",
        "UPDATE tasks SET checkpoint=x'7b7d' WHERE rate=80",
        "UPDATE tasks SET stamp='bad' WHERE rate=80",
        "UPDATE sources SET content=x'00'",
        "UPDATE projects SET name='different'",
        "UPDATE plans SET body=x'7b7d'",
        "DELETE FROM events WHERE kind='CONSUMED'",
        "DELETE FROM events WHERE kind='TASK' AND state='QUEUED'",
        "DELETE FROM events WHERE seq=(SELECT min(seq) FROM events WHERE kind='PROGRESS')",
        "UPDATE events SET stamp='bad' WHERE kind='APPROVED'",
        "UPDATE events SET stamp='bad' WHERE kind='CONSUMED'",
        "UPDATE events SET stamp='bad' WHERE kind='TASK' AND state='SUCCEEDED'",
        "UPDATE events SET actor='bad' WHERE kind='TASK' AND state='RUNNING'",
        "UPDATE events SET stamp='bad' WHERE kind='TASK' AND state='QUEUED'",
        "UPDATE points SET body=x'7b7d' WHERE epoch=3",
    ],
)
def test_damaged_grid_fails_all_views_even_when_requested_pair_is_unaffected(snapshot, sql):
    db, key, binding = snapshot
    db.execute(sql)
    with pytest.raises(Problem):
        plan_watch.validate(db, key, binding)
    with pytest.raises(Problem):
        plan_watch.status(db, None, binding)
    with pytest.raises(Problem):
        plan_watch.curve(db, key, binding, dict(seed=1, rate=20))


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE events SET state='other' WHERE kind='PROJECT'",
        "UPDATE events SET evidence='wrong' WHERE kind='TASK' AND state='SUCCEEDED'",
        "UPDATE events SET actor='other' WHERE kind='CONSUMED'",
        "UPDATE events SET actor='operator' WHERE kind='TASK' AND state='RUNNING'",
        "UPDATE events SET subject='other' WHERE kind='TASK' AND state='SUCCEEDED'",
        "UPDATE events SET evidence='wrong' WHERE kind='CONSUMED'",
        "UPDATE events SET subject='wrong' WHERE kind='TASK' AND state='QUEUED'",
        "UPDATE events SET state='RUNNING' WHERE kind='TASK' AND state='SUCCEEDED'",
        "UPDATE events SET state='CANCELLED' WHERE kind='PROGRESS'",
        "UPDATE events SET subject='wrong' WHERE kind='PROGRESS'",
        "UPDATE events SET actor='not-worker' WHERE kind='PROGRESS'",
        "UPDATE events SET evidence='wrong' WHERE kind='APPROVED'",
    ],
)
def test_mismatched_event_relationships_rejected_after_digest_recalculation(snapshot, sql):
    db, key, binding = snapshot
    db.execute(sql)
    reseal(db)
    with pytest.raises(Problem):
        plan_watch.status(db, key, binding)


@pytest.mark.parametrize("kind", ["CONSUMED", "INHERITED", "PROJECT", "TASK"])
def test_duplicate_events_or_unexpected_inherited_progress(snapshot, kind):
    db, key, binding = snapshot
    task = db.execute("SELECT id FROM tasks").fetchone()[0]
    store.event(
        db,
        "worker" if kind == "INHERITED" else "operator",
        kind,
        project=key,
        task=task if kind == "INHERITED" else None,
        subject=binding["plan"] if kind in ("CONSUMED", "TASK") else None,
        state=kind if kind == "CONSUMED" else None,
        evidence=binding["digest"],
    )
    with pytest.raises(Problem, match="WATCH_CHANGED"):
        plan_watch.validate(db, key, binding)
    with pytest.raises(Problem, match="WATCH_CHANGED"):
        plan_watch.status(db, key, binding)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("accuracy", True),
        ("accuracy", -0.1),
        ("accuracy", 1.000001),
        ("f1", "private"),
        ("uar", None),
        ("val_loss", -1.0),
        ("lr", 0.5),
        ("samples", 3),
        ("other", "private"),
    ],
)
def test_a_metric_must_be_numeric_in_bounds_and_belong_to_the_exact_task(snapshot, field, value):
    db, key, binding = snapshot
    task = db.execute("SELECT id FROM tasks WHERE seed=9 AND rate=80").fetchone()[0]
    replace_metric(db, task, 3, field, value)
    reseal(db)
    with pytest.raises(Problem) as caught:
        plan_watch.status(db, key, binding)
    assert "private" not in str(caught.value)


@pytest.mark.parametrize("mutation", ["stamp", "point", "range", "subject"])
def test_curve_checks_even_history_before_the_page(snapshot, mutation):
    db, key, binding = snapshot
    task = db.execute("SELECT id FROM tasks WHERE seed=1 AND rate=20").fetchone()[0]
    if mutation == "stamp":
        db.execute(
            "UPDATE events SET stamp='bad' WHERE seq=(SELECT min(seq) FROM events "
            "WHERE task=? AND kind='PROGRESS')",
            (task,),
        )
    elif mutation == "point":
        db.execute("UPDATE points SET body=x'7b7d' WHERE task=? AND epoch=1", (task,))
    elif mutation == "subject":
        stamp = db.execute("SELECT stamp FROM points WHERE task=? AND epoch=1", (task,)).fetchone()[
            0
        ]
        bad = "z" * 64
        db.execute(
            "UPDATE events SET subject=?,evidence=? WHERE seq=(SELECT min(seq) FROM events "
            "WHERE task=? AND kind='PROGRESS')",
            (bad, digest([stamp, bad]), task),
        )
        reseal(db)
    else:
        replace_metric(db, task, 1, "accuracy", "private")
        reseal(db)
    with pytest.raises(Problem):
        curve(db, key, binding, after=2, limit=1)


def test_schedule_tamper_never_changes_observed_hold_status(service):
    key = project(service)
    binding, (task,) = enqueue(service, key)
    write(service, "schedule", task=task["id"], priority=5, held=True, revision=0)
    assert status(service.db, key, binding)["held"] == 1
    with closing(copy_ledger(service)) as db:
        db.execute("UPDATE schedules SET held=0")
        with pytest.raises(Problem, match="SCHEDULE_CHANGED"):
            plan_watch.validate(db, key, binding)


def test_hold_forbids_a_claim_and_is_not_current_after_restore(service):
    key = project(service)
    binding, (task,) = enqueue(service, key)
    initial = status(service.db, key, binding)
    write(service, "schedule", task=task["id"], priority=9, held=False, revision=0)
    assert status(service.db, key, binding) == initial
    write(service, "schedule", task=task["id"], priority=9, held=True, revision=1)
    with closing(copy_ledger(service)) as db:
        worker.transition(db, task, "RUNNING")
        with pytest.raises(Problem, match="WATCH_CHANGED"):
            plan_watch.validate(db, key, binding)
    with closing(copy_ledger(service)) as db:
        backup._retire(db, {"controller": service.root.id}, "a" * 64)
        result = status(db, key, binding)
        deferred(result, "INCOMPLETE", "CHECK_TRIALS")
        assert result["held"] == 0 and result["finished"] == 1
        assert result["trials"][0]["state"] == "BLOCKED"


def fill_maximum_grid(service):
    """Use synthetic measurements with the persisted shape, without running 3200 epochs."""
    key = project(service)
    binding, tasks = enqueue(
        service, key, seeds=[2, 999999, 0, 1], rates=[1000, 90, 20, 1], epochs=200
    )
    with service.transaction(write=True) as db:
        for item in tasks:
            worker.transition(db, item, "RUNNING")
            for epoch in range(1, 201):
                point = dict(
                    epoch=epoch,
                    samples=epoch * training.TRAIN_SIZE,
                    lr=item["rate"] / 1000,
                    loss=0.7,
                    val_loss=0.6,
                    accuracy=epoch / 200,
                    f1=0.5,
                    uar=0.4,
                )
                frame = dict(
                    format=training.FORMAT,
                    source=item["source"],
                    seed=item["seed"],
                    rate=item["rate"],
                    epoch=epoch,
                    weights=[0.0] * training.DIMENSIONS,
                )
                frame["digest"] = digest(frame)
                continuation.progress(db, item, point, digest(frame))
            db.execute(
                "UPDATE tasks SET epoch=200,checkpoint=?,stamp=? WHERE id=?",
                (encode(frame), digest(frame), item["id"]),
            )
            worker.transition(db, item, "SUCCEEDED")
    return key, binding


def test_maximum_grid_uses_only_latest_points_and_one_full_history_per_curve(service):
    key, binding = fill_maximum_grid(service)
    with closing(store.connect(service.root.db, readonly=True)) as db:
        db.execute("BEGIN")
        store.verify(db)
        original = records.point
        with patch.object(records, "point", wraps=original) as checked:
            watch = status(db, key, binding)
            assert checked.call_count == 16
            assert watch["completed_epochs"] == watch["total_epochs"] == 3200
            assert watch["total"] == watch["succeeded"] == 16
            assert watch["verdict"] == "MET" and len(encode(watch)) < 4096
            first = curve(db, key, binding)
            assert checked.call_count == 16 + 16 + 200
            assert len(first["points"]) == first["next"] == 20
        cursor = first["next"]
        rows = first["points"]
        while cursor is not None:
            page = curve(db, key, binding, after=cursor, limit=50)
            assert len(page["points"]) <= 50
            rows.extend(page["points"])
            cursor = page["next"]
        assert rows == [dict(epoch=i, value=i / 200) for i in range(1, 201)]
        empty = curve(db, key, binding, after=200)
        assert empty["points"] == [] and empty["next"] is None
        assert db.total_changes == 0
