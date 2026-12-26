"""Transaction and receipt boundaries for pending, refused and withdrawn local plans."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from test_controller_decisions import approval, draft, project, tree, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service

from labmoor.controller import backup, identity, operations, review_history, store
from labmoor.execution import codec
from labmoor.private import Problem, digest, encode


def listing(service, actor="operator", **args):
    return operations.handle(service, "plans", args, actor)


def current(service, plan):
    data = listing(service, plan=plan["id"])
    assert len(data["items"]) == 1 and data["next"] is None
    row = data["items"][0]
    assert row["id"] == plan["id"]
    info = row["review"]
    assert (info["plan"], info["project"], info["digest"]) == (
        plan["id"],
        plan["project"],
        plan["digest"],
    )
    assert info["expires"] == row["expires"]
    return info


def target(view):
    return {k: view[k] for k in ("plan", "digest", "revision")}


def request_review(service, plan, actor="operator", intent="SWEEP"):
    return write(
        service, "review-request", actor=actor, intent=intent, **target(current(service, plan))
    )["review"]


def close(service, view, decision="DECLINE", reason="PARAMETERS"):
    return write(service, "review-close", decision=decision, reason=reason, **target(view))[
        "review"
    ]


def grant(service, pid, role, **kwargs):
    return write(service, "grant", project=pid, role=role, seconds=600, **kwargs)["grant"]["id"]


def counts(service):
    return tuple(
        service.db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        for name in ("plans", "events", "review_actions", "tasks", "requests")
    )


def test_agent_request_stale_read_and_recovery_do_not_grant_permissions(root):
    with store.authority(root) as active:
        pid = project(active)
        agent = grant(active, pid, "prepare")
        other = grant(active, pid, "execute")
        plan = draft(active, pid, actor=agent, epochs=4)
        view = current(active, plan)
        assert view["status"] == "DRAFT" and not any(
            view[k] for k in ("intent", "requested_at", "reason")
        )
        args = dict(**target(view), intent="BASELINE", request=identity.new_id())
        before = counts(active)
        for peer in [other, grant(active, pid, "read")]:
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                operations.handle(active, "review-request", args, peer)
        assert counts(active)[2:4] == before[2:4]
        first = operations.handle(active, "review-request", args, agent)
        assert first == dict(review=current(active, plan))
        pending = first["review"]
        assert pending["status"] == "REQUESTED" and pending["revision"] > view["revision"]
        assert pending["at"] == pending["requested_at"] and pending["intent"] == "BASELINE"
        assert listing(active, agent, review_state="REQUESTED")["items"][0]["review"] == pending
        assert listing(active, agent, review_state="DRAFT")["items"] == []
        assert not listing(active, agent, plan="a" * 32)["items"]
        unchanged = counts(active)
        for decision, error in [
            (target(view), "REVIEW_CHANGED"),
            (approval(plan), "REVIEW_REQUIRED"),
        ]:
            with pytest.raises(Problem, match=error):
                write(active, "approve", **decision)
        with pytest.raises(Problem, match="REVIEW_CONFLICT"):
            request_review(active, plan, agent)
        with pytest.raises(Problem, match="REQUEST_CONFLICT"):
            operations.handle(active, "review-request", dict(args, intent="REPLICATION"), agent)
        for action in ("review-close", "approve", "enqueue"):
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                write(active, action, actor=agent, **target(pending))
        assert counts(active) == unchanged
        write(active, "approve", **target(pending))
        approved = current(active, plan)
        assert approved["status"] == "APPROVED"
        assert approved["requested_at"] == pending["at"]
        assert operations.handle(active, "review-request", args, agent) == first
        assert current(active, plan) == approved
    with store.authority(root) as active:
        assert current(active, plan) == approved
        with pytest.raises(Problem, match="REVIEW_CHANGED"):
            write(active, "enqueue", **target(pending))
        with pytest.raises(Problem, match="REVIEW_CHANGED"):
            grant(active, pid, "submit", **target(pending))
        submit = grant(active, pid, "submit", **target(approved))
        write(active, "revoke", grant=agent)
        with pytest.raises(Problem, match="GRANT_REVOKED"):
            operations.handle(active, "review-request", args, agent)
        item = write(active, "enqueue", actor=submit, **target(approved))["tasks"][0]
        assert item["state"] == "QUEUED" and item["plan"] == plan["id"]
        actual = current(active, plan)
        assert actual["status"] == "CONSUMED" and actual["expires"] == approved["expires"]
        with pytest.raises(Problem, match="ALREADY_CONSUMED"):
            close(active, approved, "WITHDRAW")
        assert counts(active)[3] == 1
    with store.authority(root) as active:
        assert current(active, plan) == actual


@pytest.mark.parametrize("sent", [False, True])
@pytest.mark.parametrize("approved", [False, True])
def test_close_is_final_and_new_draft_independent(service, sent, approved):
    pid = project(service)
    actor = grant(service, pid, "execute")
    original = draft(service, pid, actor=actor)
    plan = approval(original)
    pending = request_review(service, original, actor) if sent else current(service, original)
    roles = ["operator", actor]
    if approved:
        write(service, "approve", **target(pending))
        roles.append(grant(service, pid, "submit", **plan))
    view = current(service, original)
    invalid = "DECLINE" if approved else "WITHDRAW"
    with pytest.raises(Problem, match="REVIEW_CONFLICT"):
        close(service, view, invalid)
    reason = "CAPACITY" if approved else "DUPLICATE"
    decision = "WITHDRAW" if approved else "DECLINE"
    args = dict(**target(view), reason=reason, decision=decision, request=identity.new_id())
    result = operations.handle(service, "review-close", args)
    done = current(service, original)
    assert result == dict(review=done)
    assert done["status"] == ("WITHDRAWN" if approved else "DECLINED")
    assert done["reason"] == reason and done["expires"] is None
    assert done["intent"] == ("SWEEP" if sent else None)
    assert done["revision"] > view["revision"]
    before = counts(service)
    assert operations.handle(service, "review-close", args) == result
    with pytest.raises(Problem, match="REQUEST_CONFLICT"):
        operations.handle(service, "review-close", dict(args, reason="OTHER"))
    with pytest.raises(Problem, match="REVIEW_CLOSED"):
        write(service, "approve", **plan)
    with pytest.raises(Problem, match="REVIEW_CLOSED"):
        close(service, done, decision)
    with pytest.raises(Problem, match="REVIEW_CLOSED"):
        request_review(service, original, actor)
    with pytest.raises(Problem, match="REVIEW_CLOSED"):
        grant(service, pid, "submit", **plan)
    for peer in roles:
        with pytest.raises(Problem, match="REVIEW_CLOSED"):
            write(service, "enqueue", actor=peer, **plan)
        row = listing(service, peer, plan=original["id"])["items"][0]
        assert row["state"] == done["status"] and row["review"] == done
        assert "runtime" not in row or peer == "operator"
    assert counts(service) == before and before[3] == 0
    alternative = draft(service, pid)
    assert original["digest"] != alternative["digest"]
    assert current(service, alternative)["status"] == "DRAFT"


def test_renewal_before_stale_withdrawal_keeps_new_decision(service, monkeypatch):
    pid = project(service)
    original = draft(service, pid)
    with monkeypatch.context() as patched:
        patched.setattr(operations, "expiry", lambda _: "2000-01-01T00:00:00+00:00")
        write(service, "approve", **approval(original))
    expired = current(service, original)
    assert expired["status"] == "EXPIRED"
    assert not listing(service, review_state="APPROVED")["items"]
    assert listing(service, review_state="EXPIRED")["items"][0]["review"] == expired
    write(service, "approve", **target(expired))
    assert current(service, original)["status"] == "APPROVED"
    with pytest.raises(Problem, match="REVIEW_CHANGED"):
        close(service, expired, "WITHDRAW")
    with pytest.raises(Problem, match="REVIEW_CHANGED"):
        write(service, "enqueue", **target(expired))
    assert close(service, current(service, original), "WITHDRAW")["status"] == "WITHDRAWN"


def test_filter_before_paging_and_exact_project_can_see_no_other_plans(service):
    pid = project(service)
    unrelated = project(service, "另一项目")
    peer = grant(service, pid, "read")
    mine = []
    for i in range(8):
        plan = draft(service, pid, seeds=[i])
        request_review(service, plan)
        if i % 3:
            mine.append(plan["id"])
        else:
            close(service, current(service, plan))
        other = draft(service, unrelated, seeds=[i])
        request_review(service, other)
    cursor = {}
    found = []
    while True:
        page = listing(service, peer, limit=2, review_state="REQUESTED", **cursor)
        assert all(
            p["review"]["status"] == "REQUESTED" and p["project"] == pid for p in page["items"]
        )
        found.extend(p["id"] for p in page["items"])
        if page["next"] is None:
            break
        cursor["before"] = page["next"]
    assert found == mine[::-1]
    assert listing(service, peer, plan=other["id"]) == dict(items=[], next=None)
    assert not listing(service, peer, plan=mine[0], review_state="DECLINED")["items"]
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        listing(service, peer, project=unrelated)
    for bad in [
        dict(review_state=[]),
        dict(review_state="CLOSED"),
        dict(plan=None),
        dict(limit=True),
    ]:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            listing(service, peer, **bad)


@pytest.mark.parametrize(
    "change",
    [
        {"revision": False},
        {"revision": 0},
        {"revision": 2**53},
        {"revision": 1.0},
        {"revision": "3"},
        {"intent": None},
        {"intent": "sweep"},
        {"intent": "UNKNOWN"},
        {"reason": "SCOPE"},
        {"path": "example"},
    ],
)
def test_bad_request_cannot_change_history(service, change):
    plan = draft(service, project(service))
    view = current(service, plan)
    args = {**target(view), "intent": "SWEEP", **change}
    before = counts(service)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        write(service, "review-request", **args)
    assert counts(service) == before


def test_wrong_reason_decision_digest_or_write_scope(service):
    pid = project(service)
    plan = draft(service, pid)
    view = current(service, plan)
    args = dict(**target(view), decision="DECLINE", reason="CAPACITY")
    roles = [grant(service, pid, role) for role in ("read", "prepare", "execute")]
    for peer in roles:
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            write(service, "review-close", actor=peer, **args)
    before = counts(service)
    for changes in [
        dict(reason=""),
        dict(decision=None),
        dict(reason=["OTHER"]),
        dict(decision={}),
        dict(actor_id="operator"),
    ]:
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            write(service, "review-close", **{**args, **changes})
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        write(service, "review-close", **dict(args, digest="a" * 64))
    assert counts(service) == before


def test_closure_independent_of_current_environment(service, monkeypatch):
    from labmoor.controller import continuation

    plan = draft(service, project(service))
    monkeypatch.setattr(continuation, "runtime", lambda: "1" * 64)
    with pytest.raises(Problem, match="RUNTIME_CHANGED"):
        request_review(service, plan)
    assert close(service, current(service, plan))["status"] == "DECLINED"


def test_withdrawal_competes_with_consumption_without_signalling_tasks(service):
    pid = project(service)
    acting = grant(service, pid, "execute")
    write(service, "pause")

    def compete(action, barrier, view):
        barrier.wait(timeout=10)
        try:
            if action == "close":
                return close(service, view, "WITHDRAW")["status"]
            write(service, "enqueue", actor=acting, **target(view))
            return "CONSUMED"
        except Problem as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        for i in range(12):
            plan = draft(service, pid, seeds=[i], rates=[1, 2])
            write(service, "approve", **approval(plan))
            view = current(service, plan)
            before = counts(service)
            barrier = Barrier(2)
            calls = [workers.submit(compete, a, barrier, view) for a in ("close", "enqueue")]
            outcomes = [c.result(timeout=10) for c in calls]
            actual = counts(service)
            assert actual[0] == before[0] and actual[4] == before[4] + 1
            if current(service, plan)["status"] == "CONSUMED":
                assert outcomes == ["ALREADY_CONSUMED", "CONSUMED"]
                assert actual[2] == before[2] and actual[3] == before[3] + 2
            else:
                assert outcomes == ["WITHDRAWN", "REVIEW_CLOSED"]
                assert actual[2] == before[2] + 1 and actual[3] == before[3]
    assert all(t["state"] == "QUEUED" for t in operations.handle(service, "tasks", {})["items"])


def test_action_rolls_back_at_receipt_boundary(service, monkeypatch):
    plan = draft(service, project(service))
    write(service, "approve", **approval(plan))
    view = current(service, plan)
    before = counts(service)
    original = store.event

    def reject(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError("synthetic write interruption")

    with monkeypatch.context() as patched:
        patched.setattr(store, "event", reject)
        with pytest.raises(OSError):
            close(service, view, "WITHDRAW")
    assert counts(service) == before and current(service, plan) == view
    assert close(service, view, "WITHDRAW")["status"] == "WITHDRAWN"


def test_twice_restored_close_is_final_pending_does_not_execute(root, tmp_path):
    with store.authority(root) as active:
        pid = project(active)
        actor = grant(active, pid, "execute")

        def proposed():
            item = draft(active, pid, actor=actor)
            return item, request_review(active, item, actor, intent="REPLICATION")

        pending, present = proposed()
        denied, first = proposed()
        declined = close(active, first)
        stopped, second = proposed()
        write(active, "approve", **target(second))
        withdrawn = close(active, current(active, stopped), "WITHDRAW")
        other, third = proposed()
        write(active, "approve", **target(third))
        old = current(active, other)
    for index in (1, 2):
        before = tree(root.home)
        file = tmp_path / f"资料{index}.lmb"
        dest = tmp_path / f"恢复 {index}"
        archive = backup.export(root.home, file)
        assert backup.verify(file, archive["sha256"]) == archive
        rehearsal = backup.restore(dest, file, archive["sha256"], dry_run=True)
        assert not dest.exists()
        restored = backup.restore(dest, file, archive["sha256"], dry_run=False)
        assert restored["reset_approvals"] == rehearsal["reset_approvals"] == int(index == 1)
        assert restored["revoked"] == int(index == 1)
        assert tree(root.home) == before
        root = identity.load(dest)
        with store.authority(root) as active:
            assert current(active, pending) == present
            assert current(active, denied) == declined
            assert current(active, stopped) == withdrawn
            assert current(active, other)["status"] == "DRAFT"
            assert counts(active)[3:] == (0, 0)
            assert operations.handle(active, "health", {})["mode"] == "PAUSED"
            with pytest.raises(Problem, match="GRANT_REVOKED"):
                listing(active, actor)
            for view in [declined, withdrawn]:
                with pytest.raises(Problem, match="REVIEW_CLOSED"):
                    write(active, "approve", **target(view))
            with pytest.raises(Problem, match="REVIEW_CHANGED"):
                write(active, "approve", **target(old))
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                write(active, "approve", **approval(pending))


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM review_actions",
        "UPDATE review_actions SET prior=1",
        "UPDATE review_actions SET selection='REPLICATION'",
        "UPDATE events SET stamp='bad' WHERE kind='REVIEW_REQUESTED'",
        "UPDATE events SET state='DRAFT' WHERE kind='REVIEW_REQUESTED'",
        "UPDATE events SET actor='operator' WHERE kind='REVIEW_REQUESTED'",
        "UPDATE events SET evidence='bad' WHERE kind='DRAFT'",
    ],
)
def test_audit_failure_blocks_writes_reopen_and_export(root, tmp_path, damage):
    with store.authority(root) as active:
        pid = project(active)
        actor = grant(active, pid, "prepare")
        plan = draft(active, pid, actor=actor)
        view = request_review(active, plan, actor)
        with active.transaction(write=True) as db:
            db.execute(damage)
        before = counts(active)
        with pytest.raises(Problem, match="REVIEW_DAMAGED"):
            current(active, plan)
        with pytest.raises(Problem, match="REVIEW_DAMAGED"):
            write(active, "approve", **target(view))
        assert counts(active) == before
    with pytest.raises(Problem), store.authority(root):
        pytest.fail("inconsistent decision accepted")
    output = tmp_path / "blocked.lmb"
    with pytest.raises(Problem):
        backup.export(root.home, output)
    assert not output.exists()


def test_semantically_impossible_closure_refused_even_after_resealing(root):
    with store.authority(root) as active:
        pid = project(active)
        plan = draft(active, pid)
        prior = current(active, plan)
        latest = close(active, prior)
        seq = latest["revision"]
        with active.transaction(write=True) as db:
            kind = "APPROVAL_WITHDRAWN"
            mark = review_history.seal(plan, "operator", kind, prior["revision"], latest["reason"])
            db.execute(
                "UPDATE events SET kind=?, state='WITHDRAWN',evidence=? WHERE seq=?",
                (kind, mark, seq),
            )
            previous = db.execute("SELECT stamp FROM events WHERE seq=?", (seq - 1,)).fetchone()[0]
            row = db.execute("SELECT * FROM events WHERE seq=?", (seq,)).fetchone()
            db.execute(
                "UPDATE events SET stamp=? WHERE seq=?", (digest([previous, *row[:-1]]), seq)
            )
            assert store.integrity(db) == seq
        with pytest.raises(Problem, match="REVIEW_DAMAGED"):
            current(active, plan)
    with closing(store.connect(root.db)) as db, pytest.raises(Problem, match="REVIEW_DAMAGED"):
        store.verify(db)


def test_decision_time_is_evaluated_once_per_page(service, monkeypatch):
    pid = project(service)
    for seed in range(5):
        item = draft(service, pid, seeds=[seed])
        write(service, "approve", **approval(item))
    before = counts(service)
    calls = []

    def now():
        calls.append(None)
        return "2045-01-01T00:00:00+00:00" if len(calls) == 1 else "2000-01-01T00:00:00+00:00"

    monkeypatch.setattr(codec, "now", now)
    page = listing(service, review_state="EXPIRED", limit=50)
    assert len(calls) == 1 and len(page["items"]) == 5
    assert all(p["review"]["status"] == "EXPIRED" for p in page["items"])
    assert counts(service) == before and len(encode(page)) < 131072


def test_diagnostics_and_projection_agree_for_all_states(service, monkeypatch):
    pid = project(service)
    plans = [draft(service, pid, seeds=[i]) for i in range(7)]
    request_review(service, plans[1])
    for i in (2, 4, 6):
        write(service, "approve", **approval(plans[i]))
    with monkeypatch.context() as patched:
        patched.setattr(operations, "expiry", lambda _: "2000-01-01T00:00:00+00:00")
        write(service, "approve", **approval(plans[3]))
    write(service, "enqueue", **approval(plans[4]))
    close(service, request_review(service, plans[5]))
    close(service, current(service, plans[6]), "WITHDRAW", "SCOPE")
    before = counts(service)
    for plan, state in zip(plans, review_history.STATES, strict=True):
        page = listing(service, review_state=state)
        assert [item["id"] for item in page["items"]] == [plan["id"]]
    info = operations.handle(service, "diagnostics", {})["diagnostics"]
    totals = info["queue"]
    assert totals["plans"] == dict(
        DRAFT=2, APPROVED=2, CONSUMED=1, DECLINED=1, WITHDRAWN=1, UNKNOWN=0
    )
    assert totals["requested_reviews"] == totals["expired_approvals"] == 1
    assert counts(service) == before
    for token in [pid, *[plan["id"] for plan in plans], "SCOPE", "SWEEP", "PARAMETERS"]:
        assert token.encode() not in encode(info)
    store.verify(service.db)


@pytest.mark.parametrize(
    "change", ["intent", "revision", "kind", "body", "duplicate", "requested_at"]
)
def test_review_receipts_replay_original_decision_and_inputs(service, change):
    key = project(service)
    plan = draft(service, key)
    req = identity.new_id()
    args = dict(request=req, **target(current(service, plan)), intent="BASELINE")
    original = operations.handle(service, "review-request", args)
    decline = close(service, original["review"], reason="CAPACITY")
    assert operations.handle(service, "review-request", args) == original
    store.verify(service.db)
    db = service.db
    row = db.execute("SELECT * FROM requests WHERE request=?", (req,)).fetchone()
    action = row["action"]
    stamp = row["args_digest"]
    response = original
    if change == "intent":
        response["review"]["intent"] = "SWEEP"
    elif change == "revision":
        response["review"]["revision"] = decline["revision"]
    elif change == "kind":
        action = "review-close"
    elif change == "body":
        stamp = digest([action, dict(**target(original["review"]), intent="BASELINE")])
    elif change == "requested_at":
        response["review"]["requested_at"] = None
    actor = row["actor"]
    if change == "duplicate":
        another = identity.new_id()
        db.execute(
            "INSERT INTO requests VALUES(?,?,?,?,?,?)",
            (
                actor,
                another,
                action,
                stamp,
                encode(response),
                digest([actor, another, stamp, response]),
            ),
        )
    else:
        db.execute(
            "UPDATE requests SET action=?,args_digest=?,response=?,stamp=? WHERE request=?",
            (action, stamp, encode(response), digest([actor, req, stamp, response]), req),
        )
        with pytest.raises(Problem, match="REQUEST_CHANGED|REQUEST_CONFLICT"):
            operations.handle(service, "review-request", args)
    with pytest.raises(Problem, match="REQUEST_CHANGED"):
        store.verify(service.db)
