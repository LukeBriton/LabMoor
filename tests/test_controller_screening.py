"""Screen multiple rates on identical, independent final-epoch evidence."""

import statistics
from unittest.mock import patch

import pytest
from test_controller_decisions import approval, draft, project, queue, write
from test_controller_paired import document, reseal_fixture
from test_controller_reports import complete, read, save

from labmoor.controller import (
    backup,
    continuation,
    identity,
    operations,
    records,
    screening,
    store,
    training,
)
from labmoor.private import Problem, digest, encode


def inputs(report, **kwargs):
    return dict(dict(report=report, epochs=2, metric="val_loss", top=1), **kwargs)


def screen(service, report, **kwargs):
    before = service.db.total_changes
    result = read(service, "report-screen", **inputs(report, **kwargs))["screen"]
    assert service.db.total_changes == before
    assert result["evidence"] == digest({k: v for k, v in result.items() if k != "evidence"})
    assert result["n"] + result["missing"] == len(result["seeds"])
    assert (result["blocker"] is None) == (result["proposal"] is not None)
    return result


@pytest.fixture(scope="module")
def studies(tmp_path_factory):
    root = store.initialize(tmp_path_factory.mktemp("screen") / "多档 & 学习率")
    with store.authority(root) as live:
        key = project(live)
        tasks = queue(live, key, seeds=[9, 7, 0, 1], rates=[200, 35, 75])
        (other,) = queue(live, key, seeds=[8], rates=[35], epochs=1)
        write(live, "cancel", task=tasks[-1]["id"])
        complete(live)
        report = save(live, *tasks[1:], other)
        # Seed 9 lost one entry, seed 1 has one cancelled task.
        yield live, report


@pytest.mark.parametrize("metric", screening.METRICS)
def test_three_rates_common_support_order_and_provenance(studies, metric):
    service, report = studies
    key = report["id"]
    result = screen(service, key, metric=metric, top=2, seeds=[42, 5])
    assert result["n"] == 2 and result["missing"] == 2
    assert result["seeds"] == [0, 1, 7, 9] and result["used_seeds"] == [0, 7]
    assert result["report_sha256"] == report["sha256"]
    assert result["input_sha256"] == report["input_sha256"]
    assert result["format"] in read(service, "health")["features"]
    assert result["runtime"] == continuation.runtime()
    assert result["source"] == training.source()
    assert result["ignored"] == 1
    assert {"INCOMPLETE", "SELECTION_BIAS", "IGNORED_EPOCHS"} <= set(result["warnings"])
    groups = result["groups"]
    assert len(groups) == 3
    source = {t["id"]: t for t in read(service, "report", report=key)["tasks"]}
    reasons = []
    for group in groups:
        values = []
        for point in group["values"]:
            if point["reason"]:
                assert point["value"] is None
                reasons.append((point["seed"], point["reason"]))
                continue
            task = source[point["task"]]
            assert task["rate"] == group["rate"] and task["seed"] == point["seed"]
            assert point["value"] == task["metrics"][metric]
            if task["seed"] in (0, 7):
                values.append(point["value"])
        assert group["mean"] == statistics.fmean(values)
        assert group["stdev"] == statistics.stdev(values)
    assert sorted(reasons) == [(1, "CANCELLED"), (9, "ABSENT")]
    assert result["direction"] == ("minimize" if metric == "val_loss" else "maximize")
    means = [g["mean"] for g in groups]
    assert means == sorted(means, reverse=metric != "val_loss")
    assert result["proposal"] == dict(
        project=report["project"],
        seeds=[42, 5],
        rates=[g["rate"] for g in groups if g["rank"] <= 2],
        epochs=2,
        priority=5,
    )
    assert result["replication_seeds"] == [42, 5]
    assert b"weights" not in encode(result) and b"history" not in encode(result)
    assert result == screen(service, key, metric=metric, top=2, seeds=[42, 5])


def test_blocked_suggestions_and_no_cherry_picking(studies):
    service, report = studies
    key = report["id"]
    assert screen(service, key)["blocker"] == "SCREEN_NEW_SEEDS"
    for seed in [0, 1, 7, 8, 9]:
        assert screen(service, key, seeds=[seed])["blocker"] == "SCREEN_REUSED"
    assert screen(service, key, seeds=list(range(30, 36)), top=3)["blocker"] == "SCREEN_GRID"
    only = screen(service, key, epochs=1, seeds=[12])
    assert only["blocker"] == "SCREEN_GROUPS"
    assert only["n"] == 1 and only["groups"][0]["stdev"] is None
    assert only["groups"][0]["rank"] is None
    none = screen(service, key, epochs=3, seeds=[12])
    assert none["blocker"] == "SCREEN_GROUPS" and not none["groups"]
    with patch.object(continuation, "runtime", return_value="a" * 64):
        legacy = screen(service, key, seeds=[12])
        assert legacy["blocker"] == "SCREEN_RUNTIME"
        assert legacy["n"] == 2 and legacy["groups"][0]["rank"] == 1
    with patch.object(training, "source", return_value="b" * 64):
        assert screen(service, key, seeds=[12])["blocker"] == "SCREEN_RUNTIME"


