"""Synthetic physical-card sharing through the real approval and evidence paths."""

from copy import copy
from unittest.mock import patch

import pytest
from test_research_control import SAMPLE, Local, capacity
from test_research_control import peer as peer
from test_research_gpu_choices import GPU1, GPU2, gpu, hardware
from test_research_reading import begin, finish

from labmoor import transport
from labmoor.private import Problem, encode
from labmoor.research import (
    access,
    actions,
    control,
    deployment,
    evidence,
    planning,
    records,
    verification,
    views,
    workspace,
)
from labmoor.research import protocol as wire
from labmoor.research.exposure import Catalog


def observe(peer, free, utilization, *others):
    card = gpu(total_mib=24576, free_mib=free, utilization=utilization)
    access.keep(
        peer.home, peer.host, "system", peer.binding, dict(capacity(), gpus=[card, *others])
    )
    peer.device = dict(
        uuid=GPU1,
        driver=card["driver"],
        total_mib=card["total_mib"],
        free_mib=free,
        used_mib=card["total_mib"] - free,
        utilization=utilization,
    )


def configure(peer, *, free=20480, utilization=80):
    settings = hardware(peer, [gpu()])
    peer.input = dict(settings, gpu_uuid=GPU1, argv=["first"], min_free_mib=8192, seconds=0)
    peer.environment = peer.report["environments"]["Tensor"]["result"]["fingerprint"]
    observe(peer, free, utilization)
    peer.cuda = dict(
        uuid=GPU1,
        count=1,
        integer_result=[4, 6],
        torch="2.6.0",
        cuda="12.4",
        driver_api=12040,
        total_mib=24576,
    )


def test_two_projects_at_full_utilization_charge_once_and_release_individually(peer, tmp_path):
    configure(peer)
    first = begin(peer)
    project = tmp_path.resolve() / "第二个项目"
    project.mkdir()
    (project / "run.py").write_bytes(SAMPLE)
    workspace.register(peer.home, "other", project, ["run.py"])
    other = copy(peer)
    other.events = []
    other.input = dict(peer.input, project="other", argv=["second"], min_free_mib=12288)
    observe(other, 12288, 100)
    with patch.object(transport, "_run", side_effect=other.receive):
        plan, confirm, _ = other.prepare()
        budget = dict(reserved_mib=8192, capacity_mib=20480)
        assert plan["contract"]["gpu"]["shared"] == budget
        cat = Catalog(peer.home)
        preview = views.preview(cat, plan)
        card = preview["choices"][0]["devices"][0]
        assert card["reserved_mib"] == 8192 and card["issues"] == []
        assert card["free_mib"] == card["available_mib"] == 12288
        review = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
        shown = views.review(cat, review)
        assert shown["gpu_admission"] == dict(shared=budget, max_utilization=100)
        assert GPU1[4:].encode() not in encode([shown, preview])
        launched = actions.perform(peer.home, review, actions.approved(review, "terminal"))
        assert launched["execution"] == "RUNNING"
        second = launched["run"]
        assert second != first and peer.commands.count("submit") == 2
        assert verification.verify(peer.home)["ok"]
        assert [row["gpu"]["utilization"] for row in views.detail(peer.home, second)["checks"]] == [
            100,
            100,
        ]
        observe(other, 16384, 100)
        node = views.index(peer.home)["nodes"][0]
        assert node["budget"]["gpu_total"] == 2 and node["budget"]["cpu"] == 2
        card = node["cards"][0]
        assert card["reserved_mib"] == 20480 and card["available_mib"] is None
        assert card["issues"] == ["VRAM_RESERVED"]
        third = dict(other.input, argv=["third"], min_free_mib=1)
        blocked = control.prepare(other.home, third)
        assert not blocked["ready"]
        assert blocked["choice"]["candidates"][0]["waiting"] == ["VRAM_RESERVED"]
    finish(peer, first)
    card = views.index(peer.home)["nodes"][0]["cards"][0]
    assert card["reserved_mib"] == 12288 and card["available_mib"] == 8192
    assert control.prepare(peer.home, dict(third, min_free_mib=8192))["ready"]
    assert not control.prepare(peer.home, dict(third, min_free_mib=8193))["ready"]
    with patch.object(transport, "_run", side_effect=other.receive):
        finish(other, second)
    assert verification.verify(peer.home)["ok"]
    assert views.index(peer.home)["nodes"][0]["cards"][0]["reserved_mib"] == 0
    assert not control.prepare(peer.home, third)["ready"]  # 100% without a local hold.


