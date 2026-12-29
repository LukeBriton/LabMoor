"""Replay real local SQLite searches. All damaged histories are disposable test copies."""

from __future__ import annotations

import statistics
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from itertools import product
from unittest.mock import patch

import pytest
from test_controller_decisions import project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_plan_watch import complete, copy_ledger

from labmoor.controller import (
    backup,
    continuation,
    identity,
    operations,
    race_history,
    racing,
    store,
    training,
    worker,
)
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest, encode

RECEIPT = set("id project digest state revision plans expires".split())
SUMMARY = RECEIPT | set("metric target created max_trials max_work".split())
DETAIL = SUMMARY | set(
    "preview rounds used_trials used_work remaining_trials remaining_work".split()
)
ROUND = set(
    "index plan digest epochs rates seeds finished total completed_epochs trials decision".split()
)


def start(service, key, **options):
    spec = dict(
        project=key, seeds=[2, 5], rates=[20, 80], epochs=[1, 2], metric="val_loss", target=None
    )
    spec.update(options)
    preview = operations.handle(service, "race-preview", spec)["preview"]
    assert preview["input"] == spec and preview["controller"] == service.root.id
    params = dict(spec, reviewed=preview["digest"])
    request = identity.new_id()
    result = operations.handle(service, "race-start", dict(params, request=request))
    original = result["race"]
    assert original.keys() == RECEIPT and original["state"] == "ACTIVE"
    assert original["project"] == key and original["digest"] == preview["digest"]
    assert len(original["plans"]) == 1
    race_history.receipt(service.db, "race-start", digest(["race-start", params]), result)
    return params, original, request


def read(db, key):
    before = db.total_changes
    data = race_history.detail(db, key)
    assert data.keys() == DETAIL
    assert data["id"] == key and data["digest"] == data["preview"]["digest"]
    assert [r["plan"] for r in data["rounds"]] == data["plans"]
    assert data["remaining_trials"] == data["max_trials"] - data["used_trials"] >= 0
    assert data["remaining_work"] == data["max_work"] - data["used_work"] >= 0
    assert datetime.fromisoformat(data["expires"]) - datetime.fromisoformat(
        data["created"]
    ) == timedelta(seconds=300)
    assert race_history.summary(db, key) == {k: data[k] for k in SUMMARY}
    assert race_history.verify(db) is None and db.total_changes == before
    return data


def expect(code, call, *args, status=5, **kwargs):
    with pytest.raises(Problem, match=f"^{code}$") as caught:
        call(*args, **kwargs)
    assert caught.value.code == code and caught.value.status == status


def test_unknown_and_unrelated_normal_grid(service):
    key = project(service)
    db = service.db
    race_history.verify(db)
    for call in (race_history.detail, race_history.summary):
        expect("UNKNOWN_RACE", call, db, key, status=3)
        expect("INVALID_REQUEST", call, db, "private-path", status=2)
    spec = dict(project=key, seeds=[4, 11], rates=[60, 65], epochs=10)
    plan = write(service, "draft", **spec)["plan"]
    ref = dict(plan=plan["id"], digest=plan["digest"])
    write(service, "approve", **ref)
    write(service, "enqueue", **ref)
    race_history.verify(db)
    expect("UNKNOWN_RACE", race_history.detail, db, plan["id"], status=3)


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    root = store.initialize(tmp_path_factory.mktemp("grid") / "实验 & 三轮")
    with store.authority(root) as service:
        key = project(service)
        args, first, request = start(
            service, key, rates=[10, 40, 100, 200], epochs=[1, 2, 3], target=0
        )
        points = {}
        while task := worker.claim(service):
            points[task["id"]] = complete(service, task)
        assert len(points) == 14
        yield service, args, first, request, points


@pytest.fixture
def archive(finished):
    service, args, first, _, _ = finished
    with closing(copy_ledger(service)) as db:
        yield db, args, first


