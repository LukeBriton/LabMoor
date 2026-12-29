"""Apply capacity checks before ranking. A new review cannot bypass a send fence."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer

from labmoor import state
from labmoor.execution import codec
from labmoor.private import Problem
from labmoor.research import access, control, limits, records, verification
from labmoor.research import protocol as wire
from labmoor.scheduling import planner


@pytest.mark.parametrize("branch", ["send", "status", "read", "cancel", "stale", "receipt"])
def test_unresolved_invocation_across_settings(peer, branch):
    plan, confirm, grant = peer.prepare()
    home = peer.home
    run = plan["run"]
    if branch == "send":
        peer.mode = "lose-submit"
        with pytest.raises(Problem, match="SSH_TIMEOUT"):
            control.apply(home, plan["id"], confirm, grant)
    else:
        control.apply(home, plan["id"], confirm, grant)
        if branch == "stale":
            with records.transaction(home) as db:
                _, entry = records.load(db, run)
                entry["status"]["observed_at"] = (state.now() - timedelta(seconds=61)).isoformat()
                records.save(db, entry, "fixture-stale")
        elif branch == "cancel":
            control.recover(home, run, "cancel", peer.recovery(run))
        else:
            peer.mode = "old" if branch == "receipt" else "lose-" + branch
            with pytest.raises(Problem, match="RECEIPT_CONFLICT|SSH_TIMEOUT"):
                control.recover(
                    home, run, "status" if branch == "receipt" else branch, peer.recovery(run)
                )
    before = list(peer.commands)
    changed = dict(
        peer.input,
        group="renamed",
        hosts=["unrelated"],
        cpu=2,
        memory_mib=4096,
        seconds=149,
        log_bytes=1300,
        outputs=[],
        checkpoints=[],
    )
    with pytest.raises(Problem, match="RECONCILE_FIRST"):
        control.prepare(home, changed)
    # Another reviewed invocation is independent, with the original resources still held.
    new = control.prepare(home, dict(changed, argv=["--different"], hosts=[peer.host.id]))
    assert new["ready"] and new["choice"]["candidates"][0]["reservations"] == [run]
    assert before == peer.commands and before.count("submit") == 1


def candidate(host, group):
    return dict(
        host=host,
        observed=dict(capacity_group=group),
        blocked=[],
        waiting=[],
        status="ELIGIBLE",
        target=dict(host=host, devices=["a"]),
        rank=[0 if host == "first" else 1, host],
    )


@pytest.mark.parametrize("reason", ["boot", "endpoint", "name", "storage"])
def test_candidate_budget_applied_before_ranking(reason):
    requested = dict(gpu_count=1)
    inputs = dict(
        manifest=dict(bytes=1000),
        log_bytes=512,
        artifact_bytes=1024,
        seconds=900,
        cpu=4,
        memory_mib=1024,
    )
    first = candidate("first", "group-a")
    second = candidate("second", "group-b")
    previous = limits.Allocation(
        "first" if reason in ("name", "storage") else "old",
        "boot-a" if reason == "boot" else "old-boot",
        "group-a" if reason == "endpoint" else "old-group",
        access.MAX_STORAGE if reason == "storage" else 10240,
        active_gpu=reason != "storage",
    )
    limits.apply(first, dict(node=dict(boot="boot-a"), version=wire.VERSION), inputs, [previous])
    limits.apply(second, dict(node=dict(boot="boot-b"), version=wire.VERSION), inputs, [previous])
    decision = planner.ranked(requested, [first, second])
    assert decision["selected"] == (second if reason == "storage" else first)["target"]
    if reason == "storage":
        assert first["blocked"] == ["STORAGE_BUDGET"] and first["status"] == "BLOCKED"
    else:
        assert not first["waiting"] and first["status"] == "ELIGIBLE"
        assert first["budget"]["storage"] == 10240
    assert second["status"] == "ELIGIBLE"


def test_two_unrelated_gpu_jobs_do_not_change_approval():
    active = [
        limits.Allocation(str(k), codec.identifier(), None, 20, active_gpu=True) for k in range(2)
    ]
    inputs = dict(
        manifest=dict(bytes=1000),
        log_bytes=1024,
        artifact_bytes=1024,
        seconds=901,
        cpu=1,
        memory_mib=1024,
    )
    install = dict(node=dict(boot=codec.identifier()), version=wire.VERSION)
    before, after = candidate("free", "unused"), candidate("free", "unused")
    limits.apply(before, install, inputs, [])
    limits.apply(after, install, inputs, active)
    assert before == after and after["status"] == "ELIGIBLE"


def test_storage_change_blocks_before_any_submit(peer):
    plan, confirm, grant = peer.prepare()
    calls = list(peer.commands)
    with patch.object(access, "MAX_STORAGE", records.cost(plan)):
        changed = control.prepare(peer.home, peer.input)
        assert not changed["ready"]
        assert "STORAGE_BUDGET" in changed["choice"]["candidates"][0]["blocked"]
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            control.apply(peer.home, plan["id"], confirm, grant)
    assert peer.commands == calls
    with records.transaction(peer.home) as db:
        assert not records.keys(db)


def test_cpu_request_uses_available_capacity_and_holds(peer):
    peer.input.update(cpu=4)
    plan, confirm, grant = peer.prepare()
    assert plan["contract"]["inputs"]["cpu"] == 4
    control.apply(peer.home, plan["id"], confirm, grant)
    for cpu, reason in [(1, "CPU_RESERVED"), (5, "CPU_CAPACITY")]:
        another = control.prepare(peer.home, dict(peer.input, cpu=cpu, argv=["another"]))
        choice = another["choice"]["candidates"][0]
        assert not another["ready"] and choice["available"]["cpu"] == 0
        assert reason in choice["waiting"] + choice["blocked"]
    assert verification.verify(peer.home)["ok"]
    assert peer.commands.count("submit") == 1