@pytest.mark.parametrize("reverse", [False, True])
def test_competition_ranking_keeps_tied_cutoff_without_padding(reverse):
    groups = [dict(rate=i, mean=v) for i, v in enumerate([1, 3, 2, 2, 2], 1)]
    rates = screening._rank(groups, 3, "maximize" if reverse else "minimize")
    assert rates == [2 if reverse else 1, 3, 4, 5]
    assert [row["rank"] for row in groups] == [1, 2, 2, 2, 5]


@pytest.mark.parametrize(
    "changes",
    [
        {"epochs": True},
        {"top": False},
        {"top": 5},
        {"top": 0},
        {"epochs": 201},
        {"metric": "loss"},
        {"metric": []},
        {"request": "0" * 32},
        {"rates": [50]},
        {"seeds": [False]},
        {"seeds": [0, 0]},
        {"seeds": [-1]},
        {"seeds": [1000000]},
        {"seeds": []},
        {"seeds": None},
        {"seeds": list(range(9))},
        {"seeds": [{}]},
    ],
)
def test_strict_contract(studies, changes):
    service, report = studies
    with pytest.raises(Problem, match="INVALID_GRID" if "seeds" in changes else "INVALID_REQUEST"):
        screen(service, report["id"], **changes)


def test_one_common_seed_cannot_justify_a_replication(tmp_path):
    root = store.initialize(tmp_path / "不足")
    with store.authority(root) as service:
        a, b, c, d = queue(service, project(service), seeds=[2, 3], rates=[1, 2])
        complete(service)
        for chosen, n in [([a, b, d], 1), ([a, d], 0)]:
            report = save(service, *chosen)
            data = screen(service, report["id"], seeds=[9])
            assert data["n"] == n
            assert data["blocker"] == "SCREEN_SEEDS"
            assert all(g["rank"] is None and not g["selected"] for g in data["groups"])
            assert all(g["stdev"] is None for g in data["groups"])
            assert all((g["mean"] is None) == (n == 0) for g in data["groups"])


def test_preview_then_independent_draft_replay_and_stopped_restore(tmp_path):
    root = store.initialize(tmp_path / "复验")
    with store.authority(root) as service:
        key = project(service)
        grid = queue(service, key, seeds=[0, 11], rates=[300, 250])
        complete(service)
        report = save(service, *grid)
        result = screen(service, report["id"], seeds=[13, 12])
        request = identity.new_id()
        params = dict(result["proposal"], request=request)
        plan = operations.handle(service, "draft", params)["plan"]
        assert plan["state"] == "DRAFT" and plan["expires"] is None
        assert plan["seeds"] == [13, 12] and plan["after"] is None
        assert operations.handle(service, "draft", params)["plan"] == plan
        with pytest.raises(Problem):
            write(service, "enqueue", **approval(plan))
        assert len(read(service, "tasks")["items"]) == 4
        other = draft(service, key)
        write(service, "approve", **approval(other))
        for role in ["read", "prepare", "execute", "submit", "report"]:
            extra = {}
            if role == "submit":
                extra = approval(other)
            if role == "report":
                extra = dict(report=report["id"], digest=report["sha256"])
            grant = write(service, "grant", project=key, role=role, seconds=120, **extra)["grant"]
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                operations.handle(service, "report-screen", inputs(report["id"]), grant["id"])
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            screening.read(service.db, records.Scope("outsider"), inputs(report["id"]))
    path = tmp_path / "data.lmb"
    stamp = backup.export(root.home, path)["sha256"]
    dest = tmp_path / "升级"
    backup.restore(dest, path, stamp, dry_run=False)
    with store.authority(identity.load(dest)) as service:
        assert result == screen(service, report["id"], seeds=[13, 12])


def test_snapshot_semantics_mixed_runtime_and_live_drift(tmp_path):
    root = store.initialize(tmp_path / "漂移")
    with store.authority(root) as service:
        key = project(service)
        left = queue(service, key, seeds=[1, 2], rates=[50])
        right = queue(service, key, seeds=[1, 2], rates=[100])
        complete(service)
        report = save(service, *left, *right)
        db = service.db
        expected = screen(service, report["id"], seeds=[4])
        db.execute("UPDATE tasks SET state='FAILED'")
        assert screen(service, report["id"], seeds=[4]) == expected
        doc = document(db)
        for task in doc["inputs"]["tasks"]:
            if task["rate"] == 50:
                task["runtime"] = doc["inputs"]["plans"][task["plan"]]["runtime"] = "f" * 64
        reseal_fixture(db, doc)
        with pytest.raises(Problem, match="PAIRED_RUNTIME_MISMATCH"):
            screen(service, report["id"])
        doc["inputs"]["tasks"][0]["metrics"]["val_loss"] = 22.0
        reseal_fixture(db, doc)
        with pytest.raises(Problem, match="REPORT_CHANGED"):
            screen(service, report["id"])
