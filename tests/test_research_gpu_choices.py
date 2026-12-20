"""Synthetic GPU placement. Keep real memory observations distinct from eligibility."""

from unittest.mock import patch

import pytest
from test_research_control import authorize, capacity
from test_research_control import peer as peer
from test_research_reading import finish

from labmoor import transport
from labmoor.private import Problem, digest, encode
from labmoor.research import (
    access,
    actions,
    control,
    evidence,
    planning,
    records,
    verification,
    views,
    workspace,
)
from labmoor.research.exposure import Catalog
from labmoor.scheduling import store

GPU1 = "gpu-11111111-2222-3333-4444-555555555555"
GPU2 = "gpu-11111111-2222-3333-4444-666666666666"


def gpu(uuid=GPU1, **changes):
    details = dict(
        uuid="GPU-" + uuid[4:],
        model="Synthetic GPU",
        driver="560.1",
        free_mib=7168,
        total_mib=8192,
        utilization=5,
    )
    return {**details, **changes}


def hardware(peer, cards):
    """Install synthetic inventory observations, never an interpreter or device."""

    def component(i):
        return dict(
            identity=[1, i, 101, 1, 0o40700],
            writable=False,
            sticky=False,
            acl=dict(access=None, default=None),
            mount=dict(id=1, fs="ext4", source=digest("device"), noexec=False, readonly=False),
        )

    env = dict(prefix="/example", python="python", cooperative=False)
    peer.profile["environments"] = {"Tensor": env}
    observation = dict(
        prefix=dict(physical=env["prefix"], chain=[component(1), component(2)], aliases={}),
        shared=[],
        cooperative=False,
        conda=dict(count=32),
        executable="/example/bin/python",
        python=dict(name="python", links=[], file=[1, 3, 101, 1, 0o100700]),
        binary=digest("binary"),
        lib=digest("lib"),
        version="python3.11",
        library_versions=[],
        site="/example/lib/python3.11/site-packages",
        packages=digest("metadata"),
        core=["torch-2.6.0+cu124.dist-info"],
        ignored_hooks=0,
        torch=dict(found=True),
    )
    found = dict(evidence=observation, fingerprint=digest(observation))
    peer.report["environments"] = dict(Tensor=dict(ok=True, result=found))
    workspace.associate(
        peer.home, peer.host.id, peer.profile, install=peer.plan["target"]["folder"]
    )
    peer.update()
    access.keep(peer.home, peer.host, "system", peer.binding, dict(capacity(), gpus=cards))
    return dict(peer.input, gpu_count=1, min_free_mib=4096, environment="Tensor")


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"free_mib": 4095}, "VRAM_LOW"),
        ({"utilization": 81}, "GPU_UTILIZATION"),
        ({"utilization": 100}, "GPU_UTILIZATION"),
        ({"utilization": None}, "GPU_LOAD_UNKNOWN"),
        ({"driver": None}, "GPU_DRIVER_UNKNOWN"),
        ({"total_mib": None}, "GPU_CAPACITY_UNKNOWN"),
        ({"free_mib": None}, "VRAM_UNKNOWN"),
        ({"free_mib": 3500, "total_mib": 3600}, "VRAM_LOW"),
    ],
)
def test_device_observations_survive_screening(peer, changes, reason):
    original = gpu(**changes)
    settings = hardware(peer, [original])
    with patch.object(transport, "_run") as run:
        plan = control.prepare(peer.home, settings)
        view = views.preview(Catalog(peer.home), plan)
        index = views.index(peer.home)
        run.assert_not_called()
    choice = view["choices"][0]
    assert not view["ready"] and choice["status"] == "WAITING"
    assert reason in choice["waiting"]
    projected = choice["devices"][0]
    assert projected["issues"] == [reason] and projected["selected"]
    assert projected["free_mib"] == original["free_mib"]
    assert index["nodes"][0]["cards"][0]["free_mib"] == original["free_mib"]
    assert GPU1[4:].encode() not in encode([view, index])
    with access.transaction(peer.home) as db:
        assert access.latest(db, peer.host.id, "system")["body"]["gpus"] == [original]


