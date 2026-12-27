"""Closed failure modes for damaged, conflicting or incorrectly ordered local evidence."""

from datetime import datetime, timedelta
from hashlib import sha256

import pytest
from test_controller_decisions import project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_report_grants import frozen
from test_controller_watch_store import issued, options

from labmoor.controller import backup, identity, operations, permits, plan_watch, store
from labmoor.private import Problem, decode, digest, encode


def reject(service, key, args):
    for action in ("projects", "health", "watch-status"):
        with pytest.raises(Problem, match="GRANT_DENIED"):
            operations.handle(service, action, {}, key)
    for action in ("grants", "diagnostics"):
        with pytest.raises(Problem, match="GRANT_DENIED"):
            operations.handle(service, action, {})
    with pytest.raises(Problem, match="GRANT_DENIED"):
        issued(service, args)
    with pytest.raises(Problem, match="GRANT_DENIED"):
        write(service, "revoke", grant=key)
    with pytest.raises(Problem):
        store.verify(service.db)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM grant_watches",
        "UPDATE grant_watches SET threshold=0",
        "UPDATE grant_watches SET threshold=0.5",
        "UPDATE grant_watches SET metric='accuracy'",
        "UPDATE grant_watches SET metric=x'01'",
        "UPDATE grant_watches SET digest='other'",
        "UPDATE grants SET role='prepare'",
        "UPDATE grants SET expires=x'00'",
        "UPDATE events SET stamp='changed' WHERE kind='GRANT'",
        "UPDATE events SET stamp='changed' WHERE kind='CONSUMED'",
        "UPDATE tasks SET seed=42 WHERE seed=2",
        "UPDATE events SET kind='OTHER' WHERE kind='CONSUMED'",
    ],
)
def test_no_fallback_to_project_read_including_replay_and_backup(root, tmp_path, sql):
    with store.authority(root) as service:
        args = options(service, project(service), request=identity.new_id())
        grant = issued(service, args)
        service.db.execute(sql)
        reject(service, grant["id"], args)
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("damaged root restarted")
    archive = tmp_path / "archive.lmb"
    with pytest.raises(Problem):
        backup.export(root.home, archive)
    assert not archive.exists()


@pytest.mark.parametrize("role", ["submit", "report"])
def test_simultaneous_binding_is_never_accepted(service, role):
    key = project(service)
    report = frozen(service, key)
    args = options(service, key, request=identity.new_id())
    actor = issued(service, args)["id"]
    if role == "submit":
        service.db.execute(
            "INSERT INTO grant_plans SELECT ?,p.id,p.digest,p.expires,e.seq FROM plans p "
            "JOIN events e ON p.id=e.subject WHERE p.id=? AND e.kind='APPROVED'",
            (actor, args["plan"]),
        )
    else:
        service.db.execute(
            "INSERT INTO grant_reports VALUES(?,?,?)", (actor, report["id"], report["sha256"])
        )
    reject(service, actor, args)


@pytest.mark.parametrize("sql", ["PRAGMA user_version=8008", "DROP TABLE grant_watches"])
def test_live_schema_drift_cannot_select_an_older_interpretation(root, sql):
    with store.authority(root) as service:
        args = options(service, project(service), request=identity.new_id())
        actor = issued(service, args)["id"]
        service.db.execute(sql)
        for who, action in [(actor, "projects"), ("operator", "grants"), ("operator", "pause")]:
            with pytest.raises(Problem, match="INCOMPATIBLE"):
                operations.handle(service, action, {}, who)
        before = sha256(root.db.read_bytes()).digest()
    assert sha256(root.db.read_bytes()).digest() == before
    with pytest.raises(Problem, match="INCOMPATIBLE"):
        store.offline(root)


def synthetic_chain(db, rows):
    """Isolate semantic validation from the ordinary event-chain check."""
    db.execute("DELETE FROM events")
    for row in rows:
        store.event(db, **{k: v for k, v in row.items() if k not in ("stamp", "seq")})
    assert store.verify_events(db) == len(rows)


@pytest.mark.parametrize("before", ["CONSUMED", "last trial"])
def test_issuance_requires_all_queued_trials_in_prior_history(service, before):
    args = options(service, project(service), request=identity.new_id())
    grant = issued(service, args)
    rows = [dict(r) for r in service.db.execute("SELECT * FROM events ORDER BY seq")]
    launch = next(i for i, r in enumerate(rows) if r["kind"] == "CONSUMED")
    event = rows.pop()
    assert event["kind"] == "GRANT"
    rows.insert(launch if before == "CONSUMED" else len(rows) - 1, event)
    synthetic_chain(service.db, rows)
    plan_watch.validate(service.db, args["project"], grant["watch"])
    reject(service, grant["id"], args)


@pytest.mark.parametrize("seconds", [59, 86401])
def test_recorded_lifetime_must_be_in_the_allowed_range(service, seconds):
    args = options(service, project(service), request=identity.new_id())
    grant = issued(service, args)
    rows = [dict(r) for r in service.db.execute("SELECT * FROM events ORDER BY seq")]
    end = datetime.fromisoformat(grant["expires"])
    rows[-1]["at"] = (end - timedelta(seconds=seconds)).isoformat()
    synthetic_chain(service.db, rows)
    reject(service, grant["id"], args)


