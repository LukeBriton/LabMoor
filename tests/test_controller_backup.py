"""Offline controller archives never transfer authority or overwrite another root."""

import hashlib
import os
import sqlite3
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_controller_decisions import approval, draft, project, queue, tree, write

from labmoor.controller import (
    PREVIOUS,
    SCHEMA,
    backup,
    identity,
    operations,
    records,
    store,
    worker,
)
from labmoor.private import Problem, decode, digest, encode
from labmoor.snapshot import policy


def evidence(service, task):
    item = records.task_info(service.db, records.Scope(), task)
    raw = service.db.execute("SELECT checkpoint FROM tasks WHERE id=?", (task,)).fetchone()
    return dict(task=item, points=records.history(service.db, item), checkpoint=raw[0])


def fixture(tmp_path):
    root = store.initialize(tmp_path / "原研究 & 一", capacity=2)
    home = root.home
    with store.authority(root) as service:
        key = project(service)
        completed = queue(service, key, epochs=3)[0]
        worker.execute(service, worker.claim(service))
        detail = evidence(service, completed["id"])
        assert detail["task"]["state"] == "SUCCEEDED"
        write(service, "pause")
        waiting = queue(service, key, after=completed["id"])[0]
        held = approval(draft(service, key))
        write(service, "approve", **held)
        grant = write(service, "grant", project=key, role="execute", seconds=600)["grant"]["id"]
        old = write(service, "grant", project=key, role="read", seconds=600)["grant"]["id"]
        write(service, "revoke", grant=old)
        original = service.db.execute("SELECT digest FROM plans WHERE id=?", (waiting["plan"],))
        consumed = dict(plan=waiting["plan"], digest=original.fetchone()[0])
    path = home / "research" / "sessions"
    path.mkdir(mode=0o700)
    (path / "launcher.html").write_bytes(b"synthetic-pairing-omitted")
    return SimpleNamespace(
        root=root,
        key=key,
        detail=detail,
        waiting=waiting,
        held=held,
        grant=grant,
        old=old,
        consumed=consumed,
        package=tmp_path / "手工备份.lmb",
        target=tmp_path / "另一处 & 二",
    )


@pytest.fixture
def exported(tmp_path):
    x = fixture(tmp_path)
    x.original = tree(x.root.home)
    x.report = backup.export(x.root.home, x.package)
    x.pin = x.report["sha256"]
    return x


def test_independent_rehearsal_fresh_authority_and_audit(exported):
    x = exported
    raw = x.package.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == x.pin
    assert all(
        item not in raw
        for item in (
            b"synthetic-pairing-omitted",
            str(x.root.home).encode(),
            digest(x.root.config()).encode(),
            *(x.root.key(actor) for actor in ("operator", x.grant, x.old)),
            *(policy.hash_bytes(x.root.key(a)).encode() for a in ("operator", x.grant, x.old)),
        )
    )
    assert x.report == backup.verify(x.package, x.pin)
    assert x.report["schema"] == SCHEMA and x.report["controller_tag"] == x.root.id[:16]
    assert x.report["counts"]["approved"] == x.report["counts"]["shared"] == 1
    assert x.report["counts"]["points"] == 3 and x.report["counts"]["consumed"] == 2
    assert "request_cache" in x.report["exclusions"]
    before = set(x.target.parent.iterdir())
    dry = backup.restore(x.target, x.package, x.pin, dry_run=True)
    assert dry["dry_run"] and not dry["restored"] and dry["controller"] is None
    assert not x.target.exists() and set(x.target.parent.iterdir()) == before
    actual = backup.restore(x.target, x.package, x.pin, dry_run=False)
    assert actual["counts"] == dry["counts"] and actual["restored"]
    assert actual["blocked"] == actual["revoked"] == actual["reset_approvals"] == 1
    root = identity.load(x.target)
    assert root.id == actual["controller"] and root.id != x.root.id
    assert root.capacity == x.root.capacity and root.key("operator") != x.root.key("operator")
    assert set(root.credential("operator").parent.iterdir()) == {root.credential("operator")}
    assert store.offline(root)["service"] == "STOPPED"
    with closing(store.connect(root.db, readonly=True)) as db:
        assert not db.execute("SELECT 1 FROM requests").fetchone()
        last = db.execute("SELECT state,subject,evidence FROM events ORDER BY seq DESC LIMIT 1")
        assert tuple(last.fetchone()) == ("RESTORED", x.root.id, x.pin)
        with closing(store.connect(x.root.db, readonly=True)) as original:
            events = original.execute("SELECT * FROM events ORDER BY seq").fetchall()
        assert (
            db.execute("SELECT * FROM events ORDER BY seq LIMIT ?", (len(events),)).fetchall()
            == events
        )
    with store.authority(root) as service:
        assert store.mode(service.db) == "PAUSED"
        assert evidence(service, x.detail["task"]["id"]) == x.detail
        task = evidence(service, x.waiting["id"])["task"]
        assert task["reason"] == "RESTORED_REVIEW_REQUIRED" and task["state"] == "BLOCKED"
        for name in ("run", "attempt", "plan", "after"):
            assert task[name] == x.waiting[name]
        for grant in (x.grant, x.old):
            with pytest.raises(Problem, match="GRANT_REVOKED"):
                operations.handle(service, "health", {}, grant)
        with pytest.raises(Problem, match="APPROVAL_REQUIRED"):
            write(service, "enqueue", **x.held)
        with pytest.raises(Problem, match="ALREADY_CONSUMED"):
            write(service, "enqueue", **x.consumed)
        write(service, "resume")
        assert not worker.claim(service)
        write(service, "approve", **x.held)
        new = write(service, "enqueue", **x.held)["tasks"][0]
        assert worker.claim(service)["id"] == new["id"]
        worker.execute(service, new)
    assert tree(x.root.home) == x.original and x.package.read_bytes() == raw
    second = backup.export(root.home, root.home.parent / "next.lmb")
    assert second["counts"]["consumed"] == 3 and second["counts"]["shared"] == 0


