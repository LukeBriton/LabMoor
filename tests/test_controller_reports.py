"""Real isolated CPU tasks, immutable reports, operator-only paging and fixed exports."""

import csv
import hashlib
import os
from unittest.mock import patch

import pytest
from test_controller_decisions import project, queue, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service

from labmoor.controller import (
    analysis,
    identity,
    operations,
    records,
    reports,
    store,
    training,
    worker,
)
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest, encode


def complete(service):
    while task := worker.claim(service):
        worker.execute(service, task)


def save(service, *tasks):
    return write(service, "report-save", tasks=[t["id"] for t in tasks])["report"]


def read(service, action, **args):
    return operations.handle(service, action, args)


def finished(service, **options):
    task = queue(service, project(service), **options)[0]
    complete(service)
    return task


def test_terminal_report_all_inputs_and_recovery_without_training(service, root):
    key = project(service)
    tasks = queue(service, key, seeds=[11, 15], rates=[25, 50], epochs=4)
    partial = worker.claim(service)
    stream = training.train(partial["seed"], partial["rate"], 4)
    assert worker.persist(service, partial, *next(stream))
    write(service, "cancel", task=partial["id"])
    with pytest.raises(Problem, match="REPORT_REQUIRES_TERMINAL"):
        save(service, *tasks)
    assert not worker.persist(service, partial, *next(stream))
    worker.settle(service, partial)
    complete(service)
    selected = [task["id"] for task in tasks]
    comparison = read(service, "compare", tasks=selected)["report"]
    args = dict(request=identity.new_id(), tasks=selected)
    result = operations.handle(service, "report-save", args)
    summary = result["report"]
    report = summary["id"]
    assert summary["format"] == "local-report-1" and summary["project"] == key
    assert summary["total"] == 4 and summary["n"] == 3 and summary["missing"] == 1
    assert summary["rows"] == 13 and "INCOMPLETE" in summary["warnings"]
    codec.timestamp(summary["created"])
    codec.sha(summary["sha256"])
    assert operations.handle(service, "report-save", args) == result
    with pytest.raises(Problem, match="REQUEST_CONFLICT"):
        operations.handle(service, "report-save", dict(args, tasks=selected[::-1]))
    assert save(service, *reversed(tasks)) == summary
    assert read(service, "reports") == dict(items=[summary], next=None)
    assert not (root.home / "reports").exists()
    details = read(service, "report", report=report)
    assert details["comparison"] == comparison
    assert set(details["definitions"]) == {"epoch", "lr", "samples", *analysis.MEASURES}
    assert [item["id"] for item in details["tasks"]] == sorted(selected)
    for frozen in details["tasks"]:
        current = read(service, "task", task=frozen["id"])
        assert frozen["run"] == current["task"]["run"]
        assert frozen["attempt"] == current["task"]["attempt"]
        assert frozen["source"] == training.source()
        codec.sha(frozen["runtime"])
        assert frozen["checkpoint"] == current["checkpoint"]
        assert frozen["history_sha256"] == digest(current["points"])
        assert frozen["continuation"] is None
    with (
        patch.object(training, "train", side_effect=AssertionError),
        patch.object(records, "task_info", side_effect=AssertionError),
        patch.object(analysis, "compare", side_effect=AssertionError),
    ):
        before = service.db.total_changes
        exported = read(service, "report-export", report=report)
        assert read(service, "report-export", report=report) == exported
        reports.verify(service.db)
        assert read(service, "report", report=report) == details
        assert service.db.total_changes == before
    assert exported["directory"] == "reports/" + summary["sha256"]
    folder = root.home / exported["directory"]
    raw = (folder / "report.json").read_bytes()
    table = (folder / "measurements.csv").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == exported["json"]["sha256"] == summary["sha256"]
    assert hashlib.sha256(table).hexdigest() == exported["csv"]["sha256"] == summary["csv_sha256"]
    doc = decode(raw)
    assert raw == encode(doc) and doc["csv"]["bytes"] == len(table)
    assert doc["input_sha256"] == summary["input_sha256"] == digest(doc["inputs"])
    assert doc["writer"]["build"] == identity.build() and doc["target"] == "local-cpu"
    assert doc["inputs"]["tasks"] == details["tasks"]
    assert root.key(identity.OPERATOR) not in raw + table
    assert str(root.home).encode() not in raw + table
    assert b"credentials" not in raw and b'"actor"' not in raw
    rows = list(csv.DictReader(table.decode("ascii").splitlines()))
    assert len(rows) == 13 and table.count(b"\r\n") == 14
    for task in details["tasks"]:
        assert doc["inputs"]["plans"][task["plan"]]["digest"] == task["plan_sha256"]
        frame = doc["inputs"]["checkpoints"][task["id"]]
        assert digest(frame) == task["checkpoint"]
        assert training.verify(frame, task["seed"], task["rate"]) == task["epoch"]
        history = doc["inputs"]["history"][task["id"]]
        series = [r for r in rows if r["task"] == task["id"]]
        for row, point in zip(series, history, strict=True):
            assert row["attempt"] == task["attempt"] and row["run"] == task["run"]
            assert {k: float(row[k]) for k in point} == point


