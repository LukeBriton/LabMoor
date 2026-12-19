"""Offline draft management never moves authority between plans or alters a Run."""

import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_actions import approved
from test_research_cli import call
from test_research_control import peer as peer
from test_research_provenance import completed, current_file

from labmoor import state, transport
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest
from labmoor.research import access, actions, control, drafts, records, variants, views
from labmoor.workbench.service import Service


@pytest.mark.parametrize("op", ["replan", "withdraw"])
def test_outstanding_approval_and_grant_cannot_cross_closure(peer, op):
    home = peer.home
    source, confirm, grant = peer.prepare()
    args = dict(plan=source["id"], confirm=confirm)
    app = Service(home)
    pending = app.handle("review", dict(operation="launch", params=args))
    start = list(peer.commands)
    changed = app.handle(op, args)
    assert changed["closed"] == source["id"]
    with pytest.raises(Problem, match="PLAN_CLOSED"):
        app.handle("approve", dict(id=pending["id"], digest=pending["digest"]))
    with pytest.raises(Problem, match="PLAN_CLOSED"):
        actions.preview(home, "launch", args)
    with pytest.raises(Problem, match="PLAN_CLOSED"):
        control.apply(home, source["id"], confirm, grant)
    with pytest.raises(Problem, match="PLAN_CLOSED"):
        app.handle(op, args)
    with pytest.raises(Problem, match="PLAN_CLOSED"):
        variants.prepare(home, source["id"], confirm, 1, ["new", "other"])
    assert peer.commands == start
    with records.transaction(home) as db:
        assert not records.keys(db) and records.plan(db, source["id"]) == source
        row = db.execute("SELECT digest,body FROM research_plan_closures").fetchone()
        assert row[0] == digest(decode(row[1]))
        assert decode(row[1])["action"] == op
    if op == "withdraw":
        assert changed["plan"] is None
        assert not drafts.listing(home)["plans"]
        return
    new = changed["plan"]
    assert new["previous_plan"] == source["id"]
    assert new["snapshot"] == source["snapshot"] and new["input"] == source["input_identity"]
    assert all(new[k] != source[k] for k in ("id", "attempt", "run"))
    assert [p["id"] for p in views.index(home)["plans"]] == [new["id"]]
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        control.apply(home, new["id"], new["confirm"], grant)
    assert peer.commands == start
    result = approved(home, "launch", dict(plan=new["id"], confirm=new["confirm"]))
    assert result["attempt"] == new["attempt"] and peer.commands.count("submit") == 1
    assert not drafts.listing(home)["plans"]


def test_expired_waiting_plan_is_reassessed_offline_using_latest_observations(peer, capsys):
    home = peer.home
    with patch.object(transport, "_run") as ssh:
        past = (state.now() - timedelta(seconds=130)).isoformat()
        access.keep(
            home,
            peer.host,
            "system",
            peer.binding,
            dict(cpu=4, memory_mib=8192, gpus=None),
            at=past,
        )
        original = control.prepare(home, peer.input)
        assert not original["ready"]
        now = state.now() + timedelta(minutes=6)
        with (
            patch.object(state, "now", return_value=now),
            patch.object(codec, "now", return_value=now.isoformat()),
        ):
            assert not views.index(home)["plans"]
            drafts_page = call(capsys, home, "drafts")["drafts"]
            row = drafts_page["plans"][0]
            assert row["expired"] and not row["can_launch"]
            peer.update()
            result = call(capsys, home, "replan", "--plan", row["id"], "--confirm", row["confirm"])
            assert result["plan"]["ready"] and result["plan"]["can_launch"]
            new = result["plan"]
            closed = call(
                capsys, home, "withdraw", "--plan", new["id"], "--confirm", new["confirm"]
            )
            assert closed["closed"] == new["id"] and closed["plan"] is None
        ssh.assert_not_called()


def test_frozen_source_and_variant_preserved(peer):
    sealed = completed(peer)
    home = peer.home
    app = Service(home)
    parent = app.handle("plan", dict(settings=sealed["settings"], baseline=sealed["source"]))
    combo = app.handle(
        "variants",
        dict(plan=parent["id"], confirm=parent["confirm"], position=1, values=["a", "b"]),
    )
    current_file(peer).write_text("print('different')")
    first = combo["plans"][0]
    revision = app.handle("replan", dict(plan=first["id"], confirm=first["confirm"]))["plan"]
    assert first["variant"] == revision["variant"] and revision["settings"] == first["settings"]
    assert revision["baseline"] == first["baseline"] and first["snapshot"] == revision["snapshot"]
    assert peer.commands.count("submit") == 1


@pytest.mark.parametrize("mode", ["preparing", "unknown", "running", "unsent", "finished"])
def test_no_plan_transition_for_existing_run(peer, mode):
    home = peer.home
    if mode == "finished":
        ref = completed(peer)["source"]
        key, confirm = ref["plan"], ref["confirm"]
    else:
        plan, confirm, grant = peer.prepare()
        key = plan["id"]
        if mode in {"preparing", "unsent"}:
            with access.writer(home):
                control.reservation(home, key, confirm, grant)
            if mode == "unsent":
                control.abandon_unsent(home, plan["run"])
        elif mode == "unknown":
            peer.mode = "lose-submit"
            with pytest.raises(Problem):
                control.apply(home, key, confirm, grant)
        else:
            control.apply(home, key, confirm, grant)
    assert not drafts.listing(home)["plans"]
    with patch.object(transport, "_run") as run:
        for op in ("withdraw", "replan"):
            with pytest.raises(Problem, match="PLAN_USED"):
                drafts.change(home, op, key, confirm)
        run.assert_not_called()


def test_origin_drift_lock_and_transaction_rollback(peer):
    plan, confirm, _ = peer.prepare()
    home = peer.home
    args = (home, "replan", plan["id"], confirm)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        drafts.change(home, "withdraw", plan["id"], digest("wrong"))
    with access.writer(home), pytest.raises(Problem, match="CONTROLLER_BUSY"):
        drafts.change(*args)
    with (
        patch.object(views, "preview", side_effect=Problem("INTERRUPTED")),
        pytest.raises(Problem, match="INTERRUPTED"),
    ):
        drafts.change(*args)
    current_file(peer).write_text("print('drift')")
    with pytest.raises(Problem, match="DRAFT_CHANGED"):
        drafts.change(*args)
    assert [p["id"] for p in drafts.listing(home)["plans"]] == [plan["id"]]


def test_paging_stable_under_new_insertions_and_closure(peer):
    home = peer.home
    with patch.object(drafts, "PAGE", 2):
        plans = [control.prepare(home, dict(peer.input, argv=[str(i)])) for i in range(5)]
        first = drafts.listing(home)
        control.prepare(home, peer.input)
        anchor = first["plans"][-1]
        drafts.change(home, "withdraw", anchor["id"], anchor["confirm"])
        second = Service(home).handle("drafts", dict(before=first["before"]))
        last = drafts.listing(home, second["before"])
        assert [p["id"] for p in first["plans"] + second["plans"] + last["plans"]] == [
            p["id"] for p in reversed(plans)
        ]
        assert last["before"] is None
        for value in [
            peer.host.address,
            peer.host.id,
            str(home),
            peer.node["boot"],
            peer.host.identity_file,
        ]:
            assert value not in json.dumps([first, second, last], ensure_ascii=False)
        with pytest.raises(Problem, match="UNKNOWN_PLAN"):
            drafts.listing(home, codec.identifier())
        with pytest.raises(Problem):
            Service(home).handle("drafts", dict(before=None, path="malicious"))