def test_previous_schema_only_upgraded_in_staged_database(tmp_path):
    x = SimpleNamespace(
        root=store.initialize(tmp_path / "previous"),
        target=tmp_path / "fresh",
        package=tmp_path / "prior.lmb",
    )
    with store.authority(x.root) as service:
        project(service)
    # Reproduce the exact older layout. The standalone check uses an actual installed dev7.
    previous = replace(x.root, schema=PREVIOUS)
    with closing(store.connect(x.root.db)) as db:
        db.execute("DROP TABLE reports")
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
        db.execute(f"PRAGMA user_version={PREVIOUS}")
        db.execute("UPDATE controller SET identity=?", (digest(previous.config()),))
    (x.root.home / "controller.json").write_bytes(encode(previous.config()))
    original = tree(x.root.home)
    with pytest.raises(Problem, match="INCOMPATIBLE"):
        identity.load(x.root.home)
    info = backup.export(x.root.home, x.package)
    assert info["schema"] == PREVIOUS and info["counts"]["reports"] == 0
    assert backup.verify(x.package, info["sha256"]) == info
    for rehearsal in (True, False):
        result = backup.restore(x.target, x.package, info["sha256"], dry_run=rehearsal)
        assert result["schema"] == SCHEMA and result["source_schema"] == PREVIOUS
        assert x.target.exists() is not rehearsal and tree(x.root.home) == original
    assert store.offline(identity.load(x.target))["mode"] == "PAUSED"


def test_continuation_and_report_reproduced_without_copying_export_directories(tmp_path):
    root = store.initialize(tmp_path / "study")
    with store.authority(root) as service:
        parent = queue(service, project(service), epochs=2)[0]
        worker.execute(service, worker.claim(service))
        plan = write(service, "continuation", task=parent["id"], epochs=4)["plan"]
        write(service, "approve", **approval(plan))
        child = write(service, "enqueue", **approval(plan))["tasks"][0]
        worker.execute(service, worker.claim(service))
        history = evidence(service, child["id"])
        assert history["task"]["continuation"]["task"] == parent["id"]
        report = write(service, "report-save", tasks=[child["id"]])["report"]
        params = dict(report=report["id"])
        prior = operations.handle(service, "report-export", params)
    archive = tmp_path / "history.lmb"
    target = tmp_path / "restored"
    summary = backup.export(root.home, archive)
    assert summary["counts"]["reports"] == 1
    backup.restore(target, archive, summary["sha256"], dry_run=False)
    assert not (target / prior["directory"]).exists()
    with store.authority(identity.load(target)) as service:
        assert evidence(service, child["id"]) == history
        assert operations.handle(service, "report-export", params) == prior
    for name in ("json", "csv"):
        relative = prior["directory"] + "/" + prior[name]["file"]
        assert (root.home / relative).read_bytes() == (target / relative).read_bytes()


