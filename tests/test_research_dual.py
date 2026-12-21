"""Ordered, all-or-nothing dual CUDA admission. No hardware, driver or SSH required."""

import ctypes
import os
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import pytest
from test_research_control import Local, capacity
from test_research_control import peer as peer
from test_research_gpu_choices import GPU1, GPU2, gpu, hardware
from test_research_reading import begin, finish

from labmoor import transport
from labmoor.private import Problem, encode
from labmoor.research import (
    access,
    actions,
    admission,
    control,
    deployment,
    entry,
    evidence,
    monitor,
    records,
    reporting,
    supervision,
    verification,
    views,
)
from labmoor.research import protocol as wire
from labmoor.research.exposure import Catalog


def dual(peer, pins=None):
    settings = hardware(peer, [gpu(), gpu(GPU2, free_mib=6144)])
    peer.input = dict(settings, gpu_count=2, gpu_uuid=pins, seconds=0)
    peer.environment = peer.report["environments"]["Tensor"]["result"]["fingerprint"]
    peer.device = [
        dict(
            uuid=key,
            driver="560.1",
            total_mib=8192,
            free_mib=free,
            used_mib=8192 - free,
            utilization=5,
        )
        for key, free in ((GPU1, 7168), (GPU2, 6144))
    ]
    peer.cuda = [
        dict(
            uuid=key,
            count=2,
            integer_result=[4, 6],
            torch="2.6.0",
            cuda="12.4",
            driver_api=12040,
            total_mib=8192,
        )
        for key in (GPU1, GPU2)
    ]
    if pins == [GPU2, GPU1]:
        peer.device.reverse()
        peer.cuda.reverse()


@pytest.mark.parametrize("pins", [None, [GPU2, GPU1]])
def test_pair_approval_evidence_monitoring_release_and_reporting(peer, pins):
    dual(peer, pins)
    selected = pins or [GPU1, GPU2]
    plan, confirm, _ = peer.prepare()
    cat = Catalog(peer.home)
    public = cat.settings(peer.input)
    with records.browse(peer.home) as db:
        assert cat.private_settings(public, db) == peer.input
    assert plan["placement"]["devices"] == selected
    contract = plan["contract"]
    assert [c["uuid"] for c in contract["gpu"]] == selected
    env = supervision.environment(peer.home, contract, None)
    assert env["CUDA_VISIBLE_DEVICES"].lower().split(",") == selected
    decision = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
    review = views.review(cat, decision)
    assert [row["max_utilization"] for row in review["gpu_admissions"]] == [80, 80]
    run = actions.perform(peer.home, decision, actions.approved(decision, "terminal"))["run"]
    detail = views.detail(peer.home, run)
    assert [c["suffix"] for c in detail["runtime"]["devices"]] == [k[-8:] for k in selected]
    assert [len(row["devices"]) for row in detail["checks"]] == [2, 2]
    node = views.index(peer.home)["nodes"][0]
    assert node["runner"]["max_gpu"] == 2
    assert len(monitor.admitted(cat, plan)["devices"]) == 2
    assert [card["reserved_mib"] for card in node["cards"]] == [4096, 4096]
    assert [card["available_mib"] for card in node["cards"]] == [3072, 2048]
    assert node["budget"]["reservations"][0]["gpu_count"] == 2
    for key in selected:
        assert key[4:].encode() not in encode([detail, review, node, public])
    after = dict(peer.input, min_free_mib=2049, argv=["other"])
    wait = control.prepare(peer.home, after)
    assert not wait["ready"] and "VRAM_RESERVED" in wait["choice"]["candidates"][0]["waiting"]
    single = control.prepare(peer.home, dict(after, gpu_count=1, gpu_uuid=None))
    assert single["placement"]["devices"] == [GPU1]
    next_pair = control.prepare(peer.home, dict(after, min_free_mib=2048))
    assert [card["shared"]["reserved_mib"] for card in next_pair["contract"]["gpu"]] == [4096] * 2
    finish(peer, run)
    assert all(c["reserved_mib"] == 0 for c in views.index(peer.home)["nodes"][0]["cards"])
    assert control.prepare(peer.home, after)["ready"]
    assert verification.verify(peer.home)["ok"]
    report, _, _ = reporting.capture(peer.home, [dict(run=run, metric=None)])
    request = report["experiments"][0]["request"]
    assert request["gpu_count"] == 2 and request["min_free_mib"] == 4096


