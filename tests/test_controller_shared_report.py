"""One local report, no live task data or identifiers in shared statistical views."""

import sqlite3
from contextlib import closing
from unittest.mock import patch

import pytest
from test_controller_decisions import project, queue, write
from test_controller_paired import document, reseal_fixture
from test_controller_reports import child, save

from labmoor.controller import (
    identity,
    operations,
    paired,
    records,
    reports,
    shared_report,
    store,
    training,
    worker,
)
from labmoor.private import Problem, digest, encode

SELECT = dict(epochs=2, baseline=50, candidate=200)
MEASURES = {"loss", "val_loss", "accuracy", "f1", "uar"}
POINT = {"epoch", "lr", "samples", *MEASURES}


def finish(service):
    while row := worker.claim(service):
        if "continuation" in row:
            worker.execute(service, row)
            continue
        for point, frame in training.train(row["seed"], row["rate"], row["epochs"]):
            if not worker.persist(service, row, point, frame):
                break


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    root = store.initialize(tmp_path_factory.mktemp("shared") / "独立报告")
    with store.authority(root) as service:
        key = project(service, "不可见的项目名")
        grid = queue(service, key, seeds=[0, 1, 2, 3, 4, 999999], rates=[50, 200])
        first = worker.claim(service)
        assert worker.persist(
            service, first, *next(training.train(first["seed"], first["rate"], 2))
        )
        worker.settle(service, first, "EXECUTOR_EXIT")
        write(service, "cancel", task=grid[-1]["id"])
        (parent,) = queue(service, key, seeds=[9], rates=[50], epochs=21)
        finish(service)
        continued = child(service, parent, 22)
        other = queue(service, key, seeds=[9, 11], rates=[200], epochs=22)
        finish(service)
        saved = save(service, *reversed(grid), *other, continued, parent)
        assert (saved["total"], saved["n"], saved["missing"]) == (16, 14, 2)
    return root, saved


@pytest.fixture
def frozen(archive):
    root, saved = archive
    with (
        closing(store.connect(root.db, readonly=True)) as source,
        closing(sqlite3.connect(":memory:", isolation_level=None)) as db,
    ):
        db.row_factory = sqlite3.Row
        source.backup(db)
        yield db, saved["project"], dict(report=saved["id"], sha256=saved["sha256"])


def test_all_sixteen_ordinals_points_and_groups_match_operator(frozen):
    db, _, binding = frozen
    details = reports.read(db, records.Scope(), "report", dict(report=binding["report"]))
    tasks = details["tasks"]
    before = db.total_changes
    summary = shared_report.read(*frozen, "shared-summary", {})
    assert summary == dict(
        report_sha256=binding["sha256"],
        created=details["report"]["created"],
        total=16,
        n=14,
        missing=2,
        warnings=["INCOMPLETE", "SINGLE_SEED", "DIFFERENT_EPOCHS", "UNPAIRED_SEEDS"],
        samples=[
            dict(sample=i, **{k: row[k] for k in "seed rate epochs state epoch metrics".split()})
            for i, row in enumerate(tasks, 1)
        ],
        groups=details["comparison"]["groups"],
    )
    assert [t["id"] for t in tasks] == sorted(t["id"] for t in tasks)
    for group in summary["groups"]:
        assert set(group) == {"rate", "epochs", "seeds", "used_seeds", "n", "missing", "metrics"}
        assert group["metrics"].keys() == MEASURES
        assert all(set(cell) == {"mean", "stdev"} for cell in group["metrics"].values())
    history = {}
    for sample, task in enumerate(tasks, 1):
        points = []
        args = dict(sample=sample)
        while True:
            view = shared_report.read(*frozen, "shared-series", args)
            direct = reports.read(
                db,
                records.Scope(),
                "report-series",
                dict(report=binding["report"], task=task["id"], after=len(points)),
            )
            assert view == dict(
                report_sha256=binding["sha256"],
                sample=sample,
                points=direct["points"],
                next=direct["next"],
            )
            assert len(view["points"]) <= 20 and all(set(p) == POINT for p in view["points"])
            points.extend(view["points"])
            if view["next"] is None:
                break
            assert view["next"] == len(points)
            args.update(after=len(points), limit=20)
        assert len(points) == task["epoch"]
        assert (points[-1] if points else None) == task["metrics"]
        assert not shared_report.read(*frozen, "shared-series", dict(args, after=len(points)))[
            "points"
        ]
        history[task["id"]] = points
    continued = next(t for t in tasks if t["continuation"])
    prefix = history[continued["continuation"]["task"]]
    assert len(prefix) == 21 and history[continued["id"]][:21] == prefix
    assert db.total_changes == before


