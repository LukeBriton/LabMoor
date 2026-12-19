"""Reservation sources are visible only on the trusted controller."""

from unittest.mock import patch

import pytest
from test_agent_live import ask, share
from test_research_control import peer as peer
from test_research_worker import SAMPLE

from labmoor import transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem
from labmoor.research import access, control, limits, views, workspace
from labmoor.scheduling import spec


def reserve(peer):
    plan, confirm, grant = peer.prepare()
    with access.writer(peer.home):
        control.reservation(peer.home, plan["id"], confirm, grant)
    return plan["run"]


def test_shared_capacity_survives_project_filter_but_stays_out_of_mcp(peer, tmp_path):
    root = tmp_path / "项目乙"
    root.mkdir()
    (root / "run.py").write_bytes(SAMPLE)
    workspace.register(peer.home, "second", root, ["run.py"])
    with patch.object(transport, "_run", side_effect=AssertionError):
        first = reserve(peer)
        peer.input.update(project="second", argv=["--second"], cpu=2, memory_mib=256)
        second = reserve(peer)
        query = dict(scope="active", page=0, project="example", priority=None)
        room = views.index(peer.home, queue=query)["nodes"][0]["budget"]
        assert (room["held"], room["cpu"], room["memory_mib"]) == (2, 3, 320)
        assert room["reservations"] == [
            dict(run=second, match="host", cpu=2, memory_mib=256, gpu_count=0),
            dict(run=first, match="host", cpu=1, memory_mib=64, gpu_count=0),
        ]
        key = share(peer.home, [], hosts=[peer.host.id])
        node = ask(peer, key, "get_host", host=1)["item"]
        assert "budget" not in node and "reservations" not in node
        assert first not in str(node) and second not in str(node)


def test_another_actor_cannot_read_reservation_sources(peer):
    reserve(peer)
    with patch.object(ledger, "actor", return_value="0" * 64):
        with pytest.raises(Problem, match="RESERVATION_HISTORY"):
            views.index(peer.home)


def test_aliases_match_once_and_unknown_queue_holds_keep_their_cost():
    group = spec.capacity_group("worker.invalid")
    boot = codec.identifier()
    first, second, third = (codec.identifier() for _ in range(3))
    base = dict(host="alias", cpu=1, memory_mib=64, devices=["gpu-" + codec.identifier()])
    holds = [
        dict(base, host="WORKER", capacity_group=group, boot=boot, run_id=first),
        dict(base, capacity_group=group, boot=boot, run_id=second),
        dict(base, capacity_group="other", boot=boot, run_id=third),
        dict(base, legacy_address=True, run_id=codec.identifier()),
        dict(base, legacy_address=False, capacity_group=group, run_id=codec.identifier()),
        dict(base, boot=codec.identifier(), run_id=codec.identifier()),
    ]
    room = limits.overview("worker", group, boot, [], holds)
    assert (room["held"], room["legacy"], room["cpu"], room["memory_mib"]) == (5, 2, 5, 320)
    assert room["reservations"] == [
        dict(run=run, match=match, cpu=1, memory_mib=64, gpu_count=1)
        for run, match in [
            (first, "host"),
            (second, "group"),
            (third, "boot"),
            (None, "legacy"),
            (None, "group"),
        ]
    ]
    assert limits.overview("worker", group, boot, [], holds[-1:])["reservations"] == []


def test_invalid_run_reference_is_redacted_without_dropping_the_hold():
    row = dict(host="worker", boot="private", cpu=1, memory_mib=64, devices=[], run_id="bad-id")
    room = limits.overview("worker", "group", "private", [], [row])
    assert room["reservations"] == [dict(run=None, match="host", cpu=1, memory_mib=64, gpu_count=0)]
