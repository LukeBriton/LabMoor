"""Offline controls and independent checks of old and current resource declarations."""

import sys
from unittest.mock import patch

import pytest
from test_agent_study import declaration
from test_controller_decisions import project, queue, write
from test_controller_decisions import root as root
from test_controller_racing import consent, detail, launch
from test_research_control import Local, capacity
from test_research_control import peer as peer
from test_research_directory_capacity import profile
from test_research_dual import dual
from test_research_gpu_choices import GPU2, gpu, hardware
from test_research_reading import finish

from labmoor import operator_limits as limits
from labmoor import transport
from labmoor.agent import study
from labmoor.controller import store, worker
from labmoor.private import Problem
from labmoor.research import (
    access,
    actions,
    admission,
    control,
    deployment,
    protocol,
    views,
    workspace,
)
from labmoor.research.exposure import Catalog
from labmoor.snapshot.policy import hash_bytes


def test_original_dual_archive_and_new_memory_are_both_available(peer):
    assert (
        hash_bytes(deployment.archive("research-3.4"))
        == "405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc"
    )
    dual(peer)
    contract = peer.prepare()[0]["contract"]
    larger = dict(contract, inputs=dict(contract["inputs"], memory_mib=65536))
    protocol.contract(larger)
    with pytest.raises(Problem):
        protocol.contract(dict(larger, runner="research-3.4"))
    protocol.contract(dict(contract, runner="research-3.4"))


def test_large_memory_does_not_manufacture_capacity(peer):
    with patch.object(transport, "_run", side_effect=AssertionError):
        review = control.prepare(peer.home, dict(peer.input, memory_mib=65536))
        assert not review["ready"]
        assert "MEMORY" in str(review["choice"]["candidates"][0])
        with pytest.raises(Problem, match="LIMIT_MEMORY_MIB"):
            control.prepare(peer.home, dict(peer.input, memory_mib=65537))


def test_new_protocol_does_not_truncate_ordered_devices(peer):
    dual(peer)
    contract = peer.prepare()[0]["contract"]
    first = contract["gpu"][0]
    cards = [dict(first, uuid=f"gpu-{i:08x}-1234-1234-1234-123456789012") for i in range(8)]
    protocol.contract(dict(contract, gpu=cards))
    assert protocol.devices(cards) == cards
    for broken in [
        cards + [first],
        cards[:-1] + [cards[0]],
        cards[:-1] + [dict(cards[-1], min_free_mib=1)],
    ]:
        with pytest.raises(Problem):
            protocol.contract(dict(contract, gpu=broken))
    with pytest.raises(Problem):
        protocol.contract(dict(contract, gpu=cards, runner="research-3.4"))
    with pytest.raises(Problem):
        workspace.job(
            dict(peer.input, gpu_count=8, gpu_uuid=[c["uuid"] for c in cards[:7]]),
            contract["inputs"]["manifest"],
        )


def change(home, **values):
    before = limits.review(home, {})
    stage = limits.review(home, values)
    assert stage["changes"] and not stage["saved"]
    assert limits.review(home, {}) == before
    result = limits.review(home, values, confirm=stage["confirm"], expected=before["base"])
    assert result["saved"] and result["generation"] == before["generation"] + 1
    assert limits.review(home, {})["values"] == result["values"]
    return result


def test_independent_review_and_expiry(peer, tmp_path):
    path = peer.home / limits.FILE
    assert not path.exists()
    with patch.object(transport, "_run", side_effect=AssertionError):
        with patch.object(limits.time, "time", return_value=1800000000):
            staged = limits.review(peer.home, dict(memory_mib=131072))
        with (
            patch.object(limits.time, "time", return_value=1800000300),
            pytest.raises(Problem, match="REVIEW_EXPIRED"),
        ):
            limits.review(peer.home, dict(memory_mib=131072), confirm=staged["confirm"])
        assert not path.exists()
        change(peer.home, seconds=3600, log_mib=128, artifact_mib=32, cpu=7, memory_mib=131072)
        with pytest.raises(Problem, match="LIMITS_CHANGED"):
            limits.review(peer.home, {}, expected=staged["base"])
        for params in (
            {"gpu_count": 9},
            {"memory_mib": True},
            {"cpu": 0},
            {"gpu_utilization": 101},
            {"secrets": 1},
        ):
            with pytest.raises(Problem):
                limits.review(peer.home, params)
        for k, v in (
            ("seconds", 0),
            ("seconds", 3601),
            ("cpu", 8),
            ("log_bytes", 129 * limits.MIB),
            ("artifact_bytes", 33 * limits.MIB),
        ):
            with pytest.raises(Problem, match="LIMIT_"):
                control.prepare(peer.home, {**peer.input, k: v})
        raw = path.read_bytes()
        other = tmp_path / "副本"
        other.mkdir()
        other_home = Local(other).home
        (other_home / limits.FILE).write_bytes(raw)
        with pytest.raises(Problem, match="LIMITS_CHANGED"):
            limits.current(other_home)
        path.write_bytes(raw + b" ")
        with pytest.raises(Problem, match="LIMITS_CHANGED"):
            limits.current(peer.home)


