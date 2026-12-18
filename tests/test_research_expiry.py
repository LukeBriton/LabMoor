"""The controller owns freshness. Local views age without making an SSH operation."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer

from labmoor import state
from labmoor.execution import codec
from labmoor.private import Problem
from labmoor.research import access, actions, control, planning, records, views


@pytest.mark.parametrize("kind,age", [("system", 120), ("survey", 3600)])
def test_approval_ends_with_evidence_even_for_an_open_review(peer, kind, age):
    home = peer.home
    now = state.now()
    at = (now - timedelta(seconds=age - 15)).isoformat()
    with records.transaction(home) as db:
        previous = access.latest(db, peer.host.id, kind)
    access.keep(home, peer.host, kind, peer.binding, previous["body"], at=at)
    plan, confirm, _ = peer.prepare()
    command_count = len(peer.commands)
    limit = now + timedelta(seconds=15)
    args = dict(plan=plan["id"], confirm=confirm)
    review = actions.preview(home, "launch", args)
    assert review["expires"] == limit.isoformat() == planning.review_until(plan)
    before = views.index(home)
    assert before["next_change"] == limit.isoformat() < plan["expires"]
    assert before["plans"][0]["can_launch"]
    with (
        patch.object(codec, "now", return_value=limit.isoformat()),
        patch.object(state, "now", return_value=limit),
    ):
        after = views.index(home)
        assert after["counts"]["ready"] == 0 and after["counts"]["waiting"] == 1
        assert after["plans"][0]["ready"] and not after["plans"][0]["can_launch"]
        assert after["next_change"] > review["expires"]
        with pytest.raises(Problem, match="OBSERVATION_EXPIRED"):
            actions.preview(home, "launch", args)
        with pytest.raises(Problem, match="OBSERVATION_EXPIRED"):
            actions.perform(home, review, actions.approved(review, "workbench"))
    with records.transaction(home) as db:
        assert not records.keys(db)
    assert len(peer.commands) == command_count


def test_cancellation_follow_and_counts_age_but_status_stays_available(peer):
    home = peer.home
    plan, confirm, grant = peer.prepare()
    control.apply(home, plan["id"], confirm, grant)
    command_count = len(peer.commands)
    run = plan["run"]
    before = views.index(home)
    expiry = before["next_change"]
    assert before["counts"]["running"] == 1
    cancellation = actions.preview(home, "cancel", dict(run=run))
    following = actions.preview(home, "follow", dict(run=run, names=["stdout", "stderr"]))
    assert cancellation["expires"] == following["expires"] == expiry
    now = state.now() + timedelta(seconds=65)
    with (
        patch.object(state, "now", return_value=now),
        patch.object(codec, "now", return_value=now.isoformat()),
    ):
        index = views.index(home)
        assert index["counts"]["uncertain"] == 1 and index["counts"]["running"] == 0
        detail = views.detail(home, run)
        assert detail["held"] and detail["can_recover"]
        assert not detail["can_cancel"] and not detail["can_follow"]
        with pytest.raises(Problem, match="CANCEL_UNVERIFIED"):
            actions.perform(home, cancellation, actions.approved(cancellation, "terminal"))
        with pytest.raises(Problem, match="FOLLOW_UNAVAILABLE"):
            actions.preview(home, "follow", dict(run=run, names=["stdout", "stderr"]))
        assert actions.preview(home, "status", dict(run=run))["expires"] > now.isoformat()
    assert len(peer.commands) == command_count


def test_no_idle_timer_when_all_local_evidence_is_old(peer):
    now = state.now() + timedelta(hours=2)
    with (
        patch.object(state, "now", return_value=now),
        patch.object(codec, "now", return_value=now.isoformat()),
    ):
        assert views.index(peer.home)["next_change"] is None
