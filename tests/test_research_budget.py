"""The scheduler and local resource summary account for the same work."""

import json
from copy import copy
from dataclasses import replace
from unittest.mock import patch

import pytest
from test_research_control import authorize
from test_research_control import peer as peer

from labmoor import inventory, transport
from labmoor.execution import codec
from labmoor.private import Problem, digest
from labmoor.research import access, control, deployment, limits, records, views
from labmoor.research import protocol as wire
from labmoor.research.exposure import Catalog
from labmoor.scheduling import planner, spec, store


def alias(peer, *, same=True):
    other = copy(peer)
    other.host = replace(
        peer.host, id="alt", alias="alt", name="Alternate", address="other.invalid"
    )
    inventory.save(peer.home, other.host, other.host.profile)
    other.binding = access.endpoint(other.home, other.host)
    if not same:
        other.node = dict(peer.node, boot=codec.identifier())
        other.report = dict(peer.report, node=other.node)
    other.update()
    other.commands = []
    other.events = []
    other.plan = deployment.preview(other.home, other.host)
    other.proof = dict(peer.proof, binding=digest(other.plan["target"]))
    other.install_grant = authorize(
        other.home, other.host, ["install", "hello"], wire.h("install", other.plan)
    )
    other.input = dict(peer.input, hosts=[other.host.id], argv=["--second"])
    return other


def launch(peer):
    plan, confirm, grant = peer.prepare()
    with patch.object(transport, "_run", side_effect=peer.receive):
        control.apply(peer.home, plan["id"], confirm, grant)
    return plan


@pytest.mark.parametrize("same", [True, False])
def test_shared_boot_with_different_addresses_charges_capacity_once(peer, same):
    peer.input.update(cpu=2, memory_mib=8192)
    other = alias(peer, same=same)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
    first, second = launch(peer), launch(other)
    hosts = [peer.host.id, other.host.id]
    with patch.object(transport, "_run") as run:
        index = views.index(peer.home)
        request = dict(peer.input, hosts=hosts, argv=["--third"])
        result = control.prepare(peer.home, request)
        view = views.preview(Catalog(peer.home), result)
        run.assert_not_called()
    assert len(index["nodes"]) == len(view["choices"]) == 2
    count = 2 if same else 1
    assert view["ready"] is (not same)
    for node, plan in zip(index["nodes"], [first, second], strict=True):
        room = node["budget"]
        assert room["held"] == count and room["legacy"] == 0
        assert room["cpu"] == 2 * count and room["memory_mib"] == 8192 * count
        cost = records.cost(plan) if not same else records.cost(first) + records.cost(second)
        cost += count * (peer.plan["bytes"] + limits.INSTALL_OVERHEAD)
        assert room["storage"] == cost and room["remaining"] == access.MAX_STORAGE - cost
        choice = next(c for c in view["choices"] if c["host"] == node["key"])
        assert choice["held"] == count
        assert choice["budget"]["storage"] == room["storage"]
        assert choice["available"]["cpu"] == 4 - 2 * count
        if same:
            assert {"CPU_RESERVED", "MEMORY_RESERVED"} <= set(choice["waiting"])
        else:
            assert choice["status"] == "ELIGIBLE"
    for value in [
        peer.node["boot"],
        other.node["boot"],
        peer.host.address,
        other.host.address,
        spec.capacity_group(peer.host.address),
        first["deployment"],
    ]:
        assert value not in json.dumps([index, view])


@pytest.mark.parametrize("mode", ["cancel", "lost", "abort"])
def test_only_definitely_unsent_work_returns_storage(peer, mode):
    initial = views.index(peer.home)["nodes"][0]["budget"]
    plan, confirm, grant = peer.prepare()
    if mode == "cancel":
        row = control.apply(peer.home, plan["id"], confirm, grant)
        control.recover(peer.home, row["run"], "cancel", peer.recovery(row["run"]))
    else:
        peer.mode = "lose-submit" if mode == "lost" else "incompatible"
        with pytest.raises(Problem):
            control.apply(peer.home, plan["id"], confirm, grant)
    expected = 0 if mode == "abort" else 1
    room = views.index(peer.home)["nodes"][0]["budget"]
    assert room["held"] == expected
    assert room["storage"] == initial["storage"] + expected * records.cost(plan)
    assert not room["gpu_held"] and room["gpu_total"] == 0


def test_install_limit_rechecked_before_mutation(peer):
    plan = launch(peer)
    other = alias(peer)
    needed = records.cost(plan) + 2 * (peer.plan["bytes"] + limits.INSTALL_OVERHEAD)
    with patch.object(transport, "_run") as run, patch.object(access, "MAX_STORAGE", needed - 1):
        with pytest.raises(Problem, match="STORAGE_BUDGET"):
            other.setup()
        run.assert_not_called()
    with records.transaction(peer.home) as db:
        assert db.execute("SELECT count(*) FROM research_deployments").fetchone()[0] == 1
        with patch.object(access, "MAX_STORAGE", needed):
            limits.admit_install(db, other.plan)


def test_old_queues_are_counted_conservatively_and_not_public(peer):
    legacy = dict(
        host="legacy", devices=[], cpu=1, memory_mib=64, run_id="private-run", legacy_address=True
    )
    with patch.object(store, "queue_holds", return_value=[legacy]):
        node = views.index(peer.home)["nodes"][0]
        assert node["budget"]["held"] == node["budget"]["legacy"] == 1
        assert "private-run" not in json.dumps(node)
    with patch.object(store, "queue_holds", side_effect=Problem("CORRUPT")):
        assert views.index(peer.home)["nodes"][0]["budget"] is None
    assert planner.local_holds([dict(legacy, legacy_address=False)], "other", None, None) == []


def test_gpu_extended_and_saturating_storage_budget():
    past = [
        limits.Allocation("net1", "boot1", "group", access.MAX_STORAGE + 1, True, True),
        limits.Allocation("net2", "boot2", "other", 16384, True),
    ]
    summary = limits.budget("NET1", "group", "boot1", past)
    assert summary["remaining"] == 0 and summary["storage"] == access.MAX_STORAGE + 1
    assert summary["gpu_held"] and summary["gpu_total"] == summary["gpu_limit"] == 2
    assert summary["extended"] and summary["short_seconds"] == 900
    assert not limits.budget("third", "unknown", "boot3", past)["gpu_held"]