def test_skip_busy_large_device_and_show_pinned_wait(peer):
    settings = hardware(peer, [gpu(total_mib=24576, free_mib=24000, utilization=98), gpu(GPU2)])
    plan = control.prepare(peer.home, settings)
    assert plan["ready"] and plan["contract"]["gpu"]["uuid"] == GPU2
    view = views.preview(Catalog(peer.home), plan)
    first, second = view["choices"][0]["devices"]
    assert not first["selected"] and first["issues"] == ["GPU_UTILIZATION"]
    assert second["selected"] and second["issues"] == []
    pinned = control.prepare(peer.home, dict(settings, gpu_uuid=GPU1))
    assert not pinned["ready"] and pinned["placement"]["devices"] == [GPU1]
    assert pinned["choice"]["candidates"][0]["waiting"] == ["GPU_UTILIZATION"]


@pytest.mark.parametrize("utilization", [0, 5, 6, 80])
def test_vram_resident_card_passes_planning_launch_replay_and_recovery(peer, utilization):
    settings = hardware(peer, [gpu(total_mib=24576, free_mib=4096, utilization=utilization)])
    peer.input = dict(settings, gpu_uuid=GPU1, seconds=0)
    peer.environment = peer.report["environments"]["Tensor"]["result"]["fingerprint"]
    peer.device = dict(
        uuid=GPU1,
        driver="560.1",
        total_mib=24576,
        free_mib=4096,
        used_mib=20480,
        utilization=utilization,
    )
    peer.cuda = dict(
        uuid=GPU1,
        count=1,
        integer_result=[4, 6],
        torch="2.6.0",
        cuda="12.4",
        driver_api=12040,
        total_mib=24576,
    )
    node = views.index(peer.home)["nodes"][0]
    assert node["cards"][0]["available_mib"] == 4096
    plan, confirm, _ = peer.prepare()
    assert plan["contract"]["gpu"]["uuid"] == GPU1
    review = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
    shown = views.review(Catalog(peer.home), review)
    assert shown["gpu_admission"] == dict(max_utilization=80, shared=None)
    assert shown["runtime_limit_seconds"] is None
    view = actions.perform(peer.home, review, actions.approved(review, "terminal"))
    assert view["execution"] == "RUNNING" and view["held"]
    other = control.prepare(peer.home, dict(settings, argv=["next"]))
    assert not other["ready"] and "VRAM_RESERVED" in other["choice"]["candidates"][0]["waiting"]
    run = plan["run"]
    finish(peer, run)
    assert verification.verify(peer.home)["ok"]
    checks = views.detail(peer.home, run)["checks"]
    assert [c["gpu"]["used_mib"] for c in checks] == [20480, 20480]
    assert control.prepare(peer.home, settings)["ready"]
    assert peer.commands.count("submit") == 1
    _, entry = control.existing(peer.home, run)
    old = dict(plan["contract"])
    del old["runner"]
    with pytest.raises(Problem, match="INVALID_MESSAGE"):
        evidence.admission(old, entry["preflight"]["observed"])


@pytest.mark.parametrize("change", [dict(utilization=81), dict(free_mib=4095), dict(used_mib=8193)])
def test_invalid_live_sample_never_crosses_send_fence(peer, change):
    peer.input = hardware(peer, [gpu(free_mib=4096, utilization=0)])
    peer.environment = peer.report["environments"]["Tensor"]["result"]["fingerprint"]
    peer.device = dict(
        uuid=GPU1,
        driver="560.1",
        total_mib=8192,
        free_mib=4096,
        used_mib=4096,
        utilization=0,
    )
    peer.device.update(change)
    plan, confirm, grant = peer.prepare()
    with pytest.raises(Problem, match="INVALID_MESSAGE"):
        control.apply(peer.home, plan["id"], confirm, grant)
    assert peer.commands[-1] == "preflight" and "submit" not in peer.commands
    assert control.existing(peer.home, plan["run"])[1]["phase"] == "NOT_SENT"


def test_reserved_gpu_and_no_cpu_side_effect(peer):
    settings = hardware(peer, [gpu(), gpu(GPU2)])
    hold = dict(host=peer.host.id, run_id="held", devices=[GPU1], cpu=1, memory_mib=1024)
    with patch.object(store, "reservations", return_value=[hold]):
        plan = control.prepare(peer.home, settings)
    assert plan["ready"] and plan["placement"]["devices"] == [GPU2]
    assert views.preview(Catalog(peer.home), plan)["choices"][0]["devices"][0]["issues"] == [
        "GPU_RESERVED"
    ]
    assert control.prepare(peer.home, peer.input)["ready"]
    assert planning.device_issues(gpu()) == []