def test_shared_admission_prefers_an_unreserved_card_that_can_fit(peer):
    configure(peer)
    begin(peer)
    settings = dict(peer.input, gpu_uuid=None, argv=["auto"], min_free_mib=4096)
    observe(peer, 20480, 100, gpu(GPU2))
    plan = control.prepare(peer.home, settings)
    assert plan["ready"] and plan["placement"]["devices"] == [GPU2]
    assert "shared" not in plan["contract"]["gpu"]
    observe(peer, 20480, 100, gpu(GPU2, free_mib=4095))
    plan = control.prepare(peer.home, settings)
    assert plan["ready"] and plan["placement"]["devices"] == [GPU1]
    over = control.prepare(peer.home, dict(settings, min_free_mib=12289, gpu_uuid=GPU1))
    assert over["choice"]["candidates"][0]["waiting"] == ["VRAM_RESERVED"]
    observe(peer, 4095, 100)
    low = control.prepare(peer.home, settings)
    assert low["choice"]["candidates"][0]["waiting"] == ["VRAM_LOW"]
    observe(peer, 12288, None)
    unknown = control.prepare(peer.home, settings)
    assert unknown["choice"]["candidates"][0]["waiting"] == ["GPU_LOAD_UNKNOWN"]


@pytest.mark.parametrize("same_argv", [True, False])
def test_same_card_second_preview_cannot_reuse_first_allocation(peer, same_argv):
    configure(peer)
    begin(peer)
    observe(peer, 20480, 100)
    peer.input = dict(peer.input, argv=["second"])
    left = peer.prepare()
    if not same_argv:
        peer.input = dict(peer.input, argv=["independent"])
    right = peer.prepare()
    control.reservation(peer.home, left[0]["id"], *left[1:])
    with pytest.raises(Problem, match="RECONCILE_FIRST" if same_argv else "REVIEW_REQUIRED"):
        control.reservation(peer.home, right[0]["id"], *right[1:])
    assert peer.commands.count("submit") == 1


@pytest.mark.parametrize("case", ["cancel", "unknown", "unreachable", "ambiguous"])
def test_indeterminate_reservations_remain_exclusive(peer, case):
    configure(peer)
    if case == "ambiguous":
        peer.mode = "lose-submit"
        with pytest.raises(Problem, match="SSH_TIMEOUT"):
            begin(peer)
    else:
        run = begin(peer)
        if case == "cancel":
            control.recover(peer.home, run, "cancel", peer.recovery(run))
        elif case == "unknown":
            peer.live = False
            control.recover(peer.home, run, "status", peer.recovery(run))
        else:
            peer.mode = "lose-status"
            with pytest.raises(Problem, match="SSH_TIMEOUT"):
                control.recover(peer.home, run, "status", peer.recovery(run))
    observe(peer, 20480, 10)
    plan = control.prepare(peer.home, dict(peer.input, argv=["another"]))
    assert not plan["ready"]
    assert plan["choice"]["candidates"][0]["waiting"] == ["GPU_RESERVED"]
    assert peer.commands.count("submit") == 1


def test_live_vram_drop_after_shared_approval_never_submits(peer):
    configure(peer)
    begin(peer)
    observe(peer, 12288, 100)
    peer.input = dict(peer.input, argv=["second"])
    plan, scope, grant = peer.prepare()
    peer.device = dict(peer.device, free_mib=8191)
    with pytest.raises(Problem, match="INVALID_MESSAGE"):
        control.apply(peer.home, plan["id"], scope, grant)
    assert control.existing(peer.home, plan["run"])[1]["phase"] == "NOT_SENT"
    assert peer.commands.count("submit") == 1


