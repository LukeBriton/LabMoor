"""Synthetic GPU placement. Keep real memory observations distinct from eligibility."""

from unittest.mock import patch

import pytest
from test_research_control import capacity
from test_research_control import peer as peer

from labmoor import transport
from labmoor.private import digest, encode
from labmoor.research import access, control, planning, views, workspace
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
        ({"free_mib": 7167}, "GPU_FOOTPRINT"),
        ({"utilization": 6}, "GPU_UTILIZATION"),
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
    settings = hardware(peer, [gpu(total_mib=24576, free_mib=24000, utilization=7), gpu(GPU2)])
    plan = control.prepare(peer.home, settings)
    assert plan["ready"] and plan["contract"]["gpu"]["uuid"] == GPU2
    view = views.preview(Catalog(peer.home), plan)
    first, second = view["choices"][0]["devices"]
    assert not first["selected"] and first["issues"] == ["GPU_UTILIZATION"]
    assert second["selected"] and second["issues"] == []
    pinned = control.prepare(peer.home, dict(settings, gpu_uuid=GPU1))
    assert not pinned["ready"] and pinned["placement"]["devices"] == [GPU1]
    assert pinned["choice"]["candidates"][0]["waiting"] == ["GPU_UTILIZATION"]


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