def test_more_directories_and_inputs_without_data_access(peer):
    target = profile(256)
    target["environments"] = {
        f"Env{i}": dict(prefix=f"/env{i}", cooperative=False, python="python") for i in range(32)
    }
    change(peer.home, resources=256, environments=32, references=32)
    with patch.object(transport, "_run", side_effect=AssertionError):
        workspace.associate(peer.home, peer.host.id, target)
        assert workspace.host_profile(peer.home, peer.host.id)["target"] == target
        items = [dict(name=k, kind="model") for k in list(target["resources"])[:32]]
        spec = dict(peer.input, references=items)
        limits.check_job(peer.home, spec)
        change(peer.home, resources=5, references=1, environments=1)
        assert workspace.host_profile(peer.home, peer.host.id)["target"] == target
        with pytest.raises(Problem, match="RESOURCE_DIRECTORY_LIMIT"):
            workspace.associate(peer.home, peer.host.id, target)
        with pytest.raises(Problem, match="INVALID_RESOURCES"):
            limits.check_job(peer.home, spec)


def test_adjusted_high_utilization_is_in_contract_and_rechecked_per_card(peer):
    dual(peer)
    observed = [gpu(utilization=100), gpu(GPU2, utilization=96, free_mib=6144)]

    def observe(cards):
        access.keep(peer.home, peer.host, "system", peer.binding, dict(capacity(), gpus=cards))

    observe(observed)
    assert not control.prepare(peer.home, peer.input)["ready"]
    change(peer.home, gpu_utilization=100)
    for card, load in zip(peer.device, (100, 96), strict=True):
        card["utilization"] = load
    plan, confirm, _ = peer.prepare()
    contract = plan["contract"]
    assert [protocol.card_limit(c) for c in contract["gpu"]] == [100, 100]
    review = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
    public = views.review(Catalog(peer.home), review)
    assert [i["max_utilization"] for i in public["gpu_admissions"]] == [100, 100]
    use = [dict(uuid=c["uuid"], physical=True, used_mib=c["used_mib"]) for c in peer.device]
    second = contract["gpu"][1]
    assert admission.device(second, observed, use)["utilization"] == 96
    for kwargs, reason in (({"free_mib": 4095}, "VRAM_LOW"), ({"utilization": None}, "GPU_BUSY")):
        changed = [observed[0], dict(observed[1], **kwargs)]
        with pytest.raises(Problem, match=reason):
            admission.device(second, changed, use)
        observe(changed)
        assert not control.prepare(peer.home, peer.input)["ready"]
    observe(observed)
    with pytest.raises(Problem, match="OBSERVATION_REPLACED"):
        actions.perform(peer.home, review, actions.approved(review, "terminal"))
    plan, confirm, _ = peer.prepare()
    review = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
    run = actions.perform(peer.home, review, actions.approved(review, "terminal"))["run"]
    pending = control.prepare(peer.home, dict(peer.input, argv=["other"], min_free_mib=2049))
    assert not pending["ready"]
    assert "VRAM_RESERVED" in pending["choice"]["candidates"][0]["waiting"]
    finish(peer, run)


def test_eight_cards_from_settings_to_checked_synthetic_execution(peer):
    dual(peer)
    keys = [f"gpu-{i:08x}-1234-1234-1234-123456789012" for i in range(8)]
    cards = [gpu(k) for k in keys]
    access.keep(peer.home, peer.host, "system", peer.binding, dict(capacity(), gpus=cards))
    peer.measured_memory = 16384
    peer.input.update(gpu_count=8, gpu_uuid=keys[::-1], memory_mib=12288)
    peer.device = [dict(peer.device[0], uuid=k) for k in keys[::-1]]
    peer.cuda = [dict(peer.cuda[0], uuid=k, count=8) for k in keys[::-1]]
    plan, confirm, _ = peer.prepare()
    assert plan["placement"]["devices"] == keys[::-1]
    review = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
    assert len(views.review(Catalog(peer.home), review)["gpu_admissions"]) == 8
    run = actions.perform(peer.home, review, actions.approved(review, "terminal"))["run"]
    assert len(views.detail(peer.home, run)["runtime"]["devices"]) == 8
    finish(peer, run)


def test_adjusted_threshold_invalidates_earlier_approval(peer):
    dual(peer)
    change(peer.home, gpu_utilization=100)
    plan, confirm, _ = peer.prepare()
    review = actions.preview(peer.home, "launch", dict(plan=plan["id"], confirm=confirm))
    change(peer.home, gpu_utilization=60)
    with pytest.raises(Problem):
        actions.perform(peer.home, review, actions.approved(review, "terminal"))
    assert "submit" not in peer.commands