@pytest.mark.parametrize("pins", [GPU1, [GPU1], [], [GPU1, GPU1], [GPU1, GPU2, GPU2], [1, GPU2]])
def test_pin_requires_exactly_two_distinct_physical_uuids(peer, pins):
    dual(peer, pins)
    with pytest.raises(Problem):
        control.prepare(peer.home, peer.input)
    assert "submit" not in peer.commands


@pytest.mark.parametrize(
    "changes,reason",
    [
        (None, "GPU_COUNT"),
        (dict(free_mib=4095), "VRAM_LOW"),
        (dict(utilization=81), "GPU_UTILIZATION"),
        (dict(utilization=None), "GPU_LOAD_UNKNOWN"),
    ],
)
def test_cannot_replace_missing_busy_or_small_second_card_with_first(peer, changes, reason):
    dual(peer)
    cards = [gpu()] + ([gpu(GPU2, **changes)] if changes else [])
    access.keep(peer.home, peer.host, "system", peer.binding, dict(capacity(), gpus=cards))
    plan = control.prepare(peer.home, peer.input)
    row = plan["choice"]["candidates"][0]
    assert not plan["ready"] and reason in row["blocked"] + row["waiting"]
    assert plan["contract"] is None


@pytest.mark.parametrize("version", [deployment.LEGACY, deployment.MULTICORE, wire.SHARING])
def test_old_runners_stay_single_card(tmp_path, version):
    other = Local(tmp_path, version=version)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
        dual(other)
        blocked = control.prepare(other.home, dict(other.input, seconds=300))
        assert "RUNNER_GPU_COUNT" in blocked["choice"]["candidates"][0]["blocked"]
        assert not blocked["ready"] and "submit" not in other.commands
        if version == wire.SHARING:
            other.input["gpu_count"] = 1
            other.device, other.cuda = other.device[0], dict(other.cuda[0], count=1)
            run = begin(other)
            plan, _ = control.existing(other.home, run)
            assert plan["contract"]["runner"] == version
            assert plan["contract"]["inputs"]["seconds"] == 0
            assert views.index(other.home)["nodes"][0]["cards"][0]["reserved_mib"] == 4096
            finish(other, run)
            assert verification.verify(other.home)["ok"]


def test_late_capacity_change_and_lost_submission_never_downgrade(peer):
    dual(peer)
    plan, scope, grant = peer.prepare()
    peer.device[1]["free_mib"] = 4095
    with pytest.raises(Problem, match="INVALID_MESSAGE"):
        control.apply(peer.home, plan["id"], scope, grant)
    assert "submit" not in peer.commands
    peer.device[1]["free_mib"] = 6144
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        begin(peer)
    for key in (GPU1, GPU2):
        other = dict(peer.input, argv=["other"], gpu_uuid=key, gpu_count=1)
        wait = control.prepare(peer.home, other)
        assert not wait["ready"] and "GPU_RESERVED" in wait["choice"]["candidates"][0]["waiting"]
    assert peer.commands.count("submit") == 1