def test_three_rounds_use_complete_real_records_and_never_mint_new_receipts(finished):
    service, args, first, request, points = finished
    db = service.db
    before = db.total_changes
    replay = operations.handle(service, "race-start", dict(args, request=request))
    assert replay == dict(race=first)
    assert db.total_changes == before
    with (
        patch.object(codec, "now", side_effect=AssertionError),
        patch.object(worker, "claim", side_effect=AssertionError),
        patch.object(operations, "write", side_effect=AssertionError),
        patch.object(continuation, "runtime", side_effect=AssertionError),
        patch.object(training, "train", side_effect=AssertionError),
        patch.object(training, "source", side_effect=AssertionError),
    ):
        data = read(db, first["id"])
        assert data["state"] == "COMPLETE"
        assert data["revision"] > first["revision"] and first["plans"] == data["plans"][:1]
        assert data["used_trials"] == data["max_trials"] == 14
        assert data["used_work"] == data["max_work"] == 22
        rates = args["rates"]
        for index, row in enumerate(data["rounds"], 1):
            assert row.keys() == ROUND and row["index"] == row["epochs"] == index
            assert row["finished"] == row["total"] == 2 * len(rates)
            assert row["completed_epochs"] == row["epochs"] * row["total"]
            assert row["rates"] == rates and row["seeds"] == args["seeds"]
            observed = {}
            for trial, pair in zip(row["trials"], product(args["seeds"], rates), strict=True):
                seed, rate = pair
                value = points[trial["id"]][-1]["val_loss"]
                assert trial == dict(
                    id=trial["id"],
                    seed=seed,
                    rate=rate,
                    epoch=index,
                    state="SUCCEEDED",
                    value=value,
                )
                observed.setdefault(rate, []).append(value)
            groups = row["decision"]["groups"]
            ordered = sorted(rates, key=lambda rate: statistics.mean(observed[rate]))
            for group, rate in zip(groups, rates, strict=True):
                assert group == dict(
                    rate=rate,
                    n=2,
                    mean=statistics.mean(observed[rate]),
                    stdev=statistics.stdev(observed[rate]),
                    rank=1 + ordered.index(rate),
                )
            rates = sorted(ordered[: len(rates) // 2])
            assert row["decision"] == dict(
                outcome="PROMOTE" if index < 3 else "COMPLETE",
                direction="minimize",
                selected=rates,
                groups=groups,
            )
        assert rates == []
        race_history.receipt(db, "race-start", digest(["race-start", args]), replay)


def test_held_partial_cancelled_and_failed_trials_do_not_disclose_partial_metrics(service):
    key = project(service)
    write(service, "pause")
    _, first, _ = start(service, key, epochs=[2, 3], metric="f1")
    race, db = first["id"], service.db
    initial = read(db, race)
    assert (initial["used_trials"], initial["remaining_trials"]) == (4, 2)
    assert (initial["used_work"], initial["remaining_work"]) == (8, 6)
    assert initial["revision"] == first["revision"]
    assert initial["rounds"][0]["decision"]["outcome"] == "WAIT"
    held = initial["rounds"][0]["trials"][1]["id"]
    write(service, "schedule", task=held, revision=0, priority=9, held=True)
    assert read(db, race) == initial
    write(service, "resume")
    partial = worker.claim(service)
    point, frame = next(training.train(partial["seed"], partial["rate"], partial["epochs"]))
    assert worker.persist(service, partial, point, frame)
    write(service, "cancel", task=partial["id"])
    row = read(db, race)["rounds"][0]
    assert row["finished"] == 0 and row["completed_epochs"] == 1
    assert row["trials"][0]["state"] == "CANCEL_REQUESTED"
    assert all(t["value"] is None for t in row["trials"])
    worker.settle(service, partial)
    worker.settle(service, worker.claim(service), "PRIVATE_FAILURE")
    complete(service, worker.claim(service))
    assert worker.claim(service) is None
    current = read(db, race)
    assert current["state"] == "ACTIVE" and current["rounds"][0]["finished"] == 3
    assert current["rounds"][0]["decision"]["outcome"] == "INCOMPLETE"
    assert b"PRIVATE_FAILURE" not in encode(current)
    write(service, "cancel", task=held)
    assert worker.claim(service) is None
    end = read(db, race)
    assert end["state"] == "INCOMPLETE" and end["plans"] == first["plans"]
    last = end["rounds"][0]
    assert last["finished"] == 4 and last["completed_epochs"] == 3
    assert [t["value"] is not None for t in last["trials"]] == [False, False, False, True]
    assert all(g["rank"] is g["mean"] is g["stdev"] is None for g in last["decision"]["groups"])


def test_manual_close_keeps_live_trial_progress_and_both_original_receipts(service):
    db = service.db
    args, first, _ = start(service, project(service))
    race = first["id"]
    for _ in range(4):
        complete(service, worker.claim(service))
    running = worker.claim(service)
    previous = read(db, race)
    assert len(previous["rounds"]) == 2 and previous["state"] == "ACTIVE"
    close = dict(race=race, revision=previous["revision"])
    closed = write(service, "race-close", **close)
    assert closed["race"]["state"] == "CLOSED" and closed["race"]["revision"] > close["revision"]
    complete(service, running)
    complete(service, worker.claim(service))
    assert worker.claim(service) is None
    data = read(db, race)
    assert data["state"] == "CLOSED" and data["rounds"][-1]["decision"]["outcome"] == "COMPLETE"
    assert {k: data[k] for k in RECEIPT} == closed["race"]
    race_history.receipt(db, "race-start", digest(["race-start", args]), dict(race=first))
    race_history.receipt(db, "race-close", digest(["race-close", close]), closed)
    for stale in (first["revision"], data["revision"], 0):
        stamp = digest(["race-close", dict(close, revision=stale)])
        expect("REQUEST_CHANGED", race_history.receipt, db, "race-close", stamp, closed)


@pytest.mark.parametrize("reason", ["TARGET_MET", "TIED", "EXPIRED", "INPUT_CHANGED"])
def test_outcomes_are_inert_and_no_decision_is_replayed_as_a_write(service, reason):
    key = project(service)
    args = dict(metric="accuracy", target=0) if reason == "TARGET_MET" else {}
    _, first, _ = start(service, key, **args)
    if reason == "EXPIRED":
        write(service, "pause")
        with patch.object(codec, "now", return_value=first["expires"]):
            assert worker.claim(service) is None
    else:
        for _ in range(4):
            task = worker.claim(service)
            if reason == "TIED":
                point, checkpoint = next(training.train(task["seed"], task["rate"], 1))
                assert not worker.persist(service, task, dict(point, val_loss=0.5), checkpoint)
            else:
                complete(service, task)
        if reason == "INPUT_CHANGED":
            with patch.object(continuation, "runtime", return_value="0" * 64):
                assert worker.claim(service) is None
        else:
            assert worker.claim(service) is None
    data = read(service.db, first["id"])
    assert data["state"] == reason and data["plans"] == first["plans"]
    assert data["remaining_trials"] == 2 and data["remaining_work"] == 4
    expected = {"EXPIRED": "WAIT", "INPUT_CHANGED": "PROMOTE"}.get(reason, reason)
    assert data["rounds"][0]["decision"]["outcome"] == expected


def restored(root, path, suffix):
    package = path / ("备份 & " + suffix + ".lmb")
    saved = backup.export(root.home, package)
    assert backup.verify(package, saved["sha256"]) == saved
    destination = path / ("恢复 " + suffix)
    status = backup.restore(destination, package, saved["sha256"], dry_run=False)
    target = identity.load(destination)
    assert status["restored"] and status["controller"] == target.id != root.id
    return target


def test_two_restores_retire_only_active_authority_and_preserve_previous_searches(root, tmp_path):
    with store.authority(root) as service:
        key = project(service)
        _, already, _ = start(service, key)
        write(service, "race-close", race=already["id"], revision=already["revision"])
        _, active, _ = start(service, key)
        expect("RACE_DAMAGED", race_history.summary, service.db, active["id"], controller="0" * 32)
        assert (
            race_history.summary(service.db, active["id"], controller=root.id)["state"] == "ACTIVE"
        )
    middle = restored(root, tmp_path, "甲")
    with store.authority(middle) as service:
        db = service.db
        assert not db.execute("SELECT 1 FROM requests").fetchone()
        closed = read(db, already["id"])
        retired = read(db, active["id"])
        assert closed["state"] == "CLOSED" and retired["state"] == "RETIRED"
        for data in (closed, retired):
            assert data["preview"]["controller"] == root.id
            assert all(t["state"] == "BLOCKED" for t in data["rounds"][0]["trials"])
            assert (
                race_history.summary(db, data["id"], controller=middle.id)["state"] == data["state"]
            )
        _, newer, _ = start(service, key)
        assert read(db, newer["id"])["preview"]["controller"] == middle.id
    last = restored(middle, tmp_path, "乙")
    with store.authority(last) as service:
        db = service.db
        assert not db.execute("SELECT 1 FROM requests").fetchone()
        assert read(db, already["id"]) == closed
        assert read(db, active["id"]) == retired
        assert read(db, newer["id"])["state"] == "RETIRED"
        _, new, _ = start(service, key)
        assert read(db, new["id"])["preview"]["controller"] == last.id
        assert store.verify(db) > 0


def test_old_authority_cannot_cross_restore_even_when_root_identity_is_replaced(service):
    _, first, _ = start(service, project(service))
    with closing(copy_ledger(service)) as db:
        db.execute("UPDATE controller SET identity=?", ("0" * 64,))
        store.event(
            db, "operator", "SERVICE", state="RESTORED", subject=service.root.id, evidence="1" * 64
        )
        broken(db, first["id"])


def test_retirement_requires_the_restore_event(service):
    _, first, _ = start(service, project(service))
    with closing(copy_ledger(service)) as db:
        racing.retire(db)
        broken(db, first["id"])


def test_active_limit_is_historical_even_when_all_searches_are_later_closed(service):
    key = project(service)
    # Bypass admission only to create a history that exceeds the immutable replay bound.
    with patch.dict(service.limits, race_active=5):
        active = [start(service, key)[1] for _ in range(5)]
    for item in active:
        write(service, "race-close", race=item["id"], revision=item["revision"])
    assert service.db.execute("SELECT count(*) FROM race_ends").fetchone()[0] == 5
    expect("RACE_DAMAGED", race_history.verify, service.db)


def broken(db, key):
    before = db.total_changes
    for method in (race_history.detail, race_history.summary):
        expect("RACE_DAMAGED", method, db, key)
    expect("RACE_DAMAGED", race_history.verify, db)
    assert db.total_changes == before


def rechain(db):
    """Recompute the ordinary event chain to test independent semantic checks."""
    prior = ""
    for row in db.execute("SELECT * FROM events ORDER BY seq").fetchall():
        prior = digest([prior, *row[:-1]])
        db.execute("UPDATE events SET stamp=? WHERE seq=?", (prior, row["seq"]))
    store.verify_events(db)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE races SET preview=x'ff'",
        "UPDATE races SET preview='{}'",
        "UPDATE races SET preview=x'7b7d'",
        "UPDATE races SET project='unrecognized'",
        "UPDATE races SET seq=seq+1",
        "UPDATE races SET expires='2500-01-01T00:00:00+00:00'",
        "DELETE FROM races",
        "DELETE FROM race_rounds WHERE stage=2",
        "UPDATE race_rounds SET stage=0 WHERE stage=2",
        "UPDATE race_rounds SET stage=1.5 WHERE stage=2",
        "UPDATE race_rounds SET prior='wrong' WHERE stage=1",
        "UPDATE race_rounds SET prior='wrong' WHERE stage=2",
        "UPDATE race_rounds SET seq=seq+1 WHERE stage=3",
        "UPDATE race_rounds SET plan='missing' WHERE stage=2",
        "DELETE FROM race_ends",
        "UPDATE race_ends SET seq=seq-1",
        "UPDATE race_ends SET reason='CLOSED'",
        "UPDATE race_ends SET reason='BAD_REASON'",
        "UPDATE plans SET state='DRAFT' WHERE id=(SELECT plan FROM race_rounds WHERE stage=2)",
        "UPDATE plans SET expires='2500-01-01T00:00:00+00:00'",
        "UPDATE tasks SET checkpoint=x'7b7d' WHERE rowid=1",
        "UPDATE points SET stamp='changed' WHERE epoch=1 "
        "AND task=(SELECT id FROM tasks WHERE epochs=3 LIMIT 1)",
        "DELETE FROM points WHERE epoch=1 AND task=(SELECT id FROM tasks WHERE epochs=3 LIMIT 1)",
        "UPDATE sources SET content=x'ff'",
    ],
)
def test_bad_rows_counts_and_earlier_points_cannot_support_a_search(archive, sql):
    db, _, first = archive
    assert db.execute(sql).rowcount
    broken(db, first["id"])


