"""Positive conflicts survive outages without making an outage an identity failure."""

from copy import deepcopy
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_download import Output
from test_research_reading import advance, begin, finish
from test_research_routes import register, review, send

from labmoor import transport
from labmoor.execution import codec
from labmoor.private import Problem, digest
from labmoor.research import (
    access,
    actions,
    control,
    records,
    sync_tasks,
    verification,
    views,
)


def drift(peer, mode="boot"):
    report = deepcopy(peer.report)
    if mode == "boot":
        report["node"]["boot"] = codec.identifier()
    else:
        report["storage"]["result"]["path"]["chain"][0]["identity"][1] += 1
    return access.keep(
        peer.home,
        peer.host,
        "survey",
        peer.binding,
        dict(scope=digest(peer.profile), report=report),
    )


@pytest.mark.parametrize("mode", ["boot", "mount"])
def test_failure_or_new_profile_does_not_hide_positive_conflict(peer, mode):
    home = peer.home
    run = begin(peer)
    finish(peer, run)
    grant = peer.recovery(run)
    initial = control.existing(home, run)
    ready = actions.preview(home, "status", dict(run=run))
    route = register(peer, run)
    alternate = review(peer, run, route)
    access.keep(home, peer.host, "survey", peer.binding, {}, "SSH_TIMEOUT")
    assert views.detail(home, run)["can_recover"]
    drift(peer, mode)
    access.keep(home, peer.host, "survey", peer.binding, {}, "SSH_TIMEOUT")
    access.keep(
        home,
        peer.host,
        "survey",
        digest("unrelated"),
        dict(scope=digest(peer.profile), report=peer.report),
    )
    different = deepcopy(peer.report)
    different["storage"]["result"]["path"]["physical"] = "/elsewhere"
    access.keep(
        home, peer.host, "survey", peer.binding, dict(scope=digest("elsewhere"), report=different)
    )
    with patch.object(transport, "_run", side_effect=AssertionError):
        d = views.detail(home, run)
        assert d["phase"] == "SUCCEEDED" and not d["can_recover"]
        assert d["recovery_error"] == "DEPLOYMENT_DRIFT"
        assert not any(x["can_read"] or x["can_download"] for x in d["files"])
        assert views.index(home)["nodes"][0]["runner"]["state"] == "DRIFT"
        for perform in (
            lambda: send(peer, ready),
            lambda: send(peer, alternate),
            lambda: actions.preview(home, "measure", dict(host=peer.host.id)),
            lambda: control.recover(home, run, "status", grant),
            lambda: actions.preview(home, "sync", dict(run=run, names=["stdout"])),
            lambda: review(peer, run, route),
        ):
            with pytest.raises(Problem, match="DEPLOYMENT_DRIFT"):
                perform()
        assert all(not x["can_collect"] for x in sync_tasks.listing(home, "all", 0)["items"])
        assert control.existing(home, run) == initial and verification.verify(home)["ok"]
        assert actions.preview(home, "refresh", dict(host=peer.host.id))["request"]
        peer.update()
        assert views.detail(home, run)["can_recover"]


def test_no_cancel_intent_or_release_when_identity_changed(peer):
    run = begin(peer)
    grant = peer.recovery(run)
    drift(peer)
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="DEPLOYMENT_DRIFT"):
            control.recover(peer.home, run, "cancel", grant)
        row = views.detail(peer.home, run)
        assert row["held"] and not row["can_cancel"] and row["needs_check"]
        assert not control.existing(peer.home, run)[1]["cancel"]


def test_change_during_authorized_transfer_stops_before_ssh(peer):
    x = Output(peer)
    first = x.open()
    drift(peer)
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="DEPLOYMENT_DRIFT"):
            advance(x.app, first)
        with pytest.raises(Problem, match="DEPLOYMENT_DRIFT"):
            x.open()
    assert not x.target.exists()


def test_local_output_remains_verifiable_despite_remote_change(peer):
    x = Output(peer)
    with patch.object(transport, "_run", side_effect=x.read):
        assert advance(x.app, x.open())["outcome"] == "VERIFIED"
    drift(peer)
    assert x.app.handle("download-check", x.args)["verified"]
    assert verification.verify(x.home)["ok"]


def test_corrupt_survey_cannot_clear_prior_block(peer):
    run = begin(peer)
    drift(peer)
    peer.update()
    with records.transaction(peer.home) as db:
        db.execute(
            "DELETE FROM audit WHERE operation='research-survey' AND subject="
            "(SELECT id FROM research_observations WHERE kind='survey' ORDER BY rowid DESC LIMIT 1)"
        )
    with pytest.raises(Problem, match="CORRUPT_OBSERVATION"):
        actions.preview(peer.home, "status", dict(run=run))