def test_runner_checks_both_cards_against_one_observation_and_verified_order(peer):
    dual(peer, [GPU2, GPU1])
    contract = peer.prepare()[0]["contract"]
    requested = contract["gpu"]
    for invalid in (
        [requested[0]],
        [requested[0]] * 2,
        [None, None],
        [requested[0], dict(requested[1], min_free_mib=1)],
    ):
        with pytest.raises(Problem):
            wire.contract(dict(contract, gpu=invalid))
    with pytest.raises(Problem):
        wire.contract(dict(contract, runner=wire.SHARING))
    cards = [gpu(), gpu(GPU2, free_mib=6144)]
    samples = [dict(uuid=g["uuid"], physical=True, used_mib=g["used_mib"]) for g in peer.device]
    with (
        patch.object(admission._probe, "metadata", return_value="MemAvailable: 8388608 kB"),
        patch.object(admission._probe, "tool", return_value=(dict(category="OK"), b"")) as query,
        patch.object(admission._probe, "devices", return_value=cards),
        patch.object(admission, "occupancy", return_value=samples) as occupancy,
    ):
        actual = admission.capacity(contract["inputs"], requested)
        assert actual["gpu"] == peer.device
        assert query.call_count == occupancy.call_count == 1
        samples[1]["physical"] = False
        with pytest.raises(Problem, match="GPU_CHANGED"):
            admission.capacity(contract["inputs"], requested)
    actual.update(environment=peer.environment, references=[])
    evidence.admission(contract, actual)
    for bad in (None, peer.device[0], peer.device[::-1], [peer.device[0]] * 2):
        with pytest.raises(Problem):
            evidence.admission(contract, dict(actual, gpu=bad))
    ready = dict(pid=7, python=[3, 11, 0], packages=[], executable=[2, 3], gpu=peer.cuda)
    evidence.startup(contract, ready, dict(pid=7), [2, 3])
    for bad in (
        peer.cuda[0],
        peer.cuda[::-1],
        [peer.cuda[0]] * 2,
        [peer.cuda[0], dict(peer.cuda[1], count=1)],
        [peer.cuda[0], dict(peer.cuda[1], total_mib=1024)],
    ):
        with pytest.raises(Problem):
            evidence.startup(contract, dict(ready, gpu=bad), dict(pid=7), [2, 3])


def test_child_proves_each_cuda_context_and_restores_device_zero():
    selected = [GPU2, GPU1]
    switches, syncs = [], []

    class Tensor:
        is_cuda = True

        def __init__(self, values, *, dtype, device):
            self.values = values
            assert device == f"cuda:{switches[-1]}"
            self.device = SimpleNamespace(index=switches[-1])

        def __add__(self, other):
            self.values = [a + b for a, b in zip(self.values, other.values, strict=True)]
            return self

        def cpu(self):
            return self

        def tolist(self):
            return self.values

    def write_uuid(ptr, device):
        ctypes.memmove(ptr, UUID(selected[switches[-1]][4:]).bytes, 16)
        return 0

    cuda = SimpleNamespace(
        is_available=lambda: True,
        device_count=lambda: 2,
        set_device=switches.append,
        synchronize=lambda: syncs.append(switches[-1]),
        get_device_properties=lambda i: SimpleNamespace(total_memory=(8192 + i) * 1024**2),
    )
    torch = SimpleNamespace(
        cuda=cuda, tensor=Tensor, int32=1, __version__="2.6.0", version=SimpleNamespace(cuda="12.4")
    )
    driver = SimpleNamespace(
        cuCtxGetDevice=lambda p: 0, cuDeviceGetUuid=write_uuid, cuDriverGetVersion=lambda p: 0
    )
    with (
        patch.dict(os.environ, CUDA_VISIBLE_DEVICES=",".join(selected)),
        patch.object(entry.ctypes, "CDLL", return_value=driver),
        patch.object(entry.importlib, "import_module", return_value=torch),
    ):
        actual = entry.cuda(2)
        assert [g["uuid"] for g in actual] == selected
        assert switches == [0, 1, 0] and syncs == [0, 1]
        assert [g["total_mib"] for g in actual] == [8192, 8193]
        selected[1] = selected[0]
        with pytest.raises(ValueError, match="STARTUP_MISMATCH"):
            entry.cuda(2)
