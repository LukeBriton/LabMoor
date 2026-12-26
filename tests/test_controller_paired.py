"""Only the selected sealed trials contribute to a descriptive paired difference."""

from __future__ import annotations

import sqlite3
import statistics
from contextlib import closing
from unittest.mock import patch

import pytest
from test_controller_decisions import project, queue, write
from test_controller_reports import child, complete, read, save

from labmoor.controller import (
    analysis,
    backup,
    continuation,
    identity,
    operations,
    paired,
    records,
    reports,
    store,
    training,
    worker,
)
from labmoor.private import Problem, decode, digest, encode

SCOPE = records.Scope()
RATES = (50, 200)


def request(key, **changes):
    return dict(dict(report=key, epochs=2, baseline=50, candidate=200), **changes)


def compare(db, key, **changes):
    result = paired.read(db, SCOPE, request(key, **changes))
    assert set(result) == {"paired"}
    data = result["paired"]
    assert data["evidence"] == digest({k: v for k, v in data.items() if k != "evidence"})
    assert data["n"] == len(data["pairs"]) and data["missing"] == len(data["excluded"])
    assert data["total"] == data["n"] + data["missing"]
    return data


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    root = store.initialize(tmp_path_factory.mktemp("paired") / "已保存")
    with store.authority(root) as service:
        key = project(service)
        seeds = [12, 0, 999999, 7]
        left = queue(service, key, seeds=seeds, rates=[50])
        right = queue(service, key, seeds=seeds[::-1], rates=[200])
        other = queue(service, key, seeds=[7], rates=list(RATES), epochs=1)
        extra = queue(service, key, seeds=[7], rates=[1])
        complete(service)
        saved = save(service, *left, *right, *other, *extra)
        assert saved["n"] == saved["total"] == 11
    return root, saved


@pytest.fixture
def frozen(archive):
    """Each injected fault is confined to a disposable copy of the synthetic ledger."""
    root, summary = archive
    with (
        closing(store.connect(root.db, readonly=True)) as source,
        closing(sqlite3.connect(":memory:", isolation_level=None)) as db,
    ):
        db.row_factory = sqlite3.Row
        source.backup(db)
        yield db, summary["id"]


def document(db):
    return decode(db.execute("SELECT body FROM reports").fetchone()[0])


def reseal_fixture(db, doc):
    """Exercise semantic checks beyond the ordinary report, input and event hashes."""
    doc["input_sha256"] = digest(doc["inputs"])
    stamp = digest(doc)
    db.execute("UPDATE reports SET body=?,stamp=?", (encode(doc), stamp))
    db.execute("UPDATE events SET evidence=? WHERE kind='REPORT'", (stamp,))
    previous = ""
    for event in db.execute("SELECT * FROM events ORDER BY seq").fetchall():
        previous = digest([previous, *event[:-1]])
        db.execute("UPDATE events SET stamp=? WHERE seq=?", (previous, event["seq"]))
    store.verify_events(db)
    assert reports._load(db, doc["id"])[1] == doc


def test_direction_support_spread_and_ignored_rows_use_only_frozen_inputs(archive, frozen):
    root, summary = archive
    db, key = frozen
    doc = document(db)
    before = db.total_changes
    with (
        patch.object(records, "task_info", side_effect=AssertionError),
        patch.object(training, "source", side_effect=AssertionError),
        patch.object(training, "train", side_effect=AssertionError),
        patch.object(training, "verify", side_effect=AssertionError),
        patch.object(continuation, "runtime", side_effect=AssertionError),
    ):
        result = compare(db, key)
        inverse = compare(db, key, baseline=200, candidate=50)
        assert result == compare(db, key)
    assert db.total_changes == before and document(db) == doc
    assert result["format"] == "local-paired-1"
    assert result["report"] == key and result["project"] == summary["project"]
    assert result["source"] == training.source() and result["runtime"] == continuation.runtime()
    assert result["report_sha256"] == summary["sha256"]
    assert result["input_sha256"] == summary["input_sha256"]
    assert result["definitions"] == reports.DEFINITIONS
    assert result["direction"] == "candidate_minus_baseline"
    assert result["total"] == result["n"] == 4
    assert result["excluded"] == result["warnings"] == []
    assert [row["seed"] for row in result["pairs"]] == [0, 7, 12, 999999]
    tasks = doc["inputs"]["tasks"]
    assert result["ignored"] == [
        dict(task=row["id"], seed=row["seed"], epochs=row["epochs"], rate=row["rate"])
        for row in tasks
        if row["epochs"] != 2 or row["rate"] not in RATES
    ]
    assert len(result["ignored"]) == 3
    by_id = {row["id"]: row for row in tasks}
    for direct, reverse in zip(result["pairs"], inverse["pairs"], strict=True):
        assert direct["seed"] == reverse["seed"]
        assert direct["baseline"] == reverse["candidate"]
        assert direct["candidate"] == reverse["baseline"]
        for side in ("baseline", "candidate"):
            task = by_id[direct[side]["task"]]
            assert task["rate"] == result[side]
            assert task["seed"] == direct["seed"]
            assert direct[side]["point"] == doc["inputs"]["history"][task["id"]][-1]
        for name in analysis.MEASURES:
            a, b = direct["baseline"]["point"][name], direct["candidate"]["point"][name]
            assert direct["delta"][name] == b - a == -reverse["delta"][name]
    assert result["evidence"] != inverse["evidence"]
    assert set(result["metrics"]) == set(analysis.MEASURES)
    for name, value in result["metrics"].items():
        deltas = [row["delta"][name] for row in result["pairs"]]
        assert value["mean"] == statistics.fmean(deltas)
        assert value["stdev"] == statistics.stdev(deltas)
        assert inverse["metrics"][name]["mean"] == -value["mean"]
        assert inverse["metrics"][name]["stdev"] == value["stdev"]
    assert root.key(identity.OPERATOR) not in encode(result)
    assert b'"weights"' not in encode(result) and b'"history"' not in encode(result)
    assert len(encode(result)) < 32 * 1024