def test_identical_report_after_restarting_controller_and_creating_more_tasks(root):
    with store.authority(root) as active:
        task = finished(active)
        saved = save(active, task)
        frozen = read(active, "report", report=saved["id"])
    with store.authority(root) as active:
        queue(active, task["project"], seeds=[17])
        complete(active)
        assert read(active, "report", report=saved["id"]) == frozen
        assert save(active, task) == saved
        assert read(active, "reports")["items"] == [saved]


def test_snapshot_does_not_import_mutations_of_task_or_series(service):
    task = finished(service, epochs=3)
    report = save(service, task)["id"]
    args = dict(report=report, task=task["id"])
    page = read(service, "report-series", **args)
    service.db.execute("UPDATE points SET body=? WHERE epoch=1", (b"{}",))
    assert read(service, "report-series", **args) == page
    with pytest.raises(Problem):
        save(service, task)
    assert read(service, "report-series", **args) == page


def test_repeat_save_cannot_create_an_alternate_record_of_the_same_tasks(service):
    task = finished(service)
    saved = save(service, task)
    service.db.execute("UPDATE tasks SET updated='2099-01-01T00:00:00+00:00'")
    with pytest.raises(Problem, match="REPORT_CHANGED|TASK_CHANGED"):
        save(service, task)
    assert read(service, "reports")["items"] == [saved]


def test_delegated_draft_does_not_put_grant_or_credentials_in_reports(service, root):
    key = project(service)
    role = write(service, "grant", project=key, role="prepare", seconds=120)["grant"]["id"]
    plan = write(service, "draft", actor=role, project=key, seeds=[7], rates=[25], epochs=2)["plan"]
    assert plan["actor"] == role
    approval = dict(plan=plan["id"], digest=plan["digest"])
    write(service, "approve", **approval)
    task = write(service, "enqueue", **approval)["tasks"][0]
    complete(service)
    saved = save(service, task)
    output = read(service, "report-export", report=saved["id"])
    folder = root.home / output["directory"]
    for path in folder.iterdir():
        raw = path.read_bytes()
        assert role.encode() not in raw and root.key(role) not in raw
    doc = decode((folder / "report.json").read_bytes())
    assert doc["inputs"]["tasks"][0]["plan_sha256"] == plan["digest"]


def test_damaged_report_stops_startup_without_rewriting_it(root):
    with store.authority(root) as service:
        save(service, finished(service))
        service.db.execute("UPDATE reports SET body=?", (b"changed",))
    original = root.db.read_bytes()
    with pytest.raises(Problem, match="REPORT_CHANGED"), store.authority(root):
        pytest.fail("damaged report admitted")
    assert root.db.read_bytes() == original


def test_no_progress_keeps_missing_trial_and_exports_header_only(service, root):
    task = queue(service, project(service))[0]
    write(service, "cancel", task=task["id"])
    summary = save(service, task)
    key = summary["id"]
    details = read(service, "report", report=key)
    assert details["tasks"][0]["checkpoint"] is None
    assert summary["missing"] == 1 and summary["rows"] == summary["n"] == 0
    assert details["comparison"]["groups"][0]["metrics"]["accuracy"]["mean"] is None
    page = read(service, "report-series", report=key, task=task["id"])
    assert page["points"] == [] and page["next"] is None
    exported = read(service, "report-export", report=key)
    data = (root.home / exported["directory"] / "measurements.csv").read_bytes()
    assert data.startswith(b"task,run,attempt,") and len(data.splitlines()) == 1


