"""One approval covers exactly one reviewed action, across both local adapters."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer

from labmoor import state
from labmoor.private import Problem, decode, digest
from labmoor.research import access, actions, control, evidence, records, verification
from labmoor.research import protocol as wire
from labmoor.scheduling import spec


def approved(home, op, args):
    review = actions.preview(home, op, args)
    return actions.perform(home, review, actions.approved(review, "workbench"))


@pytest.mark.parametrize("seconds", [0, 7201, 86400, wire.SECONDS_MAX])
def test_runtime_is_independent_of_the_one_shot_startup_window(peer, seconds):
    peer.input["seconds"] = seconds
    plan, confirm, _ = peer.prepare()
    assert plan["contract"]["runner"] == wire.VERSION
    request = dict(plan=plan["id"], confirm=confirm)
    result = approved(peer.home, "launch", request)
    assert result["execution"] == "RUNNING" and peer.commands.count("submit") == 1
    _, entry = control.existing(peer.home, plan["run"])
    sub = entry["submission"]
    assert sub["contract"]["inputs"]["seconds"] == seconds
    with records.transaction(peer.home) as db:
        raw, revoked = db.execute(
            "SELECT body,revoked FROM research_grants WHERE id=?", (entry["approval"]["grant"],)
        ).fetchone()
    grant = decode(raw)
    assert revoked and sub["expires"] <= grant["expires"]
    assert spec.timestamp(grant["expires"]) - spec.timestamp(grant["issued"]) == timedelta(
        minutes=5
    )
    if not seconds:
        invalid = evidence.event(peer.ref, peer.events, "deadline", {})
        with pytest.raises(Problem, match="INVALID_RECEIPT"):
            evidence.replay(sub, [*peer.events, invalid], peer.node)
    assert verification.verify(peer.home)["ok"]


@pytest.mark.parametrize("seconds", [0, 86400, wire.SECONDS_MAX])
def test_short_private_mandate_does_not_authorize_unbounded_or_long_run(peer, seconds):
    peer.input["seconds"] = seconds
    plan, confirm, _ = peer.prepare()
    review = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
    end = (state.now() + timedelta(hours=1)).isoformat()
    approval = actions.Decision("private-policy", digest(review), digest("fixture"), end)
    with pytest.raises(Problem, match="INSUFFICIENT_WINDOW"):
        actions.perform(peer.home, review, approval)
    assert "submit" not in peer.commands


def test_approval_and_cursor_fences(peer):
    plan, confirm, _ = peer.prepare()
    home = peer.home
    review = actions.preview(home, "launch", dict(plan=plan["id"], confirm=confirm))
    choice = actions.approved(review, "terminal")
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        actions.perform(home, review, replace(choice, review=digest("unrelated")))
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        actions.perform(home, review, replace(choice, channel="workbench"))
    assert actions.perform(home, review, choice)["execution"] == "RUNNING"
    with pytest.raises(Problem, match="APPROVAL_CLOSED"):
        actions.perform(home, review, choice)
    assert peer.commands.count("submit") == 1
    run = plan["run"]
    args = dict(run=run, names=["stdout", "stderr"])
    first = actions.preview(home, "sync", args)
    approved(home, "sync", args)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        actions.perform(home, first, actions.approved(first, "workbench"))
    with pytest.raises(Problem, match="NOT_ALLOWED"):
        approved(home, "sync", dict(run=run, names=["epoch.pt"]))
    approved(home, "status", dict(run=run))
    request = approved(home, "cancel", dict(run=run))
    assert request["control"] == "CANCEL_REQUESTED" and request["held"]
    with pytest.raises(Problem, match="CANCEL_UNVERIFIED"):
        approved(home, "cancel", dict(run=run))
    with records.transaction(home) as db:
        assert db.execute("SELECT count(*) FROM research_decisions").fetchone()[0] == 4
        assert (
            db.execute("SELECT count(*) FROM research_grants WHERE revoked IS NOT NULL").fetchone()[
                0
            ]
            == 4
        )
    assert peer.commands.count("cancel") == 1


def test_loss_revoked_and_no_implicit_retry(peer):
    home = peer.home
    plan, confirm, _ = peer.prepare()
    args = dict(plan=plan["id"], confirm=confirm)
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        approved(home, "launch", args)
    plan, row = control.existing(home, plan["run"])
    with records.transaction(home) as db, pytest.raises(Problem, match="NOT_AUTHORIZED"):
        access.check(db, home, peer.host, row["approval"]["grant"], "submit", confirm)
    assert approved(home, "launch", args)["phase"] == "AMBIGUOUS"
    assert peer.commands.count("submit") == 1
    assert approved(home, "status", dict(run=plan["run"]))["attempt"] == plan["attempt"]


def test_short_lived_policy_boundary_and_unknown_actions(peer):
    home = peer.home
    args = dict(host=peer.host.id)
    review = actions.preview(home, "refresh", args)
    now = state.now()

    def decision(seconds):
        return actions.Decision(
            "private-policy",
            digest(review),
            digest("fixture"),
            (now + timedelta(seconds=seconds)).isoformat(),
        )

    with pytest.raises(Problem, match="INSUFFICIENT_WINDOW"):
        actions.consume(home, review, decision(94))
    with (
        patch.object(state, "now", return_value=now + timedelta(seconds=91)),
        pytest.raises(Problem, match="APPROVAL_EXPIRED"),
    ):
        actions.consume(home, review, decision(220))
    with pytest.raises(Problem, match="UNSUPPORTED_OPERATION"):
        actions.preview(home, "shell", args)
    with pytest.raises(Problem):
        actions.preview(home, "observe", dict(**args, command="id"))
    with patch.object(access, "observe") as step, patch.object(actions.survey, "inspect") as probe:
        assert actions.perform(home, review, decision(200)) == dict(updated=True)
        step.assert_called_once()
        probe.assert_called_once()
    with records.transaction(home) as db:
        row = db.execute("SELECT body FROM research_grants ORDER BY rowid DESC LIMIT 1").fetchone()
        assert decision(200).expires.encode() in row[0]