def test_single_seed_no_imputed_spread_and_ignored_epochs(frozen):
    db, key = frozen
    result = compare(db, key, epochs=1)
    assert result["n"] == result["total"] == 1 and len(result["ignored"]) == 9
    assert result["warnings"] == ["SINGLE_SEED"]
    for name, metric in result["metrics"].items():
        assert metric == dict(mean=result["pairs"][0]["delta"][name], stdev=None)


def test_unmatched_seeds_never_implied_from_planned_grid(tmp_path):
    root = store.initialize(tmp_path / "仅部分入选")
    with store.authority(root) as active:
        grid = queue(active, project(active), seeds=[0, 4, 11], rates=list(RATES))
        complete(active)
        left, right = grid[0], grid[3]
        summary = save(active, left, right)
        result = compare(active.db, summary["id"])
        assert result["total"] == result["missing"] == 2 and result["n"] == 0
        assert result["runtime"] == continuation.runtime()
        assert result["warnings"] == ["INCOMPLETE", "NO_PAIRS"]
        absent = dict(task=None, state=None, reason="ABSENT")
        assert result["excluded"] == [
            dict(
                seed=0,
                baseline=dict(task=left["id"], state="SUCCEEDED", reason=None),
                candidate=absent,
            ),
            dict(
                seed=4,
                candidate=dict(task=right["id"], state="SUCCEEDED", reason=None),
                baseline=absent,
            ),
        ]
        assert all(value == dict(mean=None, stdev=None) for value in result["metrics"].values())
        partial = save(active, left, right, grid[1])
        one = compare(active.db, partial["id"])
        assert one["total"] == 2 and one["n"] == one["missing"] == 1
        assert one["warnings"] == ["INCOMPLETE", "SINGLE_SEED"]
        for name, value in one["metrics"].items():
            assert value == dict(mean=one["pairs"][0]["delta"][name], stdev=None)


def test_failed_blocked_cancelled_and_interrupted_never_use_partial_measurements(tmp_path):
    root = store.initialize(tmp_path / "非成功的试验")
    with store.authority(root) as active:
        key = project(active)
        trials = queue(active, key, seeds=[0, 1, 2, 3], rates=list(RATES))
        first = worker.claim(active)
        assert worker.persist(active, first, *next(training.train(0, 50, 2)))
        active.shutdown(failed=True)
    with store.authority(root) as active:
        cancelled = trials[3]
        write(active, "cancel", task=cancelled["id"])
        (blocked,) = queue(active, key, seeds=[4], rates=[50], after=cancelled["id"])
        while row := worker.claim(active):
            if row["seed"] == 2 and row["rate"] == 50:
                assert worker.persist(active, row, *next(training.train(2, 50, 2)))
                worker.settle(active, row, "EXECUTOR_EXIT")
            else:
                worker.execute(active, row)
        summary = save(active, *trials, blocked)
        result = compare(active.db, summary["id"])
        assert result["total"] == 5 and result["n"] == 1 and result["missing"] == 4
        assert [p["seed"] for p in result["pairs"]] == [3]
        assert [
            (r["seed"], r["baseline"]["reason"], r["candidate"]["reason"])
            for r in result["excluded"]
        ] == [
            (0, "INTERRUPTED", None),
            (1, None, "CANCELLED"),
            (2, "FAILED", None),
            (4, "BLOCKED", "ABSENT"),
        ]
        assert b'"point"' not in encode(result["excluded"])
        assert result["warnings"] == ["INCOMPLETE", "SINGLE_SEED"]
        for name, cell in result["metrics"].items():
            assert cell == dict(mean=result["pairs"][0]["delta"][name], stdev=None)