@pytest.mark.parametrize("epochs", [2, 22])
def test_paired_values_and_exclusions_have_no_task_references(frozen, epochs):
    db, _, binding = frozen
    selectors = dict(SELECT, epochs=epochs)
    direct = paired.read(db, records.Scope(), dict(selectors, report=binding["report"]))["paired"]
    result = shared_report.read(*frozen, "shared-paired", selectors)
    assert result == dict(
        report_sha256=binding["sha256"],
        direction="candidate_minus_baseline",
        total=direct["total"],
        n=direct["n"],
        missing=direct["missing"],
        metrics=direct["metrics"],
        warnings=direct["warnings"],
        pairs=[dict(seed=p["seed"], delta=p["delta"]) for p in direct["pairs"]],
        excluded=[
            dict(
                seed=p["seed"], baseline=p["baseline"]["reason"], candidate=p["candidate"]["reason"]
            )
            for p in direct["excluded"]
        ],
        ignored=len(direct["ignored"]),
        **selectors,
    )
    assert result["metrics"].keys() == MEASURES
    if epochs == 2:
        assert result["n"] == 4 and result["missing"] == 2 and result["ignored"] == 4
        assert all(p["delta"].keys() == MEASURES for p in result["pairs"])
        assert all(m["stdev"] is not None for m in result["metrics"].values())
        assert result["excluded"] == [
            dict(seed=0, baseline="FAILED", candidate=None),
            dict(seed=999999, baseline=None, candidate="CANCELLED"),
        ]
    else:
        assert result["n"] == 0 and result["missing"] == 2 and result["ignored"] == 13
        assert result["warnings"] == ["INCOMPLETE", "NO_PAIRS"]
        assert all(m == dict(mean=None, stdev=None) for m in result["metrics"].values())
        assert result["excluded"] == [
            dict(seed=9, baseline="CONTINUATION", candidate=None),
            dict(seed=11, baseline="ABSENT", candidate=None),
        ]


def test_only_report_and_its_seal_are_read_once_per_operation(frozen):
    db, _, binding = frozen
    before = db.total_changes
    tables = set()

    def record_reads(action, table, column, database, trigger):
        if action == sqlite3.SQLITE_READ:
            tables.add(table)
        return sqlite3.SQLITE_OK

    db.set_authorizer(record_reads)
    with patch.object(reports, "_load", wraps=reports._load) as load:
        shared_report.validate(*frozen)
        shared_report.read(*frozen, "shared-summary", {})
        shared_report.read(*frozen, "shared-series", dict(sample=1, limit=1))
        shared_report.read(*frozen, "shared-paired", SELECT)
        assert load.call_count == 4
        assert all(call.args == (db, binding["report"]) for call in load.call_args_list)
    assert tables == {"reports", "events"} and db.total_changes == before


def test_only_recomputed_statistics_and_reviewed_fields_leave_the_snapshot(frozen):
    db, _, binding = frozen
    original = shared_report.read(*frozen, "shared-summary", {})
    doc = document(db)
    doc["comparison"]["groups"][0]["metrics"] = dict(loss=dict(mean="private note"))
    for task in doc["inputs"]["tasks"]:
        task["extra"] = "private note"
        if task["epochs"] == 2:
            task["runtime"] = None
            doc["inputs"]["plans"][task["plan"]].pop("runtime", None)
    doc["warnings"].append("LEGACY_EVIDENCE")
    reseal_fixture(db, doc)
    binding["sha256"] = digest(doc)
    summary = shared_report.read(*frozen, "shared-summary", {})
    assert summary["groups"] == original["groups"]
    assert summary["warnings"] == [*original["warnings"], "LEGACY_EVIDENCE"]
    result = shared_report.read(*frozen, "shared-paired", SELECT)
    assert result["n"] == 0 and result["excluded"][1]["baseline"] == "RUNTIME_UNVERIFIED"
    assert b"private note" not in encode([summary, result])