def test_three_independent_jobs_on_one_host_keep_physical_reservations(peer):
    cards = [GPU1, GPU2, "gpu-11111111-2222-3333-4444-777777777777"]
    settings = hardware(peer, [gpu(key) for key in cards])
    settings.update(seconds=1800)
    held = []
    for i, key in enumerate(cards):
        request = dict(settings, argv=[str(i)])
        plan = control.prepare(peer.home, request)
        assert plan["ready"] and plan["placement"]["devices"] == [key]
        # Stop at the real reservation fence. No device or transport is used.
        scope = records.plan_digest(plan)
        grant = authorize(peer.home, peer.host, ["hello", "preflight", "submit"], scope)
        control.reservation(peer.home, plan["id"], scope, grant)
        held.append(plan["run"])
        pinned = control.prepare(peer.home, dict(settings, argv=["pinned"], gpu_uuid=key))
        assert (
            not pinned["ready"] and "GPU_RESERVED" in pinned["choice"]["candidates"][0]["waiting"]
        )
        with pytest.raises(Problem, match="RECONCILE_FIRST"):
            control.prepare(peer.home, request)
    final = control.prepare(peer.home, dict(settings, argv=["fourth"]))
    assert not final["ready"] and final["choice"]["candidates"][0]["waiting"] == ["GPU_RESERVED"]
    node = views.index(peer.home)["nodes"][0]
    assert node["budget"]["gpu_total"] == 3 and node["budget"]["gpu_limit"] is None
    assert node["budget"]["cpu"] == 3
    assert {r["run"] for r in node["budget"]["reservations"]} == set(held)
    assert all(c["reserved"] for c in node["cards"])
    assert "submit" not in peer.commands


def test_two_previews_cannot_double_book_a_card(peer):
    request = hardware(peer, [gpu(), gpu(GPU2)])
    peer.input = request
    first = peer.prepare()
    peer.input = dict(request, argv=["different"])
    second = peer.prepare()
    control.reservation(peer.home, first[0]["id"], *first[1:])
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        control.reservation(peer.home, second[0]["id"], *second[1:])
    assert "submit" not in peer.commands


def test_parallel_send_fences_and_per_device_release(peer):
    cards = [GPU1, GPU2, "gpu-11111111-2222-3333-4444-777777777777"]
    settings = hardware(peer, [gpu(key) for key in cards])
    peer.environment = peer.report["environments"]["Tensor"]["result"]["fingerprint"]
    for i, key in enumerate(cards):
        peer.events = []
        peer.input = dict(settings, argv=[str(i)], seconds=1800)
        plan, confirm, grant = peer.prepare()
        assert plan["contract"]["gpu"]["uuid"] == key
        peer.device = dict(
            uuid=key, driver="560.1", total_mib=8192, free_mib=7168, used_mib=1024, utilization=5
        )
        peer.cuda = dict(
            uuid=key,
            count=1,
            integer_result=[4, 6],
            torch="2.6.0",
            cuda="12.4",
            driver_api=12040,
            total_mib=8192,
        )
        if i == 0:
            peer.mode = "lose-submit"
            with pytest.raises(Problem, match="SSH_TIMEOUT"):
                control.apply(peer.home, plan["id"], confirm, grant)
            peer.mode = None
        else:
            result = control.apply(peer.home, plan["id"], confirm, grant)
            assert result["held"] and result["execution"] == "RUNNING"
    assert verification.verify(peer.home)["ok"]
    assert views.index(peer.home)["nodes"][0]["budget"]["gpu_total"] == 3
    finish(peer, plan["run"])
    next_plan = control.prepare(peer.home, dict(settings, argv=["another"], seconds=1800))
    assert next_plan["ready"] and next_plan["placement"]["devices"] == [cards[-1]]
    assert views.index(peer.home)["nodes"][0]["budget"]["gpu_total"] == 2
    assert peer.commands.count("submit") == 3