def test_service_locks_runtime_and_sidecars_block_exports(tmp_path):
    root = store.initialize(tmp_path / "controller")
    path = tmp_path / "test.lmb"
    with store.authority(root) as service:
        for paused in (False, True):
            if paused:
                write(service, "pause")
            with pytest.raises(Problem, match="CONTROLLER_BUSY"):
                backup.export(root.home, path)
            assert not path.exists()
    for stale in [
        root.home / "runtime.json",
        *(root.db.with_name(root.db.name + suffix) for suffix in ("-wal", "-shm", "-journal")),
    ]:
        stale.write_bytes(b"remains")
        with pytest.raises(Problem, match="CONTROLLER_BUSY"):
            backup.export(root.home, path)
        assert stale.read_bytes() == b"remains" and not path.exists()
        stale.unlink()
    with closing(store.connect(root.db)) as db:
        db.execute("UPDATE controller SET instance=?", (identity.new_id(),))
    with pytest.raises(Problem, match="CONTROLLER_BUSY"):
        backup.export(root.home, path)
    assert not path.exists()


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE events SET actor='bad' WHERE seq=2",
        "UPDATE points SET stamp='bad' WHERE epoch=1",
        "UPDATE tasks SET stamp='bad' WHERE epoch>0",
        "UPDATE plans SET state='DRAFT',expires=NULL WHERE state='CONSUMED'",
        "UPDATE sources SET content=X'00'",
        "UPDATE controller SET stopped=NULL",
        "UPDATE grants SET fingerprint=lower(hex(randomblob(32))) WHERE revoked IS NULL",
        "CREATE TABLE foreign_data (name TEXT)",
    ],
)
def test_export_rejects_corrupt_or_unknown_source(tmp_path, change):
    x = fixture(tmp_path)
    with closing(store.connect(x.root.db)) as db:
        db.execute(change)
    original = tree(x.root.home)
    with pytest.raises(Problem):
        backup.export(x.root.home, x.package)
    assert not x.package.exists() and tree(x.root.home) == original


@pytest.mark.parametrize(
    "kind",
    [
        "empty",
        "cut",
        "extra",
        "invalid",
        "duplicate",
        "incomplete",
        "unknown",
        "count",
        "capacity",
        "controller",
        "overflow",
        "unsupported",
        "foreign",
        "claims",
        "credential",
        "audit",
        "tail",
        "nested",
    ],
)
def test_invalid_content_rejected_even_with_fresh_external_hash(exported, tmp_path, kind):
    x = exported
    header, blob = x.package.read_bytes().split(b"\n", 1)
    manifest = decode(header)
    if kind in ("foreign", "claims", "credential", "audit"):
        sql = {
            "foreign": "CREATE TABLE extra (data BLOB)",
            "claims": "UPDATE tasks SET state='RUNNING' WHERE state='QUEUED'",
            "credential": "UPDATE grants SET fingerprint=lower(hex(randomblob(32)))",
            "audit": "UPDATE events SET evidence='tampered' WHERE seq=2",
        }[kind]
        modified = tmp_path / "changed.sqlite3"
        modified.write_bytes(blob)
        with closing(sqlite3.connect(modified)) as db, db:
            db.execute(sql)
        blob = modified.read_bytes()
    elif kind == "tail":
        blob += b"\0" * 4096
    elif kind == "incomplete":
        manifest["source"]["complete"] = False
    elif kind == "unknown":
        manifest["source"]["extra"] = "untrusted"
    elif kind == "capacity":
        manifest["source"]["capacity"] = True
    elif kind == "count":
        manifest["counts"]["queued"] = True
    elif kind == "controller":
        manifest["source"]["controller"] = identity.new_id()
    elif kind == "unsupported":
        manifest["source"]["schema"] = 9999
    manifest["ledger"] = dict(bytes=len(blob), sha256=policy.hash_bytes(blob))
    raw = encode(manifest) + b"\n" + blob
    raw = {
        "empty": b"",
        "invalid": b"\xff\n" + blob,
        "extra": raw + b"unexpected",
        "cut": raw[:-1],
        "overflow": b"x" * backup.HEADER + b"\n" + blob,
        "duplicate": b'{"counts":{},' + raw[1:],
        "nested": b'{"counts":' + b"[" * 2000 + b"]" * 2000 + b"}\n" + blob,
    }.get(kind, raw)
    x.package.write_bytes(raw)
    pin = policy.hash_bytes(raw)
    with pytest.raises(Problem):
        backup.verify(x.package, pin)
    with pytest.raises(Problem):
        backup.restore(x.target, x.package, pin, dry_run=False)
    assert not x.target.exists()