def test_continuation_is_not_an_independent_original(tmp_path):
    root = store.initialize(tmp_path / "重复前缀")
    with store.authority(root) as active:
        key = project(active)
        (parent,) = queue(active, key, seeds=[4], rates=[50], epochs=1)
        complete(active)
        continued = child(active, parent, 2)
        (direct,) = queue(active, key, seeds=[4], rates=[200])
        complete(active)
        summary = save(active, parent, continued, direct)
        result = compare(active.db, summary["id"])
        assert result["n"] == 0 and result["missing"] == 1
        assert result["ignored"] == [dict(task=parent["id"], seed=4, rate=50, epochs=1)]
        assert result["excluded"] == [
            dict(
                seed=4,
                baseline=dict(task=continued["id"], state="SUCCEEDED", reason="CONTINUATION"),
                candidate=dict(task=direct["id"], state="SUCCEEDED", reason=None),
            )
        ]


@pytest.mark.parametrize("both", [False, True])
def test_legacy_runtime_is_explicitly_excluded_and_never_filled_from_current_host(frozen, both):
    db, key = frozen
    doc = document(db)
    for task in doc["inputs"]["tasks"]:
        if task["epochs"] == 2 and (task["rate"] == 50 or both):
            task["runtime"] = None
            doc["inputs"]["plans"][task["plan"]].pop("runtime", None)
    doc["warnings"].append("LEGACY_EVIDENCE")
    reseal_fixture(db, doc)
    result = compare(db, key)
    assert result["runtime"] == (None if both else continuation.runtime())
    assert result["n"] == 0 and result["total"] == result["missing"] == 4
    for row in result["excluded"]:
        assert row["baseline"]["reason"] == "RUNTIME_UNVERIFIED"
        assert row["candidate"]["reason"] == ("RUNTIME_UNVERIFIED" if both else None)


def test_two_known_runtimes_reject_only_selected_groups(frozen):
    db, key = frozen
    doc = document(db)
    for task in doc["inputs"]["tasks"]:
        if task["rate"] == 50 and task["epochs"] == 2:
            task["runtime"] = "7" * 64
            doc["inputs"]["plans"][task["plan"]]["runtime"] = task["runtime"]
    reseal_fixture(db, doc)
    with pytest.raises(Problem, match="PAIRED_RUNTIME_MISMATCH"):
        compare(db, key)
    assert compare(db, key, epochs=1)["n"] == 1


@pytest.mark.parametrize(
    "edit",
    [
        dict(report="x"),
        dict(epochs=True),
        dict(epochs=0),
        dict(epochs=201),
        dict(baseline=False),
        dict(baseline=0),
        dict(candidate=1001),
        dict(candidate=50),
        dict(candidate=200.0),
        dict(path="../"),
        dict(request="a" * 32),
        dict(tasks=[]),
    ],
)
def test_invalid_request_never_opens_report(frozen, edit):
    db, key = frozen
    with patch.object(reports, "_load", side_effect=AssertionError):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            compare(db, key, **edit)