def test_filter_before_paging_and_exact_epoch_boundaries(service):
    key = project(service)
    other = project(service, "另一个")
    a, b, c = queue(service, key, seeds=[7, 8, 9], epochs=5)
    unrelated = queue(service, other)[0]
    complete(service)
    first = save(service, a)
    save(service, unrelated)
    second = save(service, b)
    top = read(service, "reports", project=key, limit=1)
    assert top["items"] == [second]
    save(service, c)
    rest = read(service, "reports", project=key, limit=1, before=top["next"])
    assert rest == dict(items=[first], next=None)
    args = dict(report=first["id"], task=a["id"], limit=2)
    result = []
    for offset in [0, 2, 4]:
        page = read(service, "report-series", **args, after=offset)
        assert page["next"] == (offset + 2 if offset < 4 else None)
        assert page["report"] == first["id"] and page["task"] == a["id"]
        result.extend(page["points"])
    assert [p["epoch"] for p in result] == [1, 2, 3, 4, 5]
    assert read(service, "report-series", **args, after=5)["points"] == []
    with pytest.raises(Problem, match="UNKNOWN_TASK"):
        read(service, "report-series", **dict(args, task=b["id"]))
    for change in (dict(after=-1), dict(after=6), dict(limit=True), dict(limit=0), dict(limit=51)):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            read(service, "report-series", **dict(args, **change))
    for change in (dict(before=False), dict(limit=51), dict(project=42)):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            read(service, "reports", **change)


def test_bounded_selection_and_consistent_terminal_trials(service):
    key = project(service)
    grid = queue(service, key, seeds=list(range(8)), rates=[25, 50], epochs=1)
    duplicate = queue(service, key, seeds=[0], rates=[25], epochs=1)[0]
    other = queue(service, project(service, "另一个"))[0]
    with pytest.raises(Problem, match="REPORT_REQUIRES_TERMINAL"):
        save(service, grid[0])
    complete(service)
    for tasks, issue in (
        ([], "INVALID_REQUEST"),
        (grid + [duplicate], "INVALID_REQUEST"),
        ([grid[0], grid[0]], "DUPLICATE_TASK"),
        ([grid[0], duplicate], "DUPLICATE_TRIAL"),
        ([grid[0], other], "DIFFERENT_PROJECT"),
    ):
        with pytest.raises(Problem, match=issue):
            save(service, *tasks)
    assert read(service, "reports")["items"] == []
    summary = save(service, *grid)
    assert summary["total"] == summary["n"] == 16 and not summary["missing"]
    assert len(encode(read(service, "report", report=summary["id"]))) < 120 * 1024


def test_only_operator_may_read_save_or_export_no_paths(service, root):
    task = finished(service)
    key = save(service, task)["id"]
    grant = write(service, "grant", project=task["project"], role="execute", seconds=60)["grant"]
    foreign = records.Scope(grant["id"], "execute", task["project"])
    for action, args in (
        ("report-save", dict(tasks=[task["id"]], request=identity.new_id())),
        ("reports", dict(project=task["project"])),
        ("report", dict(report=key)),
        ("report-series", dict(report=key, task=task["id"])),
        ("report-export", dict(report=key)),
    ):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            operations.handle(service, action, args, grant["id"])
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            operations.handle(service, action, dict(args, directory="../"))
    for call in (
        lambda: reports.read(service.db, foreign, "reports", {}),
        lambda: reports.export(service.db, root, foreign, dict(report=key)),
        lambda: reports.save(service.db, foreign, dict(tasks=[task["id"]])),
    ):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            call()
    for invalid in ("", "../../outside", "a" * 64, None, [], True):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            read(service, "report-export", report=invalid)
    assert not (root.home / "reports").exists()