def test_independent_digest_and_size_limit(exported, monkeypatch):
    x = exported
    for bad in (None, "x", x.pin.upper(), "0" * 64):
        with pytest.raises(Problem, match="BACKUP_DIGEST"):
            backup.restore(x.target, x.package, bad, dry_run=True)
    assert not x.target.exists()
    monkeypatch.setattr(backup, "LIMIT", 4096)
    with pytest.raises(Problem, match="BACKUP_LIMIT"):
        backup.verify(x.package, x.pin)
    with pytest.raises(Problem, match="BACKUP_LIMIT"):
        backup.export(x.root.home, x.package.with_suffix(".small"))


def test_fresh_exclusive_and_disjoint_destinations(exported):
    x = exported
    before = x.package.read_bytes()
    with pytest.raises(Problem, match="BACKUP_EXISTS"):
        backup.export(x.root.home, x.package)
    assert x.package.read_bytes() == before
    nested = x.root.home / "child"
    with pytest.raises(Problem, match="BACKUP_OVERLAP"):
        backup.export(x.root.home, nested)
    with pytest.raises(Problem, match="BACKUP_OVERLAP"):
        backup.restore(nested, x.package, x.pin, dry_run=True)
    x.target.mkdir(mode=0o700)
    for path in (x.target, x.root.home, x.package):
        with pytest.raises(Problem, match="ROOT_EXISTS"):
            backup.restore(path, x.package, x.pin, dry_run=False)
    assert not any(x.target.iterdir()) and tree(x.root.home) == x.original


def test_no_backup_or_restore_inside_an_application(exported, tmp_path):
    x = exported
    app = tmp_path / "application"
    app.mkdir(mode=0o700)
    marker = app / "controller.local.json"
    marker.write_bytes(b"temporary installation marker")
    with pytest.raises(Problem, match="BACKUP_OVERLAP"):
        backup.export(x.root.home, app / "nested.lmb")
    with pytest.raises(Problem, match="BACKUP_OVERLAP"):
        backup.restore(app / "child", x.package, x.pin, dry_run=False)
    assert list(app.iterdir()) == [marker]


def test_stop_required_before_recorded_claim_can_be_archived(tmp_path):
    root = store.initialize(tmp_path / "example")
    with store.authority(root) as service:
        queue(service, project(service))
        assert worker.claim(service)
    output = tmp_path / "test.lmb"
    with pytest.raises(Problem, match="CONTROLLER_BUSY"):
        backup.export(root.home, output)
    assert not output.exists()
    with store.authority(root) as service:
        assert operations.handle(service, "tasks", {})["items"][0]["state"] == "INTERRUPTED"
    assert backup.export(root.home, output)["counts"]["queued"] == 0


def test_no_publication_after_disk_error_or_target_race(exported, monkeypatch):
    x = exported
    with monkeypatch.context() as patch:

        def fail(*args):
            raise OSError("simulated storage error")

        patch.setattr(backup, "_retire", fail)
        with pytest.raises(Problem, match="BACKUP_IO"):
            backup.restore(x.target, x.package, x.pin, dry_run=False)
    assert not x.target.exists()
    publish = backup._publish

    def occupied(stage, target):
        x.target.mkdir(mode=0o700)
        return publish(stage, target)

    monkeypatch.setattr(backup, "_publish", occupied)
    with pytest.raises(Problem, match="ROOT_EXISTS"):
        backup.restore(x.target, x.package, x.pin, dry_run=False)
    assert not any(x.target.iterdir()) and tree(x.root.home) == x.original


def test_hardlink_is_not_an_independent_backup(exported, tmp_path):
    x = exported
    os.link(x.package, tmp_path / "alias")
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        backup.verify(x.package, x.pin)


@pytest.mark.skipif(os.name == "nt", reason="Unix permissions and symbolic links")
def test_private_parent_and_file_required(exported, tmp_path):
    x = exported
    assert x.package.stat().st_mode & 0o077 == 0
    linked = tmp_path / "linked"
    linked.symlink_to(x.package)
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        backup.verify(linked, x.pin)
    x.package.chmod(0o644)
    with pytest.raises(Problem, match="UNSAFE_ROOT"):
        backup.verify(x.package, x.pin)
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o755)
    with pytest.raises(Problem, match="UNSAFE_ROOT"):
        backup.export(x.root.home, shared / "backup.lmb")