@pytest.mark.parametrize(
    "kind,column,value",
    [
        ("RACE_STARTED", "actor", "worker"),
        ("RACE_STARTED", "at", "2024-03-01T00:00:00+00:00"),
        ("RACE_STARTED", "evidence", "untrusted"),
        ("RACE_STARTED", "state", "CLOSED"),
        ("RACE_STARTED", "project", None),
        ("RACE_STARTED", "task", "unexpected"),
        ("RACE_STARTED", "subject", "unrelated"),
        ("RACE_ROUND", "actor", "worker"),
        ("RACE_ROUND", "state", "COMPLETE"),
        ("RACE_ROUND", "evidence", "untrusted"),
        ("RACE_ROUND", "task", "unexpected"),
        ("RACE_ROUND", "subject", "unrelated"),
        ("RACE_ENDED", "actor", "operator"),
        ("RACE_ENDED", "evidence", "untrusted"),
        ("RACE_ENDED", "project", None),
        ("RACE_ENDED", "subject", "unrelated"),
        ("RACE_ENDED", "state", "TIED"),
        ("RACE_ENDED", "task", "unexpected"),
        ("DRAFT", "actor", "0" * 32),
        ("APPROVED", "at", "2500-01-01T00:00:00+00:00"),
        ("CONSUMED", "actor", "0" * 32),
        ("TASK", "state", "CANCELLED"),
        ("PROGRESS", "evidence", "untrusted"),
    ],
)
def test_rehashing_does_not_allow_altered_events(archive, kind, column, value):
    db, _, first = archive
    seq = db.execute("SELECT min(seq) FROM events WHERE kind=?", (kind,)).fetchone()[0]
    assert db.execute(f"UPDATE events SET {column}=? WHERE seq=?", (value, seq)).rowcount == 1
    rechain(db)
    broken(db, first["id"])


