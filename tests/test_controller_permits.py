"""A submit grant reads one project and consumes only the named approval, at most once."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from test_controller_decisions import approval, draft, project, queue, tree, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service

from labmoor.controller import backup, identity, operations, store, worker
from labmoor.execution import codec
from labmoor.private import Problem


def review(service, key, **options):
    plan = draft(service, key, **options)
    return write(service, "approve", **approval(plan))["plan"]


def grant(service, plan, **params):
    args = dict(role="submit", project=plan["project"], seconds=600, **approval(plan))
    return write(service, "grant", **{**args, **params})["grant"]


def test_projects_remain_readable_but_approved_execution_is_bound_to_one_plan(service, monkeypatch):
    key = project(service)
    selected = review(service, key, seeds=[7, 8], rates=[30, 90])
    unrelated = review(service, key, seeds=[7, 8], rates=[30, 90])
    other = review(service, project(service, "另一项"))
    request = identity.new_id()
    binding = grant(service, selected, request=request, approved_until=selected["expires"])
    actor = binding["id"]
    assert binding["role"] == "submit"
    assert binding["expires"] == selected["expires"]
    assert binding["permit"] == dict(
        **approval(selected),
        approved_until=selected["expires"],
        approval=service.db.execute(
            "SELECT seq FROM events WHERE kind='APPROVED' AND subject=?", (selected["id"],)
        ).fetchone()[0],
    )
    assert grant(service, selected, request=request, approved_until=selected["expires"]) == binding
    assert operations.handle(service, "grants", {})["grants"] == [binding]
    assert service.db.execute("SELECT role FROM grants").fetchone()[0] == "read"
    active = operations.handle(service, "diagnostics", {})["diagnostics"]["active_grants"]
    assert active["submit"] == 1 and active["read"] == active["execute"] == 0
    health = operations.handle(service, "health", {}, actor)
    assert health["permit"] == binding["permit"] and "queue" not in health
    assert health["project"] == key and health["role"] == "submit"
    rows = operations.handle(service, "plans", {}, actor)["items"]
    assert [row["id"] for row in rows] == [unrelated["id"], selected["id"]]
    assert not any("runtime" in row or "actor_secret" in row for row in rows)
    for op in (
        "draft",
        "continuation",
        "report-save",
        "approve",
        "grant",
        "revoke",
        "cancel",
        "schedule",
        "pause",
        "resume",
        "stop",
        "register",
        "diagnostics",
        "report-paired",
    ):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            write(service, op, actor=actor)
    for args in (approval(unrelated), approval(other), dict(plan=selected["id"], digest="0" * 64)):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            write(service, "enqueue", actor=actor, **args)
    assert not worker.claim(service)
    enqueue = dict(actor=actor, request=identity.new_id(), **approval(selected))
    result = write(service, "enqueue", **enqueue)
    assert len(result["tasks"]) == 4 and all(t["plan"] == selected["id"] for t in result["tasks"])
    assert write(service, "enqueue", **enqueue) == result
    with pytest.raises(Problem, match="ALREADY_CONSUMED"):
        write(service, "enqueue", actor=actor, **approval(selected))
    with monkeypatch.context() as clock:
        clock.setattr(codec, "now", lambda: binding["expires"])
        with pytest.raises(Problem, match="GRANT_EXPIRED"):
            write(service, "enqueue", **enqueue)
    revoked = write(service, "revoke", grant=actor)["grant"]
    assert revoked["permit"] == binding["permit"] and revoked["role"] == "submit"
    with pytest.raises(Problem, match="GRANT_REVOKED"):
        write(service, "enqueue", **enqueue)
    assert operations.handle(service, "health", {})["queue"]["pending"] == 4
    assert write(service, "enqueue", **approval(unrelated))["tasks"]
    store.verify(service.db)


def test_explicit_grant_cannot_convert_unreviewed_continuation_or_expired_plans(
    service, monkeypatch
):
    key = project(service)
    target = draft(service, key)
    approved = review(service, key)
    old = queue(service, key)[0]
    worker.execute(service, worker.claim(service))
    extension = write(service, "continuation", task=old["id"], epochs=5)["plan"]
    write(service, "approve", **approval(extension))
    other = project(service, "别处")
    for plan, params, code in (
        (target, {}, "APPROVAL_REQUIRED"),
        (extension, {}, "PERMISSION_DENIED"),
        (approved, dict(project=other), "PERMISSION_DENIED"),
        (approved, dict(approved_until="2001-01-01T00:00:00+00:00"), "APPROVAL_CHANGED"),
        (approved, dict(digest="f" * 64), "INPUT_CHANGED"),
        (approved, dict(role="execute"), "INVALID_REQUEST"),
        (approved, dict(role="read"), "INVALID_REQUEST"),
        (approved, dict(seconds=True), "INVALID_REQUEST"),
        (approved, dict(seconds=59), "INVALID_REQUEST"),
        (approved, dict(seconds=86401), "INVALID_REQUEST"),
    ):
        with pytest.raises(Problem, match=code):
            grant(service, plan, **params)
    for missing in ("digest", "plan", "seconds", "role", "project"):
        params = dict(**approval(approved), role="submit", seconds=300, project=key)
        del params[missing]
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            write(service, "grant", **params)
    with monkeypatch.context() as clock:
        clock.setattr(codec, "now", lambda: approved["expires"])
        with pytest.raises(Problem, match="APPROVAL_EXPIRED"):
            grant(service, approved)
    assert not operations.handle(service, "grants", {})["grants"]
    limited = grant(service, approved, seconds=60)
    assert limited["expires"] < approved["expires"] and limited["role"] == "submit"
    write(service, "enqueue", **approval(approved))
    with pytest.raises(Problem, match="ALREADY_CONSUMED"):
        grant(service, approved)
    store.verify(service.db)


def test_approval_replacement_and_exact_boundary_are_not_grant_renewal(service, monkeypatch):
    plan = review(service, project(service))
    first = grant(service, plan)
    future = datetime.fromisoformat(plan["expires"])
    with monkeypatch.context() as clock:
        clock.setattr(codec, "now", lambda: future.isoformat(timespec="seconds"))
        clock.setattr(
            operations,
            "expiry",
            lambda n: (future + timedelta(seconds=n)).isoformat(timespec="seconds"),
        )
        updated = write(service, "approve", **approval(plan))["plan"]
        assert updated["expires"] > plan["expires"]
        with pytest.raises(Problem, match="GRANT_EXPIRED"):
            write(service, "enqueue", actor=first["id"], **approval(plan))
        with pytest.raises(Problem, match="APPROVAL_CHANGED"):
            grant(service, plan, approved_until=plan["expires"])
        later = grant(service, updated)
    # A backwards wall-clock change cannot make a new approval usable by an old grant.
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        write(service, "enqueue", actor=first["id"], **approval(plan))
    assert later["permit"]["approval"] > first["permit"]["approval"]
    assert write(service, "enqueue", actor=later["id"], **approval(updated))["tasks"]
    store.verify(service.db)


def test_competing_bound_and_project_grants_preserve_one_receipt_across_restart(root):
    with store.authority(root) as active:
        key = project(active)
        plan = review(active, key, seeds=[1, 2])
        callers = [grant(active, plan)["id"] for _ in range(4)]
        callers.append(
            write(active, "grant", project=key, seconds=600, role="execute")["grant"]["id"]
        )
        calls = [
            dict(actor=actor, request=identity.new_id(), **approval(plan)) for actor in callers
        ]

        def submit(args):
            try:
                return write(active, "enqueue", **args)
            except Problem as exc:
                return exc.code

        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            replies = list(pool.map(submit, calls))
        assert replies.count("ALREADY_CONSUMED") == 4
        winner = next(i for i, reply in enumerate(replies) if isinstance(reply, dict))
        assert len(replies[winner]["tasks"]) == 2
    with store.authority(root) as active:
        assert write(active, "enqueue", **calls[winner]) == replies[winner]
        assert active.db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 2
        assert (
            active.db.execute("SELECT count(*) FROM events WHERE kind='CONSUMED'").fetchone()[0]
            == 1
        )
        store.verify(active.db)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE grant_plans SET digest='changed'",
        "UPDATE grant_plans SET approval=(SELECT min(seq) FROM events)",
        "UPDATE grant_plans SET approved_until='2030-01-01T00:00:00+00:00'",
        "UPDATE grant_plans SET plan=(SELECT id FROM plans ORDER BY rowid DESC LIMIT 1)",
        "DELETE FROM grant_plans",
        "UPDATE grants SET role='execute'",
        "UPDATE events SET evidence='changed' WHERE kind='GRANT'",
    ],
)
def test_lost_or_changed_binding_refuses_execution_and_restart(root, sql):
    with store.authority(root) as active:
        plan = review(active, project(active))
        actor = grant(active, plan)["id"]
        review(active, plan["project"])
        with active.db:
            active.db.execute(sql)
        with pytest.raises(Problem, match="GRANT_DENIED"):
            write(active, "enqueue", actor=actor, **approval(plan))
        with pytest.raises(Problem, match="GRANT_DENIED"):
            operations.handle(active, "grants", {})
        assert not worker.claim(active)
    old = tree(root.home)
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("damaged binding started")
    assert tree(root.home) == old


def test_backup_preserves_bound_history_without_credentials_or_live_approval(root, tmp_path):
    with store.authority(root) as active:
        plan = review(active, project(active))
        pending = grant(active, plan)
        retired = write(active, "revoke", grant=grant(active, plan)["id"])["grant"]
    original = tree(root.home)
    file = tmp_path / "批准 & 备份.lmb"
    pin = backup.export(root.home, file)["sha256"]
    assert root.key(pending["id"]) not in file.read_bytes()
    target = tmp_path / "恢复 & 新"
    backup.restore(target, file, pin, dry_run=True)
    backup.restore(target, file, pin, dry_run=False)
    restored = identity.load(target)
    assert not restored.credential(pending["id"]).exists()
    with store.authority(restored) as active:
        revoked = operations.handle(active, "grants", {})["grants"]
        assert revoked[0] == retired and revoked[1]["permit"] == pending["permit"]
        assert all(r["revoked"] and r["role"] == "submit" for r in revoked)
        with pytest.raises(Problem, match="GRANT_REVOKED"):
            write(active, "enqueue", actor=pending["id"], **approval(plan))
        with pytest.raises(Problem, match="APPROVAL_REQUIRED"):
            grant(active, plan)
        renewed = write(active, "approve", **approval(plan))["plan"]
        assert grant(active, renewed)["permit"]["approval"] != pending["permit"]["approval"]
        store.verify(active.db)
    assert tree(root.home) == original