@pytest.mark.parametrize(
    "action,args",
    [
        ("shared-summary", {"project": "1" * 32}),
        ("shared-summary", {"report": "1" * 32}),
        ("shared-summary", []),
        ("shared-series", {}),
        ("shared-series", dict(sample=True)),
        ("shared-series", dict(sample=0)),
        ("shared-series", dict(sample=17)),
        ("shared-series", dict(sample=1, task="1" * 32)),
        ("shared-series", dict(sample=1, after=23)),
        ("shared-series", dict(sample=1, after=False)),
        ("shared-series", dict(sample=1, after=-1)),
        ("shared-series", dict(sample=1, limit=0)),
        ("shared-series", dict(sample=1, limit=21)),
        ("shared-series", dict(sample=1, limit=1.0)),
        ("shared-paired", dict(SELECT, report="1" * 32)),
        ("shared-paired", dict(SELECT, candidate=50)),
        ("shared-paired", dict(SELECT, epochs=True)),
        ("shared-paired", dict(SELECT, baseline=0)),
        ("shared-paired", dict(SELECT, path="other")),
    ],
)
def test_invalid_requests(frozen, action, args):
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        shared_report.read(*frozen, action, args)


@pytest.mark.parametrize("fault", ["deleted", "seal", "body", "extra_field", "state", "warning"])
def test_missing_and_corrupt_evidence_block_issuer_and_all_projections(frozen, fault):
    db, _, binding = frozen
    code = "REPORT_CHANGED"
    if fault == "deleted":
        db.execute("DELETE FROM reports")
        code = "UNKNOWN_REPORT"
    elif fault == "seal":
        db.execute("DELETE FROM events WHERE kind='REPORT'")
    elif fault == "body":
        db.execute("UPDATE reports SET body=?", (b"{}",))
    else:
        doc = document(db)
        task = next(t for t in doc["inputs"]["tasks"] if t["epoch"] > 1)
        if fault == "extra_field":
            points = doc["inputs"]["history"][task["id"]]
            points[0]["extra"] = "private"
            task["history_sha256"] = digest(points)
        elif fault == "state":
            task["state"] = "private"
        else:
            doc["warnings"].append("private")
        reseal_fixture(db, doc)
        binding["sha256"] = digest(doc)
    assert_rejected(frozen, code)


def assert_rejected(bound, code):
    with pytest.raises(Problem, match=code):
        shared_report.validate(*bound)
    for action, args in (
        ("shared-summary", {}),
        ("shared-series", dict(sample=1)),
        ("shared-paired", SELECT),
    ):
        with pytest.raises(Problem, match=code):
            shared_report.read(*bound, action, args)


def test_exact_project_and_snapshot_and_private_operator_endpoints(frozen):
    db, key, binding = frozen
    assert_rejected((db, identity.new_id(), binding), "PERMISSION_DENIED")
    assert_rejected((db, key, dict(binding, sha256="0" * 64)), "REPORT_CHANGED")
    for bad in [
        None,
        {},
        dict(binding, extra=1),
        dict(binding, sha256=True),
        dict(binding, report=3),
    ]:
        assert_rejected((db, key, bad), "INVALID_REQUEST")
    with pytest.raises(Problem, match="UNSUPPORTED_OPERATION"):
        shared_report.read(*frozen, "report", {})
    with pytest.raises(Problem, match="PAIRED_GROUP_MISSING"):
        shared_report.read(*frozen, "shared-paired", dict(SELECT, baseline=1))
    scope = records.Scope(identity.new_id(), "report", key, snapshot=binding)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        paired.read(db, scope, dict(SELECT, report=binding["report"]))
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        reports.read(db, scope, "report", dict(report=binding["report"]))


def test_grant_resolves_only_its_frozen_selection_across_other_report_saves(tmp_path):
    root = store.initialize(tmp_path / "项目内选择")
    with store.authority(root) as service:
        key = project(service)
        grid = queue(service, key, seeds=[1, 2], rates=[50, 200])
        finish(service)
        saved = save(service, *grid[:2])
        args = dict(project=key, role="report", report=saved["id"], digest=saved["sha256"])
        grant = write(service, "grant", seconds=90, **args)["grant"]
        actor = grant["id"]
        first = operations.handle(service, "shared-summary", {}, actor)
        assert first["total"] == 2 and first["report_sha256"] == saved["sha256"]
        other = save(service, *grid)
        assert operations.handle(service, "shared-summary", {}, actor) == first
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            operations.handle(service, "shared-summary", dict(report=other["id"]), actor)
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            operations.handle(service, "shared-series", dict(sample=3), actor)
        view = operations.handle(service, "shared-paired", SELECT, actor)
        assert view["total"] == view["n"] == 1 and view["warnings"] == ["SINGLE_SEED"]
        assert all(cell["stdev"] is None for cell in view["metrics"].values())