@pytest.mark.parametrize("kind", ["RACE_STARTED", "RACE_ROUND", "RACE_ENDED", "RACE_OTHER"])
def test_unindexed_search_events_are_not_ignored(archive, kind):
    db, _, first = archive
    store.event(db, "operator", kind, subject=identity.new_id(), project=first["project"])
    expect("RACE_DAMAGED", race_history.verify, db)


@pytest.mark.parametrize(
    "fault",
    [
        "controller",
        "source",
        "runtime",
        "seeds",
        "rates",
        "epochs",
        "target",
        "priority",
        "bool",
        "shape",
    ],
)
def test_resealed_preview_must_match_the_ordinary_grids_and_their_decisions(archive, fault):
    db, _, first = archive
    race = first["id"]
    preview = decode(db.execute("SELECT preview FROM races").fetchone()[0])
    if fault in ("controller", "source", "runtime"):
        preview[fault] = "0" * len(preview[fault])
    elif fault == "seeds":
        preview["input"]["seeds"] = [1, 2]
    elif fault == "rates":
        preview["input"]["rates"][0] = 1
    elif fault == "epochs":
        preview["input"]["epochs"][-1] = 4
        preview["stages"][-1].update(epochs=4, work=8)
        preview["max_work"] += 2
    elif fault == "target":
        preview["input"]["target"] = 1000000  # The first round should have stopped.
    elif fault == "priority":
        preview["priority"] = 6
    elif fault == "bool":
        preview["stages"][0]["epochs"] = True
    else:
        preview["private"] = "unrelated"
    del preview["digest"]
    preview["digest"] = digest(preview)
    db.execute("UPDATE races SET preview=?", (encode(preview),))
    db.execute(
        "UPDATE events SET evidence=? WHERE kind='RACE_STARTED'",
        (digest([race, preview, first["expires"]]),),
    )
    db.execute("UPDATE race_rounds SET prior=? WHERE stage=1", (preview["digest"],))
    plan = first["plans"][0]
    stamp = db.execute("SELECT digest FROM plans WHERE id=?", (plan,)).fetchone()[0]
    db.execute(
        "UPDATE events SET evidence=? WHERE seq=?",
        (digest([race, 1, plan, stamp, preview["digest"]]), first["revision"]),
    )
    rechain(db)
    broken(db, race)


