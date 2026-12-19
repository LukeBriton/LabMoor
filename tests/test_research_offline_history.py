"""SSH quarantine never turns archived Run evidence into a selectable resource."""

import json
from unittest.mock import patch

import pytest
from test_research_actions import approved
from test_research_control import peer as peer
from test_research_gpu_choices import gpu, hardware
from test_research_reading import begin, finish
from test_research_verification import offline_state

from labmoor import state, transport
from labmoor.execution import codec
from labmoor.private import Problem, digest, write
from labmoor.research import access, connections, control, launch_view, records, views


def test_archived_runtime_survives_quarantine_but_no_cache_or_route_is_exposed(peer):
    original = begin(peer)
    finish(peer, original)
    peer.live = True
    peer.events = []
    peer.input = dict(hardware(peer, [gpu()]), gpu_count=0, min_free_mib=0)
    peer.environment = peer.report["environments"]["Tensor"]["result"]["fingerprint"]
    recent = begin(peer)
    last = views.detail(peer.home, recent)
    assert not views.index(peer.home)["nodes"][0]["history"]
    write(state.record_path(peer.home, peer.host, "unverified"), {"version": 1})
    before = offline_state(peer.home)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(access, "latest", side_effect=AssertionError),
    ):
        index = views.index(peer.home)
        node = index["nodes"][0]
        assert not any(
            node[k]
            for k in ["cards", "cpu", "runner", "storage", "environments", "resources", "budget"]
        )
        assert not node["configured"] and node["error"] == "IDENTITY_UNVERIFIED"
        assert node["failed_at"] is None and node["observed_at"] is None
        assert all(not r["can_recover"] and not r["can_cancel"] for r in index["runs"])
        assert index["counts"]["uncertain"] == 1
        history = node["history"]
        assert [item["run"] for item in history] == [recent, original]
        assert history[0]["ready_at"] == last["ready_at"]
        assert history[0]["started_at"] == last["started_at"]
        assert history[0]["deployment"] == last["runner"]
        assert history[0]["environment"] == "Tensor"
        assert history[0]["fingerprint"] == peer.environment
        assert history[1]["environment"] is None and history[1]["python"] == "3.11.1"
        assert history[1]["cuda"] is None and not history[1]["gpu"]
        text = json.dumps(history)
        assert all(
            s not in text
            for s in (
                peer.node["boot"],
                peer.host.user,
                peer.host.address,
                "/fixture",
                peer.host.id,
                "pid",
                "driver",
            )
        )
    assert before == offline_state(peer.home)
    assert not control.prepare(peer.home, peer.input)["ready"]


def test_prior_failure_time_only_from_matching_audit(peer):
    refused = transport.Capture(
        b"", b"private raw failure", 255, "SSH_TRUST_AUTH_OR_CONNECTION_FAILED", sent=True
    )
    with (
        patch.object(transport, "_run", return_value=(None, refused)),
        pytest.raises(Problem, match="SSH_TRUST_AUTH_OR_CONNECTION_FAILED"),
    ):
        approved(peer.home, "refresh", dict(host=peer.host.id))
    node = views.index(peer.home)["nodes"][0]
    assert not node["configured"] and not node["history"]
    assert node["failed_at"] and "private raw failure" not in json.dumps(node)
    with records.transaction(peer.home) as db:
        ident, stamp = db.execute(
            "SELECT id,finished FROM research_calls ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        assert node["failed_at"] == stamp
        db.execute("UPDATE research_calls SET finished='private' WHERE id=?", (ident,))
        assert connections.history(db, peer.host.id)["last_failed"] is None
        db.execute("UPDATE research_calls SET finished=? WHERE id=?", (stamp, ident))
        db.execute("DELETE FROM audit WHERE subject=? AND operation='research-transport'", (ident,))
    assert views.index(peer.home)["nodes"][0]["failed_at"] is None


def test_history_groups_cpu_and_cuda_separately_limits_rows_and_keeps_newest():
    data = {}
    saved = dict(
        placement=dict(host="node"),
        run=codec.identifier(),
        environment="train",
        ready_at=codec.now(),
        started_at=None,
    )
    contract = dict(deployment=digest("deployment"), env=dict(fingerprint=digest("original")))
    facts = dict(python="3.10", torch="1.0", cuda="11.4", checked=True)
    launch_view.remember(data, saved, contract, facts)
    for checked in (True, False):
        launch_view.remember(
            data, dict(saved, run=codec.identifier()), contract, dict(facts, checked=checked)
        )
    assert len(data["node"]) == 2
    first = next(iter(data["node"].values()))
    assert first["run"] == saved["run"] and first["started_at"] is None
    for i in range(10):
        launch_view.remember(data, saved, dict(contract, deployment=digest(i)), facts)
    assert len(data["node"]) == 8
    launch_view.remember(data, dict(saved, placement=dict(host="two")), contract, facts)
    assert len(data["two"]) == 1
