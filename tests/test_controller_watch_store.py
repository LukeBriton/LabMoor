"""Watch grants are one logical authority even though their base role is read."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from test_controller_decisions import approval, draft, project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service

from labmoor.controller import identity, operations, plan_watch, store
from labmoor.execution import codec
from labmoor.private import Problem, digest


def options(service, key, **overrides):
    plan = draft(service, key, seeds=[2, 3], rates=[50, 90])
    write(service, "approve", **approval(plan))
    write(service, "enqueue", **approval(plan))
    args = dict(
        role="watch", project=key, seconds=600, metric="f1", threshold=650, **approval(plan)
    )
    return {**args, **overrides}


def issued(service, args):
    return write(service, "grant", **args)["grant"]


def activity(service):
    return operations.handle(service, "diagnostics", {})["diagnostics"]["active_grants"]


def counts(service):
    tables = ("grants", "grant_watches", "requests", "events")
    return (
        *(service.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables),
        set((service.root.home / "credentials").iterdir()),
    )


def test_parallel_reissue_restart_and_canonical_revocation_receipts(root):
    with store.authority(root) as active:
        args = options(active, project(active), request=identity.new_id())
        before = counts(active)
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: issued(active, args), range(8)))
        watch = replies[0]
        assert replies == [watch] * 8
        assert watch["role"] == "watch" and watch["revoked"] is None
        binding = {k: args[k] for k in ("plan", "digest", "metric", "threshold")}
        assert watch["watch"] == binding
        key = watch["id"]
        assert counts(active) == (
            1,
            1,
            before[2] + 1,
            before[3] + 1,
            before[4] | {root.credential(key)},
        )
        row = active.db.execute("SELECT role FROM grants").fetchone()
        assert row["role"] == "read"
        stored = active.db.execute("SELECT * FROM grant_watches").fetchone()
        assert dict(stored) == dict(grant_id=key, **binding)
        events = active.db.execute(
            "SELECT kind,evidence FROM events WHERE subject IN (?,?) "
            "AND kind IN ('CONSUMED','TASK','GRANT') ORDER BY seq",
            (key, binding["plan"]),
        ).fetchall()
        assert [e["kind"] for e in events] == ["CONSUMED", *["TASK"] * 4, "GRANT"]
        assert events[-1]["evidence"] == digest(watch)
        observed = operations.handle(active, "watch-status", {}, key)
        assert observed == operations.handle(active, "plan-watch", binding)
        assert issued(active, args) == watch
        for field, value in [("threshold", 651), ("metric", "accuracy"), ("seconds", 601)]:
            with pytest.raises(Problem, match="REQUEST_CONFLICT"):
                issued(active, dict(args, **{field: value}))

    with store.authority(root) as active:
        assert operations.handle(active, "watch-status", {}, key) == observed
        assert issued(active, args) == watch
        revoke = dict(grant=key, request=identity.new_id())
        retired = write(active, "revoke", **revoke)["grant"]
        assert retired["revoked"] and retired == dict(watch, revoked=retired["revoked"])
        assert not any(activity(active).values())
    with store.authority(root) as active:
        before = counts(active)
        assert issued(active, args) == watch
        assert write(active, "revoke", **revoke) == {"grant": retired}
        assert operations.handle(active, "grants", {}) == {"grants": [retired]}
        with pytest.raises(Problem, match="GRANT_REVOKED"):
            operations.handle(active, "watch-status", {}, key)
        with pytest.raises(Problem, match="GRANT_DENIED"):
            write(active, "revoke", grant=key)
        assert counts(active) == before
        store.verify(active.db)


def test_expiry_is_exact_and_separate_for_each_metric(service, monkeypatch):
    args = options(service, project(service))
    short = issued(service, dict(args, seconds=60, metric="accuracy", threshold=0))
    long = issued(service, dict(args, seconds=86400, metric="val_loss", threshold=1000000))
    for summary, seconds in ((short, 60), (long, 86400)):
        at = service.db.execute(
            "SELECT at FROM events WHERE subject=? AND kind='GRANT'", (summary["id"],)
        ).fetchone()[0]
        assert datetime.fromisoformat(summary["expires"]) == datetime.fromisoformat(at) + timedelta(
            seconds=seconds
        )
    assert activity(service)["watch"] == 2
    monkeypatch.setattr(codec, "now", lambda: short["expires"])
    assert activity(service)["watch"] == 1
    with pytest.raises(Problem, match="GRANT_EXPIRED"):
        operations.handle(service, "watch-status", {}, short["id"])
    info = operations.handle(service, "health", {}, long["id"])
    assert info["metric"] == "val_loss" and info["threshold"] == 1000000
    monkeypatch.setattr(codec, "now", lambda: long["expires"])
    assert not any(activity(service).values())
    with pytest.raises(Problem, match="GRANT_EXPIRED"):
        operations.handle(service, "health", {}, long["id"])
    store.verify(service.db)


def test_only_operator_can_issue_for_an_existing_consumed_grid(service):
    key = project(service)
    other = project(service, "other")
    args = options(service, key)
    reader = write(service, "grant", role="read", project=key, seconds=600)["grant"]
    plan = draft(service, key)
    pending = dict(args, **approval(plan))
    with pytest.raises(Problem, match="WATCH_UNAVAILABLE"):
        issued(service, pending)
    write(service, "approve", **approval(plan))
    before = counts(service)
    with pytest.raises(Problem, match="WATCH_UNAVAILABLE"):
        issued(service, pending)
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        issued(service, dict(args, actor=reader["id"]))
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        issued(service, dict(args, project=other))
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        issued(service, dict(args, digest="0" * 64))
    for missing in args:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            issued(service, {k: v for k, v in args.items() if k != missing})
    for extra in [
        {"role": "read"},
        {"report": identity.new_id()},
        {"approved_until": "never"},
        {"revision": 1},
        {"metric": "loss"},
        {"metric": []},
        {"threshold": False},
        {"threshold": 1001},
        {"threshold": -1},
        {"threshold": 0.5},
        {"metric": "val_loss", "threshold": 1000001},
        {"seconds": 59},
        {"seconds": 86401},
        {"seconds": True},
    ]:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            issued(service, dict(args, **extra))
    assert counts(service) == before and activity(service)["watch"] == 0
    assert issued(service, dict(args, threshold=1000))["watch"]["threshold"] == 1000
    store.verify(service.db)


@pytest.mark.parametrize("stage", ["grant_watches", "events", "requests", "commit"])
def test_atomic_grant_rollback_even_after_staging(service, stage):
    args = options(service, project(service), request=identity.new_id())
    before = counts(service)
    called = []

    def deny(action, table, *unused):
        action_type = sqlite3.SQLITE_TRANSACTION if stage == "commit" else sqlite3.SQLITE_INSERT
        if action == action_type and table == ("COMMIT" if stage == "commit" else stage):
            called.append(True)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    try:
        service.db.set_authorizer(deny)
        with pytest.raises(sqlite3.DatabaseError):
            issued(service, args)
    finally:
        service.db.set_authorizer(None)
    assert called == [True] and counts(service) == before
    store.verify(service.db)
    assert issued(service, args)["role"] == "watch"


def test_validate_each_distinct_grid_once_per_audit_or_listing(service, monkeypatch):
    project_id = project(service)
    args = [options(service, project_id), options(service, project_id)]
    for selection in args:
        for index, metric in enumerate(plan_watch.METRICS):
            issued(service, dict(selection, metric=metric, threshold=index))
    validate = plan_watch.validate
    calls = []

    def checked(db, key, binding):
        calls.append((key, binding["plan"], binding["digest"]))
        return validate(db, key, binding)

    monkeypatch.setattr(plan_watch, "validate", checked)
    expected = sorted((a["project"], a["plan"], a["digest"]) for a in args)
    for operation in ("grants", "diagnostics", "audit", "grants"):
        calls.clear()
        if operation == "audit":
            with service.transaction() as db:
                store.verify(db)
        else:
            operations.handle(service, operation, {})
        assert sorted(calls) == expected