def test_next_grid_must_contain_the_exact_selected_rates_even_with_correct_prior(service):
    _, first, _ = start(service, project(service))
    for _ in range(4):
        complete(service, worker.claim(service))
    race = first["id"]
    original = read(service.db, race)
    early = original["rounds"][0]
    assert early["decision"]["outcome"] == "PROMOTE"
    fake = deepcopy(early)
    fake["decision"]["selected"] = sorted(set(early["rates"]) - set(early["decision"]["selected"]))
    with service.transaction(write=True) as db:
        db.execute("SAVEPOINT synthetic")
        racing._round(db, race, original["preview"], first["expires"], fake)
        seq, plan, stamp = db.execute(
            "SELECT r.seq,r.plan,p.digest FROM race_rounds r "
            "JOIN plans p ON p.id=r.plan WHERE r.stage=2"
        ).fetchone()
        prior = digest(early)
        db.execute("UPDATE race_rounds SET prior=? WHERE stage=2", (prior,))
        db.execute(
            "UPDATE events SET evidence=? WHERE seq=?", (digest([race, 2, plan, stamp, prior]), seq)
        )
        rechain(db)
        broken(db, race)
        db.execute("ROLLBACK TO synthetic")
        db.execute("RELEASE synthetic")
    assert read(service.db, race) == original