def child(service, parent, epochs):
    plan = write(service, "continuation", task=parent["id"], epochs=epochs)["plan"]
    args = dict(plan=plan["id"], digest=plan["digest"])
    write(service, "approve", **args)
    return write(service, "enqueue", **args)["tasks"][0]


def test_inherited_prefix_matches_exact_original_attempt_and_measurements(service):
    parent = finished(service, epochs=2)
    parent_report = save(service, parent)
    continued = child(service, parent, 5)
    complete(service)
    never_claimed = child(service, continued, 6)
    write(service, "cancel", task=never_claimed["id"])
    key = save(service, parent, continued, never_claimed)["id"]
    details = read(service, "report", report=key)
    items = {row["id"]: row for row in details["tasks"]}
    old, new = items[parent["id"]], items[continued["id"]]
    assert old["run"] != new["run"] and old["attempt"] != new["attempt"]
    assert new["continuation"] == dict(
        task=old["id"],
        run=old["run"],
        attempt=old["attempt"],
        plan=old["plan_sha256"],
        epoch=2,
        checkpoint=old["checkpoint"],
        series=old["history_sha256"],
    )
    prior = read(service, "report-series", report=parent_report["id"], task=parent["id"])
    prefix = read(service, "report-series", report=key, task=new["id"], limit=2)
    suffix = read(service, "report-series", report=key, task=new["id"], after=prefix["next"])
    assert prefix["next"] == 2 and prefix["points"] == prior["points"]
    assert prefix["points"] + suffix["points"] == [
        point for point, _ in training.train(parent["seed"], parent["rate"], 5)
    ]
    assert items[never_claimed["id"]]["continuation"]["epoch"] == 5
    assert items[never_claimed["id"]]["epoch"] == 0
    assert details["report"]["rows"] == 7 and details["report"]["missing"] == 1
    assert save(service, parent) == parent_report
    # A new save still checks that the parent and its entire prefix can be verified.
    service.db.execute("UPDATE points SET body=? WHERE task=? AND epoch=1", (b"{}", parent["id"]))
    with pytest.raises(Problem):
        save(service, continued)
    assert read(service, "report", report=key) == details


@pytest.mark.parametrize("fault", ["point", "stamp", "source", "checkpoint", "attempt", "approval"])
def test_first_save_rejects_changed_evidence_even_when_old_point_hash_was_updated(service, fault):
    task = finished(service, epochs=3)
    db = service.db
    if fault in ("point", "stamp"):
        row = db.execute("SELECT body,stamp FROM points WHERE epoch=1").fetchone()
        edited = dict(decode(row[0]), loss=0.123)
        stamp = digest([task["id"], edited]) if fault == "stamp" else row[1]
        db.execute("UPDATE points SET body=?,stamp=? WHERE epoch=1", (encode(edited), stamp))
    elif fault == "source":
        db.execute("UPDATE sources SET content=?", (b"changed",))
    elif fault == "checkpoint":
        db.execute("UPDATE tasks SET checkpoint=?", (b"{}",))
    elif fault == "attempt":
        db.execute("UPDATE tasks SET attempt=?", (identity.new_id(),))
    else:
        db.execute("UPDATE plans SET expires='2099-01-01T00:00:00+00:00'")
    with pytest.raises(Problem):
        save(service, task)
    assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM events WHERE kind='REPORT'").fetchone()[0] == 0


@pytest.mark.parametrize("fault", ["bytes", "stamp", "created", "audit", "missing", "duplicate"])
def test_altered_or_orphaned_snapshot_refuses_read_export_and_verification(service, root, fault):
    task = finished(service)
    summary = save(service, task)
    key = summary["id"]
    db = service.db
    if fault in ("bytes", "stamp"):
        doc = decode(db.execute("SELECT body FROM reports").fetchone()[0])
        doc["comparison"]["groups"][0]["metrics"]["loss"]["mean"] = 0
        stamp = digest(doc) if fault == "stamp" else summary["sha256"]
        db.execute("UPDATE reports SET body=?,stamp=?", (encode(doc), stamp))
    elif fault == "created":
        db.execute("UPDATE reports SET created='2099-01-01T00:00:00+00:00'")
    elif fault == "audit":
        db.execute("DELETE FROM events WHERE kind='REPORT'")
    elif fault == "missing":
        db.execute("DELETE FROM reports")
    else:
        store.event(
            db,
            identity.OPERATOR,
            "REPORT",
            project=summary["project"],
            subject=key,
            evidence=summary["sha256"],
        )
    with pytest.raises(Problem):
        reports.verify(db)
    with pytest.raises(Problem):
        save(service, task)
    with pytest.raises(Problem):
        read(service, "reports")
    for op in ("report", "report-export"):
        with pytest.raises(Problem):
            read(service, op, report=key)
    assert not (root.home / "reports").exists()


