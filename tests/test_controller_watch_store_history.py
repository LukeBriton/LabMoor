"""Simulated historical schemas and successive restores of delegated review histories."""

from contextlib import closing
from dataclasses import replace
from hashlib import sha256

import pytest
from test_controller_decisions import draft, project, write
from test_controller_grid_templates import catalog, save
from test_controller_report_grants import frozen, issue
from test_controller_reviews import current, grant, request_review, target

from labmoor.controller import (
    OBSERVER_SCHEMA,
    RACE_SCHEMA,
    READABLE,
    REVIEW_SCHEMA,
    SCHEMA,
    TEMPLATE_SCHEMA,
    WATCH_SCHEMA,
    backup,
    identity,
    operations,
    schema,
    store,
)
from labmoor.private import Problem, digest, encode


def previous(root, version):
    """Rebuild a synthetic old ledger without changing its delegation records."""
    old = replace(root, schema=version)
    with closing(store.connect(root.db)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DROP TABLE grant_races")
        if version < RACE_SCHEMA:
            db.execute("DROP TABLE race_ends")
            db.execute("DROP TABLE race_rounds")
            db.execute("DROP TABLE races")
        if version < WATCH_SCHEMA:
            db.execute("DROP TABLE grant_watches")
        if version == REVIEW_SCHEMA:
            db.execute("DROP TABLE grid_templates")
        db.execute(f"PRAGMA user_version={version}")
        db.execute("UPDATE controller SET identity=?", (digest(old.config()),))
        schema.check(db, version)
    (root.home / "controller.json").write_bytes(encode(old.config()))
    with pytest.raises(Problem, match="INCOMPATIBLE"):
        identity.load(root.home)
    with pytest.raises(Problem, match="INCOMPATIBLE"), store.authority(old):
        pytest.fail("legacy controller opened for writing")
    assert identity.load(old.home, accept_previous=True) == old
    assert store.offline(old)["schema"] == version
    return old


def restore(source, target, *, shared, blocked):
    archive = target.with_suffix(".lmb")
    before = sha256(source.db.read_bytes()).digest()
    info = backup.export(source.home, archive)
    pin = info["sha256"]
    assert info["schema"] == source.schema
    assert info["counts"]["shared"] == shared
    assert backup.verify(archive, pin) == info
    preview = backup.restore(target, archive, pin, dry_run=True)
    assert not target.exists()
    actual = backup.restore(target, archive, pin, dry_run=False)
    assert preview["counts"] == actual["counts"]
    for result in (preview, actual):
        assert result["source_schema"] == source.schema
        assert result["schema"] == SCHEMA and result["mode"] == "PAUSED"
        assert result["revoked"] == shared and result["blocked"] == blocked
        assert result["counts"]["shared"] == 0
    assert sha256(source.db.read_bytes()).digest() == before
    recovered = identity.load(target)
    assert recovered.id != source.id
    assert list((target / "credentials").iterdir()) == [recovered.credential("operator")]
    with closing(store.connect(recovered.db, readonly=True)) as db:
        schema.check(db)
        assert not db.execute("SELECT 1 FROM requests").fetchone()
        assert not db.execute("SELECT 1 FROM grants WHERE revoked IS NULL").fetchone()
        assert not db.execute(
            "SELECT 1 FROM grants WHERE fingerprint!=?", (backup.REDACTED,)
        ).fetchone()
    return recovered


def active(service):
    return operations.handle(service, "diagnostics", {})["diagnostics"]["active_grants"]


def test_layout_extension_is_only_the_new_binding_table():
    assert READABLE == tuple(range(8001, 8012))
    assert (REVIEW_SCHEMA, TEMPLATE_SCHEMA, WATCH_SCHEMA) == (8007, 8008, 8009)
    assert RACE_SCHEMA == 8010
    assert OBSERVER_SCHEMA == SCHEMA == 8011
    current = schema.layout(WATCH_SCHEMA)
    old = schema.layout(TEMPLATE_SCHEMA)
    assert "grant_watches" not in old
    assert current == dict(old, grant_watches=current["grant_watches"])
    newest = schema.layout(RACE_SCHEMA)
    observed = schema.layout(OBSERVER_SCHEMA)
    assert observed == dict(newest, grant_races=observed["grant_races"])
    assert newest == dict(
        current,
        races=newest["races"],
        race_rounds=newest["race_rounds"],
        race_ends=newest["race_ends"],
    )


@pytest.mark.parametrize(
    "version", [REVIEW_SCHEMA, TEMPLATE_SCHEMA, WATCH_SCHEMA, RACE_SCHEMA, OBSERVER_SCHEMA]
)
def test_two_restores_keep_delegated_review_and_retire_only_open_grants(tmp_path, version):
    root = store.initialize(tmp_path / "历史")
    with store.authority(root) as service:
        key = project(service)
        author = grant(service, key, "prepare")
        grant(service, key, "execute")
        grant(service, key, "read")
        issue(service, frozen(service, key))
        plan = draft(service, key, actor=author, seeds=[2, 4])
        pending = request_review(service, plan, author)
        if version >= TEMPLATE_SCHEMA:
            first = save(service, plan)
            save(service, draft(service, key, epochs=3), previous=first)
        templates = catalog(service)
        write(service, "approve", **target(pending))
        approved = target(current(service, plan))
        submit = grant(service, key, "submit", **approved)
        write(service, "enqueue", actor=submit, **approved)
        history = current(service, plan)
        assert history["status"] == "CONSUMED"
        binding = dict(plan=plan["id"], digest=plan["digest"], metric="uar", threshold=770)
        if version >= WATCH_SCHEMA:
            grant(service, key, "watch", **binding)
            retired = grant(service, key, "watch", **dict(binding, metric="f1"))
            write(service, "revoke", grant=retired)
        assert active(service) == dict(
            read=1,
            prepare=1,
            execute=1,
            submit=1,
            report=1,
            watch=int(version >= WATCH_SCHEMA),
            race=0,
            UNKNOWN=0,
        )
        original = operations.handle(service, "grants", {})["grants"]
        store.verify(service.db)
    if version < SCHEMA:
        root = previous(root, version)

    open_count = sum(g["revoked"] is None for g in original)
    for name, shared, queued in [("恢复甲", open_count, 2), ("恢复乙", 1, 0)]:
        root = restore(root, tmp_path / name, shared=shared, blocked=queued)
        with store.authority(root) as service:
            assert current(service, plan) == history and catalog(service) == templates
            assert not any(active(service).values())
            retired = operations.handle(service, "grants", {})["grants"]
            assert len(retired) == len(original)
            for old, actual in zip(original, retired, strict=True):
                assert actual["revoked"]
                assert actual == dict(old, revoked=old["revoked"] or actual["revoked"])
                events = service.db.execute(
                    "SELECT kind,evidence FROM events WHERE subject=? ORDER BY seq", (old["id"],)
                ).fetchall()
                assert [tuple(e) for e in events] == [
                    ("GRANT", digest(dict(actual, revoked=None))),
                    ("REVOKED", digest(actual)),
                ]
                with pytest.raises(Problem, match="GRANT_REVOKED"):
                    operations.handle(service, "health", {}, actual["id"])
            if queued:
                watch = grant(service, key, "watch", **binding)
                result = operations.handle(service, "watch-status", {}, watch)["watch"]
                assert result["verdict"] == "INCOMPLETE" and result["finished"] == 2
                assert {t["state"] for t in result["trials"]} == {"BLOCKED"}
                assert active(service)["watch"] == 1
                original = operations.handle(service, "grants", {})["grants"]
            store.verify(service.db)