def test_legacy_limits_remain_even_when_local_caps_allow_more(tmp_path):
    old = Local(tmp_path, version="research-3.4")
    with patch.object(transport, "_run", side_effect=old.receive):
        old.setup()
    change(old.home, log_mib=128, artifact_mib=32, gpu_utilization=100)
    with patch.object(transport, "_run", side_effect=AssertionError):
        spec = dict(
            old.input, memory_mib=12288, log_bytes=80 * limits.MIB, artifact_bytes=20 * limits.MIB
        )
        plan = control.prepare(old.home, spec)
        assert not plan["ready"]
        assert {"RUNNER_MEMORY_LIMIT", "RUNNER_LOG_LIMIT", "RUNNER_ARTIFACT_LIMIT"} <= set(
            plan["choice"]["candidates"][0]["blocked"]
        )
        spec = hardware(old, [gpu(utilization=99)])
        assert not control.prepare(old.home, spec)["ready"]


def test_cpu_project_workers_and_search_budget(root):
    change(
        root.home, workers=3, project_workers=1, race_trials=2, grant_seconds=300, grant_drafts=0
    )
    with store.authority(root) as service:
        assert service.workers == 3
        key = project(service)
        a, b = queue(service, key, seeds=[1, 2])
        other = queue(service, project(service, "项目二"))[0]
        assert worker.claim(service) == a
        assert worker.claim(service) == other
        assert worker.claim(service) is None
        worker.execute(service, a)
        assert worker.claim(service) == b
        worker.execute(service, b)
        worker.execute(service, other)
        with pytest.raises(Problem, match="SEARCH_TRIAL_LIMIT"):
            consent(service, key)
        with pytest.raises(Problem, match="GRANT_TIME_LIMIT"):
            write(service, "grant", project=key, role="prepare", seconds=600)
        actor = write(service, "grant", project=key, role="prepare", seconds=120)["grant"]["id"]
        with pytest.raises(Problem, match="DRAFT_LIMIT"):
            write(service, "draft", actor=actor, project=key, seeds=[1], rates=[10], epochs=1)
        stage = limits.review(root.home, dict(workers=1))
        with pytest.raises(Problem, match="CONTROLLER_BUSY"):
            limits.review(root.home, dict(workers=1), confirm=stage["confirm"])

    with pytest.raises(Problem, match="ACTIVE_DRAFT_GRANT"):
        change(root.home, grant_drafts=1)


def test_reduced_search_limit_only_blocks_new_admissions(root):
    with store.authority(root) as service:
        key = project(service)
        active = [launch(service, key) for _ in range(2)]
    change(root.home, race_active=1)
    with store.authority(root) as service:
        for item in active:
            assert detail(service, item)["state"] == "ACTIVE"
            before = service.db.total_changes
            with pytest.raises(Problem, match="RACE_LIMIT"):
                launch(service, key)
            assert service.db.total_changes == before
            write(service, "race-close", race=item["id"], revision=item["revision"])
        assert launch(service, key)["state"] == "ACTIVE"
        store.verify(service.db)


def test_study_respects_changed_ceiling(peer):
    values = [str(i) for i in range(2, 10)]
    path = declaration(peer)
    with pytest.raises(Problem):
        study.setting(peer.home, path, 3, values)
    change(peer.home, study_trials=8, study_cpu=8, study_memory_mib=16384, study_seconds=900)
    assert study.setting(peer.home, path, 3, values)["seconds"] == 60
    change(peer.home, study_trials=1)
    with pytest.raises(Problem, match="INVALID_STUDY_AXIS"):
        study.setting(peer.home, path, 3, values)


@pytest.mark.skipif(sys.platform != "win32", reason="native desktop")
def test_native_review_can_cancel_and_apply(peer):
    import tkinter as tk
    from tkinter import messagebox

    def interact(root):
        def all_widgets(parent):
            for widget in parent.winfo_children():
                yield widget
                yield from all_widgets(widget)

        widgets = {w.winfo_name(): w for w in all_widgets(root)}
        field = widgets["memory_mib"]
        field.delete(0, "end")
        field.insert(0, "98304")
        with patch.object(messagebox, "askyesno", side_effect=[False, True]) as ask:
            widgets["review"].invoke()
            assert not (peer.home / limits.FILE).exists()
            widgets["review"].invoke()
            assert ask.call_count == 2
        root.destroy()

    with (
        patch.object(tk.Tk, "mainloop", interact),
        patch.object(messagebox, "showerror", side_effect=AssertionError),
    ):
        assert limits.execute(peer.home, [], False, None, True)["saved"]
    assert limits.current(peer.home)["memory_mib"] == 98304