@pytest.mark.parametrize("edit", [dict(metric="other"), dict(threshold=1100)])
def test_cached_grid_still_checks_each_metric_and_threshold(service, edit):
    args = options(service, project(service))
    issued(service, args)
    later = issued(service, dict(args, threshold=10))
    later["watch"].update(edit)
    service.db.execute(
        "UPDATE grant_watches SET metric=?,threshold=? WHERE grant_id=?",
        (later["watch"]["metric"], later["watch"]["threshold"], later["id"]),
    )
    rows = [dict(r) for r in service.db.execute("SELECT * FROM events ORDER BY seq")]
    rows[-1]["evidence"] = digest(later)
    synthetic_chain(service.db, rows)
    with service.transaction() as db:
        cache = {}
        valid, invalid = db.execute("SELECT * FROM grants ORDER BY rowid")
        assert permits.issued(db, dict(valid), watch_cache=cache)["role"] == "watch"
        assert len(cache) == 1
        with pytest.raises(Problem, match="GRANT_DENIED"):
            permits.issued(db, dict(invalid), watch_cache=cache)


@pytest.mark.parametrize("role", ["watch", "read"])
def test_watch_revocation_uses_one_clock_read_without_reinterpreting_history(service, role):
    key = project(service)
    if role == "watch":
        grant = issued(service, options(service, key))
    else:
        grant = issued(service, dict(project=key, seconds=600, role=role))
    params = dict(grant=grant["id"], request=identity.new_id())
    retired = write(service, "revoke", **params)
    rows = [dict(r) for r in service.db.execute("SELECT * FROM events ORDER BY seq")]
    at = retired["grant"]["revoked"]
    assert rows[-1]["kind"] == "REVOKED" and rows[-1]["at"] == at
    rows[-1]["at"] = (datetime.fromisoformat(at) + timedelta(seconds=1)).isoformat()
    synthetic_chain(service.db, rows)
    if role == "read":
        assert write(service, "revoke", **params) == retired
        store.verify(service.db)
    else:
        with pytest.raises(Problem, match="GRANT_DENIED"):
            write(service, "revoke", **params)
        with pytest.raises(Problem, match="GRANT_DENIED"):
            store.verify(service.db)


def test_mismatched_fingerprint_blocks_observation_and_export(root, tmp_path):
    with store.authority(root) as service:
        actor = issued(service, options(service, project(service)))["id"]
        service.db.execute("UPDATE grants SET fingerprint=?", ("0" * 64,))
        with pytest.raises(Problem, match="GRANT_DENIED"):
            operations.handle(service, "watch-status", {}, actor)
    with pytest.raises(Problem, match="GRANT_DENIED"):
        backup.export(root.home, tmp_path / "backup.lmb")


def test_clearing_revocation_cannot_restore_a_previous_credential(service):
    args = options(service, project(service), request=identity.new_id())
    grant = issued(service, args)
    write(service, "revoke", grant=grant["id"])
    service.db.execute("UPDATE grants SET revoked=NULL")
    reject(service, grant["id"], args)


def replacement(db, request, *, data=None, actor=None, stamp=None):
    row = db.execute("SELECT * FROM requests WHERE request=?", (request,)).fetchone()
    result = data or decode(row["response"])
    actor = actor or row["actor"]
    args = stamp or row["args_digest"]
    proof = digest([actor, request, args, result])
    db.execute(
        "UPDATE requests SET response=?,actor=?,args_digest=?,stamp=? WHERE request=?",
        (encode(result), actor, args, proof, request),
    )


@pytest.mark.parametrize("case", ["grant", "revoke", "args", "read"])
def test_watch_replay_and_audit_check_the_logical_scope(service, case):
    key = project(service)
    args = options(service, key, request=identity.new_id())
    result = write(service, "grant", **args)
    action = "grant"
    if case == "revoke":
        action = "revoke"
        args = dict(grant=result["grant"]["id"], request=identity.new_id())
        result = write(service, action, **args)
    if case == "read":
        request = identity.new_id()
        result = write(service, "grant", project=key, role="read", seconds=600, request=request)
        service.db.execute("DELETE FROM requests WHERE request=?", (request,))
    elif case == "args":
        args["threshold"] = 500
    else:
        result["grant"]["watch"]["threshold"] = 500
    params = {k: v for k, v in args.items() if k != "request"}
    replacement(service.db, args["request"], data=result, stamp=digest([action, params]))
    with pytest.raises(Problem, match="REQUEST_CHANGED"):
        write(service, action, **args)
    with pytest.raises(Problem, match="REQUEST_CHANGED"):
        store.verify(service.db)


def test_one_logical_grant_cannot_have_two_issuance_receipts(service):
    args = options(service, project(service))
    first = issued(service, args)
    second = identity.new_id()
    issued(service, dict(args, request=second))
    replacement(service.db, second, data=dict(grant=first))
    with pytest.raises(Problem, match="REQUEST_CHANGED"):
        store.verify(service.db)


def test_watch_cannot_author_any_mutation_receipt_or_event(service):
    actor = issued(service, options(service, project(service)))["id"]
    row = service.db.execute("SELECT request FROM requests WHERE action='register'").fetchone()
    replacement(service.db, row["request"], actor=actor)
    with pytest.raises(Problem, match="REQUEST_CHANGED"):
        store.verify(service.db)
    # Backups contain events, but never retain the original receipt cache.
    service.db.execute("DELETE FROM requests")
    store.verify(service.db)
    store.event(
        service.db, actor, "SERVICE", state=store.mode(service.db), subject=service.instance
    )
    with pytest.raises(Problem, match="GRANT_DENIED"):
        store.verify(service.db)