@pytest.mark.parametrize("stage", [2, None])
def test_ordinary_task_success_must_precede_promotion_or_the_final_decision(archive, stage):
    db, _, first = archive
    if stage:
        start = (
            db.execute(
                "SELECT seq FROM events WHERE kind='DRAFT' "
                "AND subject=(SELECT plan FROM race_rounds WHERE stage=2)"
            ).fetchone()[0]
            - 1
        )
        stop = db.execute("SELECT seq FROM race_rounds WHERE stage=2").fetchone()[0]
        db.execute("UPDATE race_rounds SET seq=seq-1 WHERE stage=2")
    else:
        stop = db.execute("SELECT seq FROM race_ends").fetchone()[0]
        start = stop - 1
        db.execute("UPDATE race_ends SET seq=seq-1")
    assert db.execute("SELECT state FROM events WHERE seq=?", (start,)).fetchone()[0] == "SUCCEEDED"
    # Shift the entire issuance, preserving all its contiguous events and every per-task history.
    db.execute("UPDATE events SET seq=-seq WHERE seq BETWEEN ? AND ?", (start, stop))
    db.execute(
        "UPDATE events SET seq=CASE WHEN seq=? THEN ? ELSE -seq-1 END WHERE seq<0", (-start, stop)
    )
    rechain(db)
    broken(db, first["id"])


@pytest.mark.parametrize("mode", ["PAUSED", "DRAINING", "STOPPED"])
def test_promotion_cannot_take_place_while_the_service_is_not_running(archive, mode):
    db, _, first = archive
    db.execute("UPDATE events SET state=? WHERE kind='SERVICE' AND state='RUNNING'", (mode,))
    rechain(db)
    broken(db, first["id"])


def test_deadline_is_exclusive_for_the_whole_transaction(archive):
    db, _, first = archive
    db.execute(
        "UPDATE events SET at=? WHERE seq=(SELECT seq FROM race_rounds WHERE stage=2)",
        (first["expires"],),
    )
    rechain(db)
    broken(db, first["id"])


@pytest.mark.parametrize("reason", ["INCOMPLETE", "EXPIRED", "UNKNOWN", "TIED"])
def test_incomplete_cannot_be_frozen_while_other_trials_are_still_running(service, reason):
    _, first, _ = start(service, project(service))
    worker.settle(service, worker.claim(service), "FAILED")
    current = read(service.db, first["id"])["rounds"][0]
    assert current["decision"]["outcome"] == "INCOMPLETE" and current["finished"] < current["total"]
    proof = digest(current) if reason in ("TIED", "INCOMPLETE") else None
    with closing(copy_ledger(service)) as db:
        racing._end(db, first["id"], first["project"], first["revision"], reason, proof=proof)
        broken(db, first["id"])


