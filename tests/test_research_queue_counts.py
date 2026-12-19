"""Queue totals and freshness cover all open plans, even outside the visible window."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer

from labmoor import inventory, state
from labmoor.execution import codec
from labmoor.private import Problem, write
from labmoor.research import access, actions, control, drafts, planning, records, views, workspace


def alternative(peer, old):
    # Give the hidden plan an earlier deadline without replacing the selected host evidence.
    other = replace(peer.host, id="other", alias="other", name="Other", address="other.invalid")
    inventory.save(peer.home, other, other.profile)
    workspace.associate(peer.home, other.id, peer.profile)
    binding = access.endpoint(peer.home, other)
    info = dict(cpu=128, memory_mib=65536, gpus=None)
    access.keep(peer.home, other, "system", binding, info, at=old.isoformat())
    return other


def test_hidden_candidate_can_age_before_every_visible_review(peer):
    home = peer.home
    commands = list(peer.commands)
    start = state.now()
    other = alternative(peer, start - timedelta(seconds=105))
    older = control.prepare(home, dict(peer.input, group="older", hosts=[peer.host.id, other.id]))
    recent = [control.prepare(home, dict(peer.input, group=f"preview-{i}")) for i in range(26)]
    with (
        patch.object(views, "preview", wraps=views.preview) as render,
        patch.object(planning, "readiness", wraps=planning.readiness) as check,
    ):
        data = views.index(home)
        assert check.call_count == 2
    assert render.call_count == 25 and len(data["plans"]) == 25
    assert data["plans"][-1]["id"] == recent[1]["id"]
    assert data["counts"]["ready"] == 27 and data["queue"]["active"] == 27
    deadline = start + timedelta(seconds=15)
    assert data["next_change"] == deadline.isoformat()
    with (
        patch.object(codec, "now", return_value=deadline.isoformat()),
        patch.object(state, "now", return_value=deadline),
    ):
        aged = views.index(home)
        assert aged["queue"] == dict(
            active=27, ready=26, waiting=1, recheck=1, blocked=0, expired=0
        )
        assert aged["counts"]["waiting"] == 1
        assert all(p["can_launch"] for p in aged["plans"])
        assert aged["next_change"] > data["next_change"]
        drafts.change(home, "withdraw", older["id"], records.plan_digest(older))
        assert views.index(home)["queue"] == dict(
            active=26, ready=26, waiting=0, recheck=0, blocked=0, expired=0
        )
    assert peer.commands == commands


@pytest.mark.parametrize("changed", ["system", "survey", "quarantine", "deployment", "other"])
def test_new_observation_or_quarantine_pauses_queue_and_outstanding_launch(peer, changed):
    home = peer.home
    other = alternative(peer, state.now())
    plan = control.prepare(home, dict(peer.input, hosts=[peer.host.id, other.id]))
    assert plan["ready"] and plan["placement"]["host"] == peer.host.id
    args = dict(plan=plan["id"], confirm=records.plan_digest(plan))
    old = actions.preview(home, "launch", args)
    commands = list(peer.commands)
    expected = "OBSERVATION_REPLACED"
    if changed == "quarantine":
        write(state.record_path(home, peer.host, "unverified"), {})
        expected = "IDENTITY_UNVERIFIED"
    elif changed == "deployment":
        workspace.associate(home, peer.host.id, peer.profile)
    else:
        target = other if changed == "other" else peer.host
        kind = "system" if changed == "other" else changed
        with records.transaction(home) as db:
            original = access.latest(db, target.id, kind)
        access.keep(home, target, kind, original["binding"], original["body"], at=original["at"])
    current = views.index(home)
    assert current["counts"]["ready"] == 0
    assert current["queue"] == dict(active=1, ready=0, waiting=1, recheck=1, blocked=0, expired=0)
    for item in (current["plans"][0], drafts.listing(home)["plans"][0]):
        assert item["ready"] and not item["can_launch"] and item["review_error"] == expected
        assert item["confirm"] == args["confirm"] and item["id"] == args["plan"]
    with pytest.raises(Problem, match=expected):
        actions.preview(home, "launch", args)
    with pytest.raises(Problem, match=expected):
        actions.perform(home, old, actions.approved(old, "workbench"))
    with records.transaction(home) as db:
        assert not records.keys(db)
        assert records.plan(db, plan["id"]) == plan
    new = drafts.change(home, "replan", plan["id"], args["confirm"])["plan"]
    assert new["id"] != plan["id"] and new["review_error"] is None
    assert new["can_launch"] == (changed not in ("deployment", "quarantine"))
    assert peer.commands == commands


def test_unmodified_ineligible_candidate_does_not_block_ready_host(peer):
    other = alternative(peer, state.now())
    write(state.record_path(peer.home, other, "unverified"), {})
    plan = control.prepare(peer.home, dict(peer.input, hosts=[peer.host.id, other.id]))
    assert plan["ready"] and plan["placement"]["host"] == peer.host.id
    assert views.index(peer.home)["plans"][0]["can_launch"]
    args = dict(plan=plan["id"], confirm=records.plan_digest(plan))
    assert actions.preview(peer.home, "launch", args)["request"]["host"] == peer.host.id


def test_expired_plans_do_not_hide_valid_plans_or_count_as_waiting(peer):
    home = peer.home
    plan = control.prepare(home, peer.input)
    past = state.now() - timedelta(minutes=8)
    with (
        patch.object(codec, "now", return_value=past.isoformat()),
        patch.object(state, "now", return_value=past),
    ):
        for i in range(26):
            control.prepare(home, dict(peer.input, group=f"past-{i}"))
    result = views.index(home)
    assert result["queue"]["expired"] == 26 and result["queue"]["active"] == 1
    assert result["counts"]["waiting"] == 0 and result["counts"]["ready"] == 1
    assert [p["id"] for p in result["plans"]] == [plan["id"]]
    first = drafts.listing(home)
    assert len(first["plans"]) == 12 and all(p["expired"] for p in first["plans"])
    with records.transaction(home) as db:
        db.execute("UPDATE research_plans SET digest=? WHERE id=?", ("0" * 64, plan["id"]))
    with pytest.raises(Problem, match="PLAN_CORRUPT"):
        views.index(home)


def test_submitted_and_closed_do_not_appear_in_totals(peer):
    home = peer.home
    first = control.prepare(home, peer.input)
    drafts.change(home, "withdraw", first["id"], records.plan_digest(first))
    plan, confirm, grant = peer.prepare()
    control.apply(home, plan["id"], confirm, grant)
    assert not views.index(home)["queue"]["active"]
    with records.transaction(home) as db:
        assert not list(records.open_plans(db))
        assert not records.pending(db, 5)