def test_missing_group_or_report_and_operator_scope(frozen):
    db, key = frozen
    for edit in [dict(epochs=3), dict(epochs=1, candidate=1), dict(baseline=7)]:
        with pytest.raises(Problem, match="PAIRED_GROUP_MISSING"):
            compare(db, key, **edit)
    with pytest.raises(Problem, match="UNKNOWN_REPORT"):
        compare(db, identity.new_id())
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        paired.read(db, SCOPE, dict(report=key, baseline=50, candidate=200))
    for role in ("read", "prepare", "execute"):
        scope = records.Scope(identity.new_id(), role, identity.new_id())
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            paired.read(db, scope, request(key))
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            paired.read(db, scope, {})


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate_attempt",
        "duplicate_trial",
        "foreign_source",
        "wrong_epoch",
        "mixed_runtime",
        "continuation",
        "checkpoint",
        "history",
        "measure",
        "mean_support",
        "definitions",
        "plan",
        "malformed",
        "bound",
        "grid_type",
        "runtime_format",
        "warning",
        "reason",
    ],
)
def test_inconsistent_snapshot_even_if_outer_hashes_match(frozen, fault):
    db, key = frozen
    doc = document(db)
    inputs = doc["inputs"]
    rows = [t for t in inputs["tasks"] if t["rate"] == 50 and t["epochs"] == 2]
    task, other = rows[:2]
    plan = inputs["plans"][task["plan"]]
    if fault == "duplicate_attempt":
        task["attempt"] = other["attempt"]
    if fault == "duplicate_trial":
        task["seed"] = other["seed"]
    if fault == "foreign_source":
        task["source"] = "a" * 64
    if fault == "wrong_epoch":
        task["metrics"]["epoch"] = False
    if fault == "mixed_runtime":
        task["runtime"] = "c" * 64
    if fault == "continuation":
        task["continuation"] = {}
    if fault == "checkpoint":
        inputs["checkpoints"][task["id"]]["seed"] += 1
    if fault == "history":
        inputs["history"][task["id"]][0]["loss"] += 0.1
    if fault == "measure":
        points = inputs["history"][task["id"]]
        points[-1]["accuracy"] = 0.01
        task["history_sha256"] = digest(points)
    if fault == "mean_support":
        doc["comparison"]["groups"][0]["n"] += 1
    if fault == "definitions":
        doc["definitions"]["loss"] = "different quantity"
    if fault == "plan":
        plan["digest"] = "e" * 64
    if fault == "malformed":
        del task["runtime"]
    if fault == "bound":
        del inputs["history"][task["id"]]
    if fault == "grid_type":
        plan["seeds"][plan["seeds"].index(0)] = False
    if fault == "runtime_format":
        plan["runtime"] = "x" * 64
        for row in rows:
            row["runtime"] = plan["runtime"]
    if fault == "warning":
        doc["warnings"].append("LEGACY_EVIDENCE")
    if fault == "reason":
        task["reason"] = "EXECUTOR_EXIT"
    reseal_fixture(db, doc)
    with pytest.raises(Problem, match="REPORT_CHANGED"):
        compare(db, key)


@pytest.mark.parametrize("fault", ["body", "stamp", "event", "missing"])
def test_report_content_and_saved_event_are_mandatory(frozen, fault):
    db, key = frozen
    if fault == "body":
        db.execute("UPDATE reports SET body=?", (b"{}",))
    if fault == "stamp":
        db.execute("UPDATE reports SET stamp=?", ("a" * 64,))
    if fault == "event":
        db.execute("UPDATE events SET evidence=NULL WHERE kind='REPORT'")
    if fault == "missing":
        db.execute("DELETE FROM events WHERE kind='REPORT'")
    with pytest.raises(Problem, match="REPORT_CHANGED"):
        compare(db, key)


def test_ignores_changes_to_live_task_table_and_does_not_write(frozen):
    db, key = frozen
    expected = compare(db, key)
    db.execute("UPDATE tasks SET state='FAILED'")
    db.execute("UPDATE points SET body=?", (b"{}",))
    db.execute("PRAGMA query_only=ON")
    before = db.total_changes
    assert compare(db, key) == expected
    assert db.total_changes == before


def test_read_only_router_grants_and_restored_report_bytes(tmp_path):
    root = store.initialize(tmp_path / "原报告")
    with store.authority(root) as service:
        key = project(service)
        grid = queue(service, key, seeds=[1], rates=[1, 1000])
        complete(service)
        args = request(save(service, *grid)["id"], baseline=1, candidate=1000)
        initial = read(service, "report-export", report=args["report"])
        before = service.db.total_changes
        expected = read(service, "report-paired", **args)
        assert expected == paired.read(service.db, SCOPE, args)
        assert before == service.db.total_changes
        for role in ("read", "prepare", "execute"):
            grant = write(service, "grant", project=key, role=role, seconds=120)["grant"]
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                operations.handle(service, "report-paired", args, grant["id"])
        assert read(service, "report-export", report=args["report"]) == initial
    archive_path = tmp_path / "合成.lmb"
    pin = backup.export(root.home, archive_path)["sha256"]
    destination = tmp_path / "恢复"
    backup.restore(destination, archive_path, pin, dry_run=False)
    with store.authority(identity.load(destination)) as restored:
        assert read(restored, "report-paired", **args) == expected
        assert read(restored, "report-export", report=args["report"]) == initial
        for kind in ("json", "csv"):
            path = initial["directory"] + "/" + initial[kind]["file"]
            assert (root.home / path).read_bytes() == (destination / path).read_bytes()