@pytest.mark.parametrize("table", ["races", "race_rounds", "race_ends"])
def test_unreferenced_search_indexes_are_rejected(archive, table):
    db, _, first = archive
    other = identity.new_id()
    if table == "races":
        db.execute(
            "INSERT INTO races SELECT ?,project,9999,preview,expires FROM races LIMIT 1", (other,)
        )
    elif table == "race_rounds":
        db.execute(
            "INSERT INTO race_rounds VALUES(?,1,?,9999,?)",
            (other, identity.new_id(), first["digest"]),
        )
    else:
        db.execute("INSERT INTO race_ends VALUES(?,9999,'CLOSED')", (other,))
    expect("RACE_DAMAGED", race_history.verify, db)


@pytest.mark.parametrize(
    "part",
    [
        "id",
        "project",
        "state",
        "digest",
        "expires",
        "revision",
        "float",
        "plans",
        "tuple",
        "extra",
        "outer",
        "shape",
        "missing",
        "stamp",
        "without-target",
        "other-action",
        "close",
    ],
)
def test_only_the_original_first_round_and_exact_write_parameters_are_receipted(archive, part):
    db, args, first = archive
    action = "race-start"
    result = dict(race=deepcopy(first))
    item = result["race"]
    if part in ("id", "project", "state", "digest", "expires"):
        item[part] = "0" * len(item[part])
    elif part == "revision":
        item["revision"] = race_history.detail(db, first["id"])["revision"]
    elif part == "float":
        item["revision"] = float(item["revision"])
    elif part == "plans":
        item["plans"] = race_history.detail(db, first["id"])["plans"]
    elif part == "tuple":
        item["plans"] = tuple(item["plans"])
    elif part == "extra":
        item["private"] = "unexpected"
    elif part == "outer":
        result["ok"] = True
    elif part == "shape":
        result["race"] = []
    elif part == "missing":
        del item["id"]
    elif part == "without-target":
        args = {k: v for k, v in args.items() if k != "target"}
    elif part == "other-action":
        action = "approve"
    elif part == "close":
        action = "race-close"
        args = dict(race=item["id"], revision=item["revision"])
    stamp = "0" * 64 if part == "stamp" else digest([action, args])
    expect("REQUEST_CHANGED", race_history.receipt, db, action, stamp, result)


def test_offline_audit_catches_a_resealed_but_later_start_receipt(archive):
    db, _, first = archive
    row = db.execute("SELECT * FROM requests WHERE action='race-start'").fetchone()
    false = decode(row["response"])
    false["race"]["revision"] = race_history.detail(db, first["id"])["revision"]
    stamp = digest([row["actor"], row["request"], row["args_digest"], false])
    db.execute(
        "UPDATE requests SET response=?,stamp=? WHERE action='race-start'", (encode(false), stamp)
    )
    expect("REQUEST_CHANGED", store.verify, db)
    db.execute("DELETE FROM requests")
    assert store.verify(db) > 0


def test_a_damaged_early_progress_seal_invalidates_the_promotion_history(archive):
    db, _, first = archive
    seq = db.execute(
        "SELECT min(seq) FROM events WHERE kind='PROGRESS' AND task="
        "(SELECT id FROM tasks WHERE epochs=3 LIMIT 1)"
    ).fetchone()[0]
    db.execute("UPDATE events SET stamp=? WHERE seq=?", ("0" * 64, seq))
    broken(db, first["id"])


@pytest.mark.parametrize("field", ["actor", "subject", "project", "evidence"])
def test_invented_running_service_cannot_authorize_a_round(archive, field):
    db, _, first = archive
    db.execute(
        f"UPDATE events SET {field}=? WHERE kind='SERVICE' AND state='RUNNING'", ("fabricated",)
    )
    rechain(db)
    broken(db, first["id"])