def test_conflicts_never_overwrite_and_reexport_checks_disk_each_time(service, root):
    summary = save(service, finished(service))
    key = summary["id"]
    result = read(service, "report-export", report=key)
    folder = root.home / result["directory"]
    raw = folder / "report.json"
    table = folder / "measurements.csv"
    expected = raw.read_bytes()
    raw.unlink()
    assert read(service, "report-export", report=key) == result
    assert raw.read_bytes() == expected
    table.unlink()
    raw.write_bytes(b"!" * len(expected))
    with pytest.raises(Problem, match="REPORT_FILE_CHANGED"):
        read(service, "report-export", report=key)
    assert not table.exists() and raw.read_bytes() == b"!" * len(expected)
    raw.write_bytes(expected)
    (folder / "extra").write_bytes(b"unrelated")
    with pytest.raises(Problem, match="REPORT_FILE_CHANGED"):
        read(service, "report-export", report=key)
    assert not table.exists() and (folder / "extra").read_bytes() == b"unrelated"


@pytest.mark.parametrize("link", ["file", "folder"])
def test_linked_targets_rejected_before_creating_output(service, root, tmp_path, link):
    summary = save(service, finished(service))
    home = root.home / "reports"
    folder = home / summary["sha256"]
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    if link == "folder":
        try:
            home.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("directory links unavailable")
    else:
        home.mkdir(mode=0o700)
        folder.mkdir(mode=0o700)
        other = outside / "original"
        other.write_bytes(b"existing")
        os.link(other, folder / "report.json")
    with pytest.raises(Problem):
        read(service, "report-export", report=summary["id"])
    assert not (folder / "measurements.csv").exists()
    assert not (outside / summary["sha256"]).exists()
    if link == "file":
        assert other.read_bytes() == b"existing"


def test_rejects_cross_root_publication(service, tmp_path):
    summary = save(service, finished(service))
    other = store.initialize(tmp_path / "second")
    with pytest.raises(Problem, match="CONTROLLER_CHANGED"):
        reports.export(service.db, other, records.Scope(), dict(report=summary["id"]))
    assert not (other.home / "reports").exists()


def test_failed_event_write_rolls_back_snapshot_and_allows_exact_request_retry(service):
    task = finished(service)
    args = dict(tasks=[task["id"]], request=identity.new_id())
    with (
        patch.object(store, "event", side_effect=Problem("STORAGE_UNAVAILABLE", 5)),
        pytest.raises(Problem, match="STORAGE_UNAVAILABLE"),
    ):
        operations.handle(service, "report-save", args)
    assert read(service, "reports")["items"] == []
    assert not service.db.execute(
        "SELECT 1 FROM requests WHERE request=?", (args["request"],)
    ).fetchone()
    summary = operations.handle(service, "report-save", args)["report"]
    assert read(service, "reports")["items"] == [summary]


@pytest.mark.parametrize("limit", ["MAX_REPORTS", "MAX_BYTES", "MAX_CSV", "MAX_TOTAL"])
def test_bounded_storage_failure_preserves_existing_reports(service, monkeypatch, limit):
    first, second = queue(service, project(service), seeds=[1, 2])
    complete(service)
    saved = save(service, first)
    with monkeypatch.context() as local:
        cap = 1 if limit == "MAX_REPORTS" else 100
        if limit == "MAX_TOTAL":
            cap = service.db.execute("SELECT length(body) FROM reports").fetchone()[0]
        local.setattr(reports, limit, cap)
        with pytest.raises(Problem, match="REPORT_LIMIT"):
            save(service, second)
    assert read(service, "reports")["items"] == [saved]
