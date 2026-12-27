"""Verify scope enforcement at the controller, independently of advertised MCP tools."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from test_controller_decisions import approval, draft, project, queue, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service

from labmoor.controller import backup, client, identity, operations, records, store
from labmoor.execution import codec
from labmoor.private import Problem, digest, encode


def frozen(service, key, seed=1):
    task = queue(service, key, seeds=[seed])[0]
    write(service, "cancel", task=task["id"])
    return write(service, "report-save", tasks=[task["id"]])["report"]


def sharing(summary):
    return dict(
        role="report",
        seconds=600,
        report=summary["id"],
        project=summary["project"],
        digest=summary["sha256"],
    )


def issue(service, summary, **extra):
    return write(service, "grant", **{**sharing(summary), **extra})["grant"]


def read(service, binding, action, **kw):
    return operations.handle(service, action, kw, binding["id"])


def test_single_snapshot_never_grants_project_read_or_any_writes(service, root):
    key = project(service, "private test label")
    summary = frozen(service, key)
    caller = issue(service, summary)
    assert caller["snapshot"] == dict(report=summary["id"], sha256=summary["sha256"])
    assert caller["role"] == "report" and "permit" not in caller
    health = read(service, caller, "health")
    assert set(health) == {
        "api",
        "schema",
        "target",
        "version",
        "build",
        "controller",
        "instance",
        "at",
        "role",
        "expires",
        "report_sha256",
    }
    assert health["role"] == "report" and health["report_sha256"] == summary["sha256"]
    view = read(service, caller, "shared-summary")
    assert view["n"] == 0 and view["missing"] == 1 and view["total"] == 1
    later = frozen(service, key, 4)
    other = frozen(service, project(service, "other private project"))
    assert view == read(service, caller, "shared-summary")
    for value in (key, caller["id"], summary["id"], other["id"], later["id"], root.id):
        assert value.encode() not in encode(view)
    events = store.verify(service.db)
    actions = (
        operations.WRITES
        | records.READ
        | {
            "report",
            "reports",
            "report-paired",
            "report-export",
            "report-series",
            "diagnostics",
            "grants",
            "series-list",
            "series-data",
            "open",
            "shared-unknown",
        }
    )
    for action in sorted(actions - {"health"}):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            read(service, caller, action)
    for target in (summary, later, other):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            read(service, caller, "shared-summary", report=target["id"])
    assert not (root.home / "reports").exists()
    assert store.verify(service.db) == events
    assert operations.handle(service, "diagnostics", {})["diagnostics"]["active_grants"] == dict(
        read=0, report=1, prepare=0, execute=0, submit=0, watch=0, race=0, UNKNOWN=0
    )
    assert operations.handle(service, "grants", {}) == {"grants": [caller]}


def test_narrow_reads_are_not_a_project_permission(service):
    key = project(service)
    summary = frozen(service, key)
    selected = write(service, "approve", **approval(draft(service, key)))["plan"]
    for role in ("read", "prepare", "execute", "submit"):
        params = approval(selected) if role == "submit" else {}
        g = write(service, "grant", role=role, seconds=300, project=key, **params)["grant"]
        assert read(service, g, "projects")["projects"][0]["id"] == key
        for name in records.SHARED:
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                read(service, g, name)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        operations.handle(service, "shared-summary", {})
    assert operations.handle(service, "report", {"report": summary["id"]})["report"] == summary


def test_declined_share_is_atomic_and_has_no_credential_side_effect(service, root):
    report = frozen(service, project(service))
    elsewhere = project(service, "隔离")
    body = sharing(report)
    events = store.verify(service.db)
    expected = [
        (dict(project=elsewhere), "PERMISSION_DENIED"),
        (dict(digest="9" * 64), "REPORT_CHANGED"),
        (dict(report="9" * 32), "UNKNOWN_REPORT"),
        (dict(digest=None), "INVALID_REQUEST"),
        (dict(report=42), "INVALID_REQUEST"),
        (dict(role="read"), "INVALID_REQUEST"),
        (dict(role="submit"), "INVALID_REQUEST"),
        (dict(approved_until=codec.now()), "INVALID_REQUEST"),
        (dict(seconds=59), "INVALID_REQUEST"),
        (dict(seconds=True), "INVALID_REQUEST"),
        (dict(seconds=86401), "INVALID_REQUEST"),
        (dict(plan=identity.new_id()), "INVALID_REQUEST"),
    ]
    for override, code in expected:
        with pytest.raises(Problem, match=code):
            issue(service, report, **override)
    for field in body:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            write(service, "grant", **{k: v for k, v in body.items() if k != field})
    assert store.verify(service.db) == events
    assert operations.handle(service, "grants", {}) == {"grants": []}
    assert len(list((root.home / "credentials").iterdir())) == 1


def test_expiry_revocation_deduplication_and_restart(root, monkeypatch):
    with store.authority(root) as service:
        data = frozen(service, project(service))
        req = identity.new_id()
        with ThreadPoolExecutor(max_workers=4) as pool:
            copies = list(pool.map(lambda _: issue(service, data, request=req), range(6)))
        first = copies[0]
        assert all(row == first for row in copies)
        assert len(list((root.home / "credentials").iterdir())) == 2
        with pytest.raises(Problem, match="REQUEST_CONFLICT"):
            issue(service, data, request=req, seconds=120)
        second = issue(service, data)
        assert second["id"] != first["id"]
        original = read(service, second, "shared-summary")
        retired = write(service, "revoke", grant=first["id"])["grant"]
        assert retired["revoked"] and retired["snapshot"] == first["snapshot"]
        with pytest.raises(Problem, match="GRANT_DENIED"):
            write(service, "revoke", grant=first["id"])
        assert read(service, second, "shared-summary") == original
    with store.authority(root) as service:
        # Replaying the historical receipt never changes effective authority.
        assert issue(service, data, request=req) == first
        assert operations.handle(service, "grants", {})["grants"] == [second, retired]
        for action in ("health", *records.SHARED):
            with pytest.raises(Problem, match="GRANT_REVOKED"):
                read(service, first, action)
        assert read(service, second, "shared-summary") == original
        with monkeypatch.context() as m:
            m.setattr(codec, "now", lambda: second["expires"])
            for action in ("health", *records.SHARED):
                with pytest.raises(Problem, match="GRANT_EXPIRED"):
                    read(service, second, action)
        store.verify(service.db)


@pytest.mark.parametrize(
    "damage", ["delete", "digest", "report", "role", "dual", "receipt", "revoke"]
)
def test_missing_or_inconsistent_binding_cannot_fall_back_to_a_project_reader(root, damage):
    with store.authority(root) as service:
        key = project(service)
        data = frozen(service, key)
        other = frozen(service, key, 3)
        grant = issue(service, data)
        if damage == "revoke":
            write(service, "revoke", grant=grant["id"])
        sql, params = {
            "delete": ("DELETE FROM grant_reports", ()),
            "digest": ("UPDATE grant_reports SET sha256=?", (other["sha256"],)),
            "report": (
                "UPDATE grant_reports SET report=?,sha256=?",
                (other["id"], other["sha256"]),
            ),
            "role": ("UPDATE grants SET role='execute'", ()),
            "dual": (
                "INSERT INTO grant_plans SELECT ?,id,digest,?,1 FROM plans LIMIT 1",
                (grant["id"], grant["expires"]),
            ),
            "receipt": ("UPDATE events SET evidence=? WHERE kind='GRANT'", (digest([]),)),
            "revoke": ("UPDATE grants SET revoked=NULL", ()),
        }[damage]
        with service.db:
            service.db.execute(sql, params)
        for action in ("health", "projects", "tasks", "shared-summary", "enqueue"):
            with pytest.raises(Problem, match="GRANT_DENIED"):
                read(service, grant, action)
        with pytest.raises(Problem):
            store.verify(service.db)
    before = root.db.read_bytes()
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("damaged ledger was reopened")
    assert root.db.read_bytes() == before


def test_backup_restores_binding_as_history_only(root, tmp_path):
    with store.authority(root) as service:
        data = frozen(service, project(service))
        granted = issue(service, data)
        prior = read(service, granted, "shared-summary")
    file, target = tmp_path / "独立.lmb", tmp_path / "恢复根"
    source = root.db.read_bytes()
    check = backup.export(root.home, file)
    assert check["counts"]["shared"] == 1
    preview = backup.restore(target, file, check["sha256"], dry_run=True)
    assert preview["revoked"] == 1 and not target.exists()
    result = backup.restore(target, file, check["sha256"], dry_run=False)
    assert result["revoked"] == 1 and result["reset_approvals"] == 0
    assert result["mode"] == "PAUSED" and root.db.read_bytes() == source
    restored = identity.load(target)
    assert not restored.credential(granted["id"]).exists()
    with store.authority(restored) as service:
        record = operations.handle(service, "grants", {})["grants"][0]
        assert record["revoked"] and record["snapshot"] == granted["snapshot"]
        with pytest.raises(Problem, match="GRANT_REVOKED"):
            read(service, granted, "shared-summary")
        new = issue(service, data)
        assert read(service, new, "shared-summary") == prior
    with closing(store.connect(restored.db, readonly=True)) as db:
        store.verify(db)


def test_all_512_reports_are_discoverable_in_bounded_pages(service):
    report = frozen(service, project(service))
    # Exercise the real credential and decision writes, with one commit to bound test I/O.
    with service.transaction(write=True) as db:
        rows = [
            operations.delegate(db, service, sharing(report), "grant")["grant"] for _ in range(512)
        ]
    assert len(encode({"grants": rows})) > client.MAX_FRAME
    with pytest.raises(Problem, match="GRANT_LIMIT"):
        issue(service, report)
    with pytest.raises(Problem, match="PAGINATION_REQUIRED"):
        operations.handle(service, "grants", {})
    found = []
    params = {"limit": 50}
    while True:
        page = operations.handle(service, "grants", params)
        assert len(page["grants"]) <= 50 and len(encode(page)) < client.MAX_FRAME
        found.extend(page["grants"])
        if page["next"] is None:
            break
        params["before"] = page["next"]
        assert len(found) < 512
    assert found == rows[::-1]
    for bad in ({"before": False}, {"limit": 0}, {"limit": 51}, {"before": 2**53}, {"after": 1}):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            operations.handle(service, "grants", bad)
    store.verify(service.db)


@pytest.mark.parametrize("stage", ["binding", "event", "request", "commit"])
def test_sql_rollback_does_not_leave_or_publish_untracked_grant_files(service, root, stage):
    import sqlite3

    report = frozen(service, project(service))
    surviving = issue(service, report)
    previous = set((root.home / "credentials").iterdir())
    before = store.verify(service.db)
    attempts = []

    def deny_once(action, obj, arg, database, caller):
        if stage == "commit":
            match = action == sqlite3.SQLITE_TRANSACTION and obj == "COMMIT"
        else:
            table = {"binding": "grant_reports", "event": "events", "request": "requests"}[stage]
            match = action == sqlite3.SQLITE_INSERT and obj == table
        if match and not attempts:
            attempts.append(set((root.home / "credentials").iterdir()) == previous)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    try:
        service.db.set_authorizer(deny_once)
        with pytest.raises(sqlite3.DatabaseError):
            issue(service, report)
    finally:
        service.db.set_authorizer(None)
    assert set((root.home / "credentials").iterdir()) == previous
    assert attempts == [stage != "commit"]
    assert read(service, surviving, "health")["role"] == "report"
    assert store.verify(service.db) == before
    assert issue(service, report)["id"] != surviving["id"]


@pytest.mark.parametrize("location", ["binding", "origin"])
def test_damaged_grant_or_report_event_stamp_blocks_live_projection(service, location):
    original = frozen(service, project(service))
    user = issue(service, original)
    kind = "GRANT" if location == "binding" else "REPORT"
    service.db.execute("UPDATE events SET stamp=? WHERE kind=?", ("1" * 64, kind))
    for name in ("health", "shared-summary", "shared-series"):
        with pytest.raises(Problem, match="GRANT_DENIED"):
            read(service, user, name)
    with pytest.raises(Problem, match="GRANT_DENIED"):
        operations.handle(service, "grants", {"limit": 1})


@pytest.mark.parametrize("cursor", [-10, 0, 2**53 - 1, 2**53])
def test_invalid_grant_rowid_never_silently_hides_a_live_authorization(service, cursor):
    user = issue(service, frozen(service, project(service)))
    service.db.execute("UPDATE grants SET rowid=? WHERE id=?", (cursor, user["id"]))
    for args in ({}, {"limit": 1}, {"before": 15}):
        with pytest.raises(Problem, match="GRANT_DENIED"):
            operations.handle(service, "grants", args)
    with pytest.raises(Problem, match="GRANT_DENIED"):
        read(service, user, "health")
    with pytest.raises(Problem, match="GRANT_DENIED"):
        store.verify(service.db)


def test_ambiguous_commit_keeps_any_recorded_credential_and_request(service, root, monkeypatch):
    data = frozen(service, project(service))
    request = identity.new_id()
    original = service.db

    class LostReply:
        def __getattr__(self, name):
            return getattr(original, name)

        def commit(self):
            original.commit()
            raise OSError("lost response after commit")

    with monkeypatch.context() as m:
        m.setattr(service, "db", LostReply())
        with pytest.raises(OSError, match="lost response"):
            issue(service, data, request=request)
    active = operations.handle(service, "grants", {})["grants"]
    assert len(active) == 1
    assert issue(service, data, request=request) == active[0]
    assert read(service, active[0], "shared-summary")["report_sha256"] == data["sha256"]
    assert len(list((root.home / "credentials").iterdir())) == 2
    store.verify(service.db)


@pytest.mark.parametrize("changed", ["before", "after", "truncated"])
def test_rollback_does_not_remove_replaced_or_preexisting_material(
    service, root, monkeypatch, tmp_path, changed
):
    from labmoor.controller import grant_file

    report = frozen(service, project(service))
    old = store.verify(service.db)
    key = identity.new_id()
    marker = root.credential(key)
    publish = grant_file.Pending.publish
    injected = b"unrelated synthetic fixture"
    if changed == "before":
        marker.write_bytes(injected)
    elif changed == "truncated":
        injected = b""

    def fail(self, db):
        publish(self, db)
        if changed == "after":
            marker.rename(tmp_path / "injected-publication")
        marker.write_bytes(injected)
        raise OSError("interrupted")

    with monkeypatch.context() as m:
        m.setattr(operations, "new_id", lambda: key)
        m.setattr(grant_file.Pending, "publish", fail)
        code = "CONFLICT" if changed == "before" else "GRANT_ROLLBACK_UNCONFIRMED"
        with pytest.raises(Problem, match=code):
            issue(service, report)
    assert marker.exists() and marker.read_bytes() == injected
    assert store.verify(service.db) == old


@pytest.mark.parametrize("kind", ["read", "prepare", "execute", "submit", "report"])
def test_failure_during_final_storage_preserves_existing_grants(service, root, kind, monkeypatch):
    from labmoor.controller import grant_file

    data = frozen(service, project(service))
    prior = issue(service, data)
    before = set((root.home / "credentials").iterdir())
    if kind == "report":
        params = sharing(data)
    else:
        params = dict(role=kind, project=data["project"], seconds=600)
        if kind == "submit":
            plan = draft(service, data["project"])
            write(service, "approve", **approval(plan))
            params.update(approval(plan))
    events = store.verify(service.db)

    original_flush = grant_file.os.fsync
    failed = False

    def no_disk(fd):
        nonlocal failed
        if not failed:
            failed = True
            raise OSError("interrupted write")
        return original_flush(fd)

    with monkeypatch.context() as m:
        m.setattr(grant_file.os, "fsync", no_disk)
        with pytest.raises(OSError):
            write(service, "grant", **params)
    assert set((root.home / "credentials").iterdir()) == before
    assert read(service, prior, "health")["role"] == "report"
    assert store.verify(service.db) == events


def test_known_partial_write_is_cleaned_after_verified_rollback(service, root, monkeypatch):
    from labmoor.controller import grant_file

    report = frozen(service, project(service))
    before = store.verify(service.db)
    real_write = grant_file.os.write
    files = set((root.home / "credentials").iterdir())
    with monkeypatch.context() as m:
        m.setattr(grant_file.os, "write", lambda fd, data: real_write(fd, data[:9]))
        with pytest.raises(Problem, match="GRANT_WRITE_INCOMPLETE"):
            issue(service, report)
    assert store.verify(service.db) == before
    assert set((root.home / "credentials").iterdir()) == files


def test_rollback_directory_sync_failure_remains_unconfirmed(service, root, monkeypatch):
    from labmoor.controller import grant_file

    data = frozen(service, project(service))
    before = store.verify(service.db)
    prior = set((root.home / "credentials").iterdir())
    attempts = []

    def no_sync(folder):
        assert folder == root.home / "credentials"
        attempts.append(len(list(folder.iterdir())))
        raise OSError("directory did not acknowledge changes")

    with monkeypatch.context() as m:
        m.setattr(grant_file.policy, "durable", no_sync)
        with pytest.raises(Problem, match="GRANT_ROLLBACK_UNCONFIRMED"):
            issue(service, data)
    assert attempts == [2, 1]
    assert set((root.home / "credentials").iterdir()) == prior
    assert store.verify(service.db) == before
