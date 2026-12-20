"""Synthetic controller and local operator only. Model access cannot mint a decision."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_agent_briefs import sample
from test_agent_live import ask, denied, options, share
from test_research_cli import call as cli
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_workbench_http import action, auth, call
from test_workbench_http import live as browser

from labmoor import state, transport
from labmoor.agent import grants, inbox, live, receipts
from labmoor.private import Problem, encode
from labmoor.research import actions, drafts, offline, provenance, records, workspace
from labmoor.workbench.service import Service


def card(app, key):
    data = app.handle("agent-inbox", dict(page=0))
    assert key.encode() not in encode(data) and not data["problems"]
    return next(row for row in data["items"] if row["share"] == receipts.handle(key))


def decision(row):
    return {k: row[k] for k in ("id", "digest")}


def test_multicore_drafts_keep_original_ceiling(peer):
    peer.input["cpu"] = 4
    run = sample(peer)
    key = share(peer.home, [run], prepare=True)
    assert ask(peer, key, "validate", run=1)["budget"]["cpu"] == 4
    draft = ask(peer, key, "create_draft", run=1, budget=dict(cpu=3))
    assert draft["items"][0]["budget"]["cpu"] == 3
    denied(peer.home, key, "create_draft", "BUDGET_EXCEEDED", run=1, budget=dict(cpu=5))
    assert peer.commands.count("submit") == 1


@pytest.mark.parametrize("seconds", [0, 86400])
def test_unlimited_is_never_a_decrease_from_a_finite_budget(peer, seconds):
    peer.input["seconds"] = seconds
    key = share(peer.home, [sample(peer)], prepare=True)
    assert ask(peer, key, "validate", run=1)["budget"]["seconds"] == seconds
    created = ask(peer, key, "create_draft", run=1, budget=dict(seconds=7201))
    assert created["items"][0]["budget"]["seconds"] == 7201
    if seconds:
        for value in (0, seconds + 1):
            denied(
                peer.home, key, "create_draft", "BUDGET_EXCEEDED", run=1, budget=dict(seconds=value)
            )
    else:
        unbounded = ask(peer, key, "create_draft", run=1, budget=dict(seconds=0))
        assert unbounded["items"][0]["budget"]["seconds"] == 0
    assert peer.commands.count("submit") == 1


def test_grant_choice_and_discovery_do_not_upgrade_a_read_only_key(peer, capsys):
    run = sample(peer)
    old = share(peer.home, [run])
    assert grants.load(peer.home, old)["version"] == 1
    args = [
        "share",
        "--run",
        run,
        "--host",
        peer.host.id,
        "--project",
        "example",
        "--metrics",
        "--log",
        run,
        "--prepare",
        "--request",
    ]
    review = cli(capsys, peer.home, *args)["sharing"]
    assert review["preview"]["prepare"] and review["preview"]["request"]
    check = ["--confirm", review["confirm"]]
    assert (
        cli(capsys, peer.home, *args[:-1], *check, status=3)["error"]["code"] == "REVIEW_REQUIRED"
    )
    key = cli(capsys, peer.home, *args, *check)["sharing"]["share"]
    tools = live.definitions(peer.home, key, True)
    assert len(tools) == 22 and len(encode(tools)) < 59000
    writes = {r["name"] for r in tools if not r["annotations"]["readOnlyHint"]}
    assert writes == {
        "labmoor_create_draft",
        "labmoor_create_variants",
        "labmoor_request_status",
        "labmoor_request_sync",
    }
    for name in writes | {
        "labmoor_approve",
        "labmoor_revoke",
        "labmoor_command",
        "labmoor_cancel",
        "labmoor_submit",
    }:
        denied(peer.home, old, name.removeprefix("labmoor_"), "NOT_SHARED", run=1)
    with pytest.raises(Problem, match="INVALID_SHARE"):
        grants.review(peer.home, **options([], hosts=[peer.host.id], prepare=True), confirm=None)
    assert not ask(peer, old, "scope")["request"] and ask(peer, key, "scope")["prepare"]


def test_frozen_preparations_and_placement_do_not_touch_working_source_or_send(peer):
    home = peer.home
    run = sample(peer)
    key = share(home, [run], hosts=[peer.host.id], prepare=True)
    app = Service(home)
    before = list(peer.commands)
    with offline.view(home) as db:
        base, entry = records.load(db, run)
        plans = db.execute("SELECT count(*) FROM research_plans").fetchone()
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
    ):
        with patch.object(records, "transaction", side_effect=AssertionError):
            checked = ask(peer, key, "validate", run=1)
            assert checked["snapshot"] == "VERIFIED" and checked["files"] == 1
            assert checked["budget"]["seconds"] == 30
            choice = ask(peer, key, "preview_placement", run=1, budget=dict(seconds=22))
            assert choice["items"][0]["host"] == 1
        with offline.view(home) as db:
            assert db.execute("SELECT count(*) FROM research_plans").fetchone() == plans
        created = ask(peer, key, "create_draft", run=1)
        assert created["items"][0]["state"] == "DRAFT" and created["remaining"] == 7
        assert (
            ask(peer, key, "create_draft", run=1, budget=dict(seconds=30))["items"]
            == created["items"]
        )
        batch = ask(
            peer, key, "create_variants", run=1, budgets=[{}, dict(seconds=20), dict(seconds=10)]
        )
        assert batch["remaining"] == 5
        assert [d["draft"] for d in batch["items"]] == [1, 2, 3]
        with offline.view(home) as db:
            assert records.load(db, run) == (base, entry)
            assert db.execute("SELECT count(*) FROM research_runs").fetchone() == (1,)
            selected = card(app, key)["drafts"]
            for row in selected:
                plan = records.plan(db, row["plan"])
                assert (
                    provenance.local(plan)
                    and plan["run"] != run
                    and plan["attempt"] != base["attempt"]
                )
                assert (
                    plan["snapshot"] == base["snapshot"]
                    and plan["prior"]["source"]["mode"] == "frozen"
                )
                assert plan["settings"]["argv"] == base["settings"]["argv"]
        drafts.change(home, "withdraw", plan["id"], records.plan_digest(plan))
        assert ask(peer, key, "list_drafts")["items"][-1]["state"] == "CLOSED"
        assert (
            ask(peer, key, "create_draft", run=1, budget=dict(seconds=10))["items"][0]["state"]
            == "CLOSED"
        )
    assert peer.commands == before


def test_oversized_draft_batch_is_atomic_and_untrusted_arguments_refused(peer):
    run = sample(peer)
    home = peer.home
    key = share(home, [run], prepare=True)
    denied(home, key, "request_status", "NOT_SHARED", run=1)
    denied(home, key, "preview_placement", "NOT_SHARED", run=1)
    for budget in (
        dict(cpu=True),
        dict(gpu_count=1),
        dict(seconds=-1),
        dict(argv=["id"]),
        dict(memory_mib="128"),
    ):
        denied(home, key, "create_draft", "INVALID_ARGUMENTS", run=1, budget=budget)
    denied(home, key, "validate", "BUDGET_EXCEEDED", run=1, budget=dict(seconds=31))
    denied(home, key, "create_variants", "DUPLICATE_VARIANT", run=1, budgets=[{}, dict(seconds=30)])
    for start in (1, 4):
        ask(
            peer, key, "create_variants", run=1, budgets=[dict(seconds=start + i) for i in range(3)]
        )
    denied(
        home,
        key,
        "create_variants",
        "SHARE_LIMIT",
        run=1,
        budgets=[dict(seconds=i) for i in range(7, 10)],
    )
    assert ask(peer, key, "list_drafts")["remaining"] == 2
    with offline.view(home) as db:
        assert db.execute("SELECT count(*) FROM research_plans").fetchone() == (7,)
    with records.transaction(home) as db:
        db.execute("UPDATE audit SET outcome='{}' WHERE operation=?", (receipts.DRAFT,))
    denied(home, key, "list_drafts", "LOCAL_UNAVAILABLE")
    assert inbox.listing(home, 0)["problems"] == 1


def test_one_paired_decision_preserves_original_attempt_and_fence(peer):
    run = begin(peer)
    home = peer.home
    key = share(home, [run], request=True)
    before = list(peer.commands)
    denied(home, key, "create_draft", "NOT_SHARED", run=1)
    with patch.object(transport, "_run", side_effect=AssertionError):
        first = ask(peer, key, "request_status", run=1)
        assert first["remaining"] == 7 and first["item"]["state"] == "PENDING"
        assert ask(peer, key, "request_status", run=1)["item"] == first["item"]
        denied(home, key, "request_status", "INVALID_ARGUMENTS", run=1, host=1)
    with browser(home) as app:
        assert call(app, body=dict(action="agent-inbox", args=dict(page=0)))[0] == 401
        token = auth(app)
        page = action(app, token, "agent-inbox", page=0)
        assert key.encode() not in encode(page) and page["items"][0]["runs"] == [run]
        args = dict(share=page["items"][0]["share"], number=1)
        review = action(app, token, "agent-review", **args)
        other = Service(home)
        replay = other.handle("agent-review", args)
        assert review["run"] == run and review["operation"] == "status" and review["agent"] == args
        assert peer.commands == before
        result = action(app, token, "approve", **decision(review))
        assert result["applied"] and result["attempt"] == review["attempt"]
        with pytest.raises(Problem, match="APPROVAL_CLOSED"):
            other.handle("approve", decision(replay))
        assert ask(peer, key, "list_requests")["items"][0]["state"] == "RETURNED"
    assert len(peer.commands) == len(before) + 2
    with offline.view(home) as db:
        assert db.execute("SELECT count(*) FROM research_decisions").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM research_runs").fetchone() == (1,)


def test_sync_proposal_requires_the_selected_object_and_separate_log_scope(peer):
    run = begin(peer)
    finish(peer, run)
    home = peer.home
    key = share(home, [run], request=True)
    denied(home, key, "request_sync", "NOT_SHARED", run=1, object=1)
    denied(home, key, "request_sync", "SYNC_UNAVAILABLE", run=1, object=4)
    denied(home, key, "request_sync", "NOT_SHARED", run=1, object=5)
    denied(home, key, "request_sync", "INVALID_ARGUMENTS", run=1, object=2, destination="x")
    result = ask(peer, key, "request_sync", run=1, object=3)
    assert result["item"]["operation"] == "sync"
    app = Service(home)
    args = dict(share=receipts.handle(key), number=1)
    review = app.handle("agent-review", args)
    assert review["names"] == ["metrics.json"]
    app.handle("approve", decision(review))
    denied(home, key, "request_sync", "SYNC_UNAVAILABLE", run=1, object=3)
    other = share(home, [run], request=True, logs=[run])
    assert ask(peer, other, "request_sync", run=1, object=2)["item"]["object"] == 2
    assert len(ask(peer, key, "list_requests")["items"]) == 1


@pytest.mark.parametrize("condition", ["revoked", "expired", "declined", "changed", "ambiguous"])
def test_review_closes_on_revoke_deadline_rejection_state_change_or_uncertainty(peer, condition):
    home = peer.home
    run = begin(peer)
    key = share(home, [run], request=True)
    app = Service(home)
    ask(peer, key, "request_status", run=1)
    args = dict(share=receipts.handle(key), number=1)
    shown = app.handle("agent-review", args)
    if condition == "revoked":
        app.handle("agent-revoke", dict(share=args["share"]))
        assert card(app, key)["state"] == "CLOSED"
    elif condition == "declined":
        app.handle("agent-decline", args)
    elif condition == "changed":
        finish(peer, run)
    before = list(peer.commands)
    skip = 100 if condition == "expired" else 0
    with (
        patch.object(state, "now", return_value=state.now() + timedelta(seconds=skip)),
        patch.object(actions, "perform", side_effect=Problem("TRANSPORT_UNCERTAIN", 3)) as send,
    ):
        with pytest.raises(Problem) as exc:
            app.handle("approve", decision(shown))
        assert (
            exc.value.code
            == {
                "revoked": "SHARE_CLOSED",
                "declined": "APPROVAL_CLOSED",
                "expired": "APPROVAL_CLOSED",
                "changed": "REVIEW_REQUIRED",
                "ambiguous": "TRANSPORT_UNCERTAIN",
            }[condition]
        )
        assert send.call_count == int(condition == "ambiguous")
        if condition == "ambiguous":
            assert ask(peer, key, "list_requests")["items"][0]["state"] == "CHECK_REQUIRED"
            with pytest.raises(Problem, match="APPROVAL_CLOSED"):
                app.handle("agent-review", args)
    assert before == peer.commands


def test_controller_lock_and_ordered_budget_cannot_be_bypassed(peer):
    from labmoor.research import access

    run = begin(peer)
    home = peer.home
    key = share(home, [run], request=True, prepare=True)
    app = Service(home)
    before = list(peer.commands)
    with access.writer(home):
        denied(home, key, "request_status", "CONTROLLER_BUSY", run=1)
        denied(home, key, "create_draft", "CONTROLLER_BUSY", run=1)
    denied(home, key, "create_draft", "SNAPSHOT_UNAVAILABLE", run=1)
    for index in range(1, 9):
        item = ask(peer, key, "request_status", run=1)
        assert item["item"]["number"] == index and item["remaining"] == 8 - index
        app.handle("agent-decline", dict(share=receipts.handle(key), number=index))
    denied(home, key, "request_status", "SHARE_LIMIT", run=1)
    assert before == peer.commands
    with offline.view(home) as db:
        assert not db.execute(
            "SELECT 1 FROM audit WHERE outcome LIKE ?", ("%" + key + "%",)
        ).fetchone()


def test_shorter_share_deadline_and_missing_receipts_do_not_extend_review(peer):
    run = begin(peer)
    key = share(peer.home, [run], request=True, minutes=1)
    grant = grants.load(peer.home, key)
    item = ask(peer, key, "request_status", run=1)["item"]
    assert item["expires"] == grant["expires"]
    app = Service(peer.home)
    args = dict(share=receipts.handle(key), number=1)
    first = app.handle("agent-review", args)
    with patch.object(state, "now", return_value=state.now() + timedelta(seconds=61)):
        denied(peer.home, key, "list_requests", "SHARE_EXPIRED")
        with pytest.raises(Problem, match="SHARE_EXPIRED"):
            app.handle("agent-review", args)
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM audit WHERE operation=?", (receipts.REQUEST,))
    with pytest.raises(Problem):
        app.handle("approve", decision(first))
    assert card(app, key)["requests"] == []


def test_recovery_inbox_pages_and_no_cross_grant_replay(peer):
    run = sample(peer)
    keys = [share(peer.home, [run], prepare=True, request=True) for _ in range(5)]
    app = Service(peer.home)
    first = app.handle("agent-inbox", dict(page=0))
    second = app.handle("agent-inbox", dict(page=1))
    assert len(first["items"]) == 4 and first["more"] and not second["more"]
    assert len({r["share"] for r in first["items"] + second["items"]}) == 5
    grant = keys[-1]
    ask(peer, grant, "create_draft", run=1)
    args = dict(share=receipts.handle(grant), number=1)
    plan = app.handle("agent-draft", args)
    assert not plan["ready"] and plan["local_source"]["mode"] == "frozen"
    with pytest.raises(Problem):
        app.handle("agent-draft", dict(args, share=receipts.handle(keys[0])))
    with pytest.raises(Problem):
        app.handle("agent-revoke", dict(share=grant))
    with pytest.raises(Problem):
        app.handle("agent-draft", dict(args, number=True))
    ask(peer, grant, "request_status", run=1)
    with records.transaction(peer.home) as db:
        db.execute(
            "UPDATE audit SET subject=? WHERE operation=?",
            (receipts.handle(keys[0]), receipts.REQUEST),
        )
    denied(peer.home, keys[0], "list_requests", "AGENT_HISTORY")
