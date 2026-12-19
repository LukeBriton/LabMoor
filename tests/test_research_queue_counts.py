"""Queue totals and freshness cover all open plans, even outside the visible window."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer

from labmoor import state
from labmoor.execution import codec
from labmoor.private import Problem
from labmoor.research import access, control, drafts, records, views


def observed(peer, kind, old):
    with records.transaction(peer.home) as db:
        latest = access.latest(db, peer.host.id, kind)
    access.keep(peer.home, peer.host, kind, peer.binding, latest["body"], at=old.isoformat())


def test_hidden_candidate_can_age_before_every_visible_review(peer):
    home = peer.home
    commands = list(peer.commands)
    start = state.now()
    observed(peer, "system", start - timedelta(seconds=105))
    older = control.prepare(home, dict(peer.input, group="older"))
    peer.update()
    recent = [control.prepare(home, dict(peer.input, group=f"preview-{i}")) for i in range(26)]
    with patch.object(views, "preview", wraps=views.preview) as render:
        data = views.index(home)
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