@pytest.mark.parametrize("preflight,spawn", [(20480, 16384), (16384, 20480)])
def test_smaller_verified_starting_capacity_limits_later_reservations(peer, preflight, spawn):
    configure(peer, free=preflight)

    def change_after_preflight(*args, **kwargs):
        result = peer.receive(*args, **kwargs)
        if peer.commands[-1] == "preflight":
            peer.device = dict(peer.device, free_mib=spawn, used_mib=24576 - spawn)
        return result

    with patch.object(transport, "_run", side_effect=change_after_preflight):
        begin(peer)
    observe(peer, 20480, 100)
    next_job = dict(peer.input, argv=["second"])
    plan = control.prepare(peer.home, next_job)
    assert plan["contract"]["gpu"]["shared"] == dict(capacity_mib=16384, reserved_mib=8192)
    assert not control.prepare(peer.home, dict(next_job, min_free_mib=8193))["ready"]


def test_sharing_approval_expires_when_the_original_run_finishes(peer):
    configure(peer)
    first = begin(peer)
    observe(peer, 12288, 100)
    peer.input = dict(peer.input, argv=["second"])
    plan, confirm, grant = peer.prepare()
    finish(peer, first)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        control.apply(peer.home, plan["id"], confirm, grant)
    assert peer.commands.count("submit") == 1
    updated = control.prepare(peer.home, peer.input)
    assert updated["choice"]["candidates"][0]["waiting"] == ["GPU_UTILIZATION"]


def test_budget_must_match_physical_device_and_original_deployment(peer):
    configure(peer)
    first = begin(peer)
    plan, entry = control.existing(peer.home, first)
    hold = records.reservation(plan, entry)
    with records.browse(peer.home) as db:
        install = deployment.load(db, plan["deployment"])
    card = gpu(total_mib=24576, free_mib=12288, utilization=100)
    assert planning.shared_budget(card, install, [hold])["reserved_mib"] == 8192
    for changes in (dict(driver="560.2"), dict(total_mib=24575), dict(uuid=GPU2.upper())):
        assert planning.shared_budget(dict(card, **changes), install, [hold]) is None
    for extra in (
        dict(devices=[GPU1.upper()]),
        dict(hold, vram=dict(hold["vram"], deployment="x")),
    ):
        assert planning.shared_budget(card, install, [hold, extra]) is None
    with pytest.raises(Problem, match="LEDGER_CONFLICT"):
        records.reservation(plan, dict(entry, preflight=dict(entry["preflight"], contract="x")))


@pytest.mark.parametrize("version", [deployment.LEGACY, deployment.MULTICORE])
def test_legacy_load_cap_and_whole_card_exclusion_are_retained(tmp_path, version):
    fixture = Local(tmp_path, version=version)
    with patch.object(transport, "_run", side_effect=fixture.receive):
        fixture.setup()
        configure(fixture, free=23552, utilization=6)
        fixture.input.update(seconds=90)
        rejected = control.prepare(fixture.home, fixture.input)
        assert rejected["choice"]["candidates"][0]["waiting"] == ["RUNNER_GPU_LIMIT"]
        observe(fixture, 23552, 5)
        run = begin(fixture)
        plan, entry = control.existing(fixture.home, run)
        contract = plan["contract"]
        assert "runner" not in contract and "vram" not in records.reservation(plan, entry)
        actual = entry["preflight"]["observed"]
        with pytest.raises(Problem):
            evidence.admission(contract, dict(actual, gpu=dict(actual["gpu"], utilization=6)))
        shared = dict(reserved_mib=8192, capacity_mib=23552)
        with pytest.raises(Problem):
            wire.contract(dict(contract, gpu=dict(contract["gpu"], shared=shared)))
        other = control.prepare(fixture.home, dict(fixture.input, argv=["other"]))
        assert other["choice"]["candidates"][0]["waiting"] == ["GPU_RESERVED"]
