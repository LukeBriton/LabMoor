"""Offline 8002 and 8003 history. Real legacy wheels are covered separately by the CLI check."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from test_controller_decisions import approval, project, queue, tree, write

from labmoor.controller import (
    REPORT_SCHEMA,
    SCHEMA,
    backup,
    identity,
    operations,
    schema,
    store,
    worker,
)
from labmoor.private import Problem, digest, encode


def restore(root, folder, name, *, blocked):
    """A rehearsal and a fresh restore must agree. Neither consumes the old controller."""
    source = tree(root.home)
    archive = folder / f"{name}.lmb"
    target = folder / name
    summary = backup.export(root.home, archive)
    pin = summary["sha256"]
    assert backup.verify(archive, pin) == summary
    assert summary["schema"] == root.schema
    assert summary["counts"]["queued"] == blocked
    contents = set(folder.iterdir())
    preview = backup.restore(target, archive, pin, dry_run=True)
    assert set(folder.iterdir()) == contents and preview["controller"] is None
    actual = backup.restore(target, archive, pin, dry_run=False)
    assert actual["blocked"] == preview["blocked"] == blocked
    assert actual["counts"] == preview["counts"]
    assert actual["source_schema"] == root.schema and actual["schema"] == SCHEMA
    assert actual["source_controller_tag"] == root.id[:16]
    recovered = identity.load(target)
    assert recovered.capacity == root.capacity and recovered.id != root.id
    assert store.offline(recovered)["mode"] == "PAUSED"
    with (
        closing(store.connect(root.db, readonly=True)) as old,
        closing(store.connect(recovered.db, readonly=True)) as new,
    ):
        schema.check(old, root.schema)
        schema.check(new, SCHEMA)
        assert not new.execute("SELECT 1 FROM requests").fetchone()
        for table in ("projects", "plans", "reports", "points"):
            sql = f"SELECT * FROM {table} ORDER BY rowid"
            assert old.execute(sql).fetchall() == new.execute(sql).fetchall()
        history = old.execute("SELECT * FROM events ORDER BY seq").fetchall()
        assert (
            new.execute("SELECT * FROM events ORDER BY seq LIMIT ?", (len(history),)).fetchall()
            == history
        )
        assert tuple(
            new.execute(
                "SELECT state,subject,evidence FROM events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
        ) == ("RESTORED", root.id, pin)
    before = tree(target)
    for dry_run in (True, False):
        with pytest.raises(Problem, match="ROOT_EXISTS"):
            backup.restore(target, archive, pin, dry_run=dry_run)
    # Exporting an unstarted restore takes the normal writer lock for the first time.
    source.setdefault(Path("research") / "writer.lock", b"")
    if tree(target) != before or tree(root.home) != source:
        pytest.fail("Unexpected source or target changes")
    return recovered


def complete(service, task):
    item = worker.claim(service)
    assert item["id"] == task["id"]
    worker.execute(service, item)
    detail = operations.handle(service, "task", dict(task=item["id"]))
    assert detail["task"]["state"] == "SUCCEEDED"
    return detail


def test_report_schema_with_continuation_and_waiting_child(tmp_path):
    root = store.initialize(tmp_path / "旧报告", capacity=2)
    with store.authority(root) as service:
        first = queue(service, project(service), epochs=2)[0]
        original = complete(service, first)
        plan = write(service, "continuation", task=first["id"], epochs=4)["plan"]
        write(service, "approve", **approval(plan))
        second = write(service, "enqueue", **approval(plan))["tasks"][0]
        saved = complete(service, second)
        assert saved["points"][:2] == original["points"]
        report = write(service, "report-save", tasks=[second["id"]])["report"]
        params = dict(report=report["id"])
        files = operations.handle(service, "report-export", params)
        write(service, "pause")
        next_plan = write(service, "continuation", task=second["id"], epochs=6)["plan"]
        write(service, "approve", **approval(next_plan))
        waiting = write(service, "enqueue", **approval(next_plan))["tasks"][0]

    # Reproduce the exact old DDL in this isolated test fixture, never on an operator root.
    legacy = replace(root, schema=REPORT_SCHEMA)
    with closing(store.connect(root.db)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DROP TABLE measurement_steps")
        db.execute("DROP TABLE measurements")
        db.execute("DROP TABLE grant_races")
        db.execute("DROP TABLE race_ends")
        db.execute("DROP TABLE race_rounds")
        db.execute("DROP TABLE races")
        db.execute("DROP TABLE grant_watches")
        db.execute("DROP TABLE grid_templates")
        db.execute("DROP INDEX plan_events")
        db.execute("DROP TABLE review_actions")
        db.execute("DROP TABLE grant_reports")
        db.execute("DROP TABLE grant_plans")
        db.execute("DROP INDEX claim_count")
        db.execute("DROP TABLE schedules")
        db.execute(f"PRAGMA user_version={REPORT_SCHEMA}")
        db.execute("UPDATE controller SET identity=?", (digest(legacy.config()),))
        schema.check(db, REPORT_SCHEMA)
    (root.home / "controller.json").write_bytes(encode(legacy.config()))
    with pytest.raises(Problem, match="INCOMPATIBLE"):
        identity.load(root.home)
    assert identity.load(root.home, accept_previous=True) == legacy
    assert store.offline(legacy)["schema"] == REPORT_SCHEMA
    upgraded = restore(legacy, tmp_path, "新服务", blocked=1)
    assert not (upgraded.home / files["directory"]).exists()
    with store.authority(upgraded) as service:
        assert not service.db.execute("SELECT 1 FROM schedules").fetchone()
        assert operations.handle(service, "task", dict(task=first["id"])) == original
        assert operations.handle(service, "task", dict(task=second["id"])) == saved
        assert operations.handle(service, "report-export", params) == files
        for kind in ("json", "csv"):
            path = files["directory"] + "/" + files[kind]["file"]
            assert (root.home / path).read_bytes() == (upgraded.home / path).read_bytes()
        stopped = operations.handle(service, "task", dict(task=waiting["id"]))
        assert stopped["task"]["state"] == "BLOCKED"
        assert stopped["task"]["reason"] == "RESTORED_REVIEW_REQUIRED"
        assert stopped["task"]["continuation"] == next_plan["continuation"]
        assert not stopped["points"] and not stopped["checkpoint"]
        with pytest.raises(Problem, match="ALREADY_CONSUMED"):
            write(service, "enqueue", **approval(next_plan))
        write(service, "resume")
        assert not worker.claim(service)


def test_second_restore_preserves_schedule_history_without_active_holds(tmp_path):
    original = store.initialize(tmp_path / "一")
    with store.authority(original) as service:
        write(service, "pause")
        key = project(service)
        first = queue(service, key, priority=2)[0]
        after = queue(service, key, after=first["id"], priority=4)[0]
        write(service, "schedule", task=first["id"], revision=0, priority=9, held=True)
        write(service, "schedule", task=first["id"], revision=1, priority=6, held=False)
        args = dict(task=after["id"], revision=0, priority=8, held=True, request=identity.new_id())
        initial = operations.handle(service, "schedule", args)
        assert operations.handle(service, "schedule", args) == initial
        prior = {t["id"]: t for t in operations.handle(service, "tasks", {})["items"]}
        assert prior[first["id"]]["dispatch"]["status"] == "PAUSED"
        assert prior[after["id"]]["dispatch"]["status"] == "HELD"
        query = "SELECT * FROM schedules ORDER BY task,revision"
        schedules = service.db.execute(query).fetchall()
        assert len(schedules) == 3

    copy = restore(original, tmp_path, "二", blocked=2)
    for root in (copy, restore(copy, tmp_path, "三", blocked=0)):
        with store.authority(root) as service:
            assert service.db.execute(query).fetchall() == schedules
            assert operations.handle(service, "health", {})["queue"]["pending"] == 0
            assert not operations.handle(service, "tasks", dict(held=True))["items"]
            records = operations.handle(service, "tasks", dict(state="BLOCKED"))["items"]
            assert {t["id"] for t in records} == prior.keys()
            for row in records:
                source = prior[row["id"]]
                assert row["reason"] == "RESTORED_REVIEW_REQUIRED"
                for field in ("run", "attempt", "plan", "after", "priority"):
                    assert row[field] == source[field]
                assert row["dispatch"] == dict(source["dispatch"], held=False, status="TERMINAL")
            with pytest.raises(Problem, match="SCHEDULE_CONFLICT"):
                operations.handle(service, "schedule", args)
            write(service, "resume")
            assert not worker.claim(service)
