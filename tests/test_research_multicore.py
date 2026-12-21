"""Exercise versioned Runner deployments. No real SSH or shared resources."""

from copy import copy
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import Local, authorize
from test_research_gpu_choices import GPU2, gpu, hardware
from test_research_reading import begin, finish

from labmoor import transport
from labmoor.private import Problem, digest
from labmoor.research import (
    access,
    commands,
    control,
    deployment,
    planning,
    records,
    reporting,
    verification,
    views,
    workspace,
)
from labmoor.research import protocol as wire
from labmoor.snapshot import policy


@pytest.fixture
def old(tmp_path):
    fixture = Local(tmp_path, legacy=True)
    with patch.object(transport, "_run", side_effect=fixture.receive):
        yield fixture.setup()


def next_peer(old, version=deployment.MULTICORE):
    peer = copy(old)
    peer.plan = deployment.preview(old.home, old.host, version=version)
    peer.proof = dict(old.proof, binding=digest(peer.plan["target"]), bytes=peer.plan["bytes"])
    peer.events = []
    peer.commands = []
    peer.live = True
    peer.input = dict(peer.input, cpu=4)
    return peer


@pytest.mark.parametrize("version", [deployment.LEGACY, deployment.MULTICORE])
def test_legacy_candidates_report_the_real_worker_limits(tmp_path, version):
    peer = Local(tmp_path, version=version)
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        settings = hardware(peer, [gpu(free_mib=4096, utilization=0)])
        blocked = control.prepare(peer.home, settings)
        assert not blocked["ready"]
        assert blocked["choice"]["candidates"][0]["waiting"] == ["RUNNER_GPU_LIMIT"]
        node = views.index(peer.home)["nodes"][0]
        assert node["cards"][0]["issues"] == ["RUNNER_GPU_LIMIT"]
        assert node["runner"]["max_seconds"] == 7200
        for seconds in (0, 7201, 86400):
            plan = control.prepare(peer.home, dict(peer.input, seconds=seconds))
            assert plan["contract"] is None
            assert plan["choice"]["candidates"][0]["blocked"] == ["RUNNER_TIME_LIMIT"]
        valid = control.prepare(peer.home, dict(peer.input, seconds=7200))
        assert valid["ready"] and "runner" not in valid["contract"]
        assert peer.commands == ["install", "hello"]


@pytest.mark.parametrize("via_multicore", [False, True])
def test_upgrade_to_available_vram_keeps_all_prior_deployments(old, capsys, via_multicore):
    home = old.home
    prior = [(old, begin(old))]
    original = prior[0][1]
    with pytest.raises(Problem, match="DEPLOYMENT_BUSY"):
        commands.install(home, old.host.id, False, upgrade_runner=True)
    finish(old, original)
    versions = [wire.VERSION]
    if via_multicore:
        versions.insert(0, deployment.MULTICORE)
    for version in versions:
        previous = prior[-1][0]
        new = next_peer(previous, version)
        flag = "--upgrade-runner" if version == wire.VERSION else "--upgrade-cpu"
        args = ["install", "--host", old.host.id, flag]
        with (
            patch.object(transport, "_run", side_effect=new.receive),
            patch.object(deployment, "token_hex", return_value=new.plan["target"]["folder"][4:]),
            patch("labmoor.operation.confirm"),
        ):
            new.mode = "incompatible"
            assert call(capsys, home, *args, status=5)["error"]["code"] == "HANDSHAKE_MISMATCH"
            assert (
                workspace.host_profile(home, old.host.id)["install"]
                == previous.plan["target"]["folder"]
            )
            new.mode = None
            assert call(capsys, home, *args)["deployment"]["version"] == version
            assert new.commands == ["install", "hello", "hello"]
            if version == wire.VERSION:
                new.input.update(seconds=0)
            run = begin(new)
            finish(new, run)
            prior.append((new, run))
    for peer, run in prior:
        with patch.object(transport, "_run", side_effect=peer.receive):
            assert (
                control.recover(home, run, "status", peer.recovery(run))["execution"] == "SUCCEEDED"
            )
            assert peer.commands.count("submit") == 1
    assert verification.verify(home)["ok"]
    report, _, _ = reporting.capture(home, [dict(run=run, metric=None) for _, run in prior])
    assert [r["runner_version"] for r in report["experiments"]] == [deployment.LEGACY, *versions]


def test_upgrade_after_previous_sharing_deployment_keeps_both_histories(old, capsys):
    home = old.home
    old_run = begin(old)
    finish(old, old_run)
    sharing = next_peer(old, wire.SHARING)
    sharing.install_grant = authorize(
        home, old.host, ["install", "hello"], wire.h("install", sharing.plan)
    )
    with patch.object(transport, "_run", side_effect=sharing.receive):
        sharing.setup()
        sharing.input["seconds"] = 0
        recent_run = begin(sharing)
        finish(sharing, recent_run)
    new = next_peer(sharing, wire.VERSION)
    with (
        patch.object(transport, "_run", side_effect=new.receive),
        patch.object(deployment, "token_hex", return_value=new.plan["target"]["folder"][4:]),
        patch("labmoor.operation.confirm"),
    ):
        result = call(capsys, home, "install", "--host", old.host.id, "--upgrade-runner")
        assert result["deployment"]["version"] == wire.VERSION
        assert new.commands == ["install", "hello"]
        run = begin(new)
        finish(new, run)
    for peer, key in ((old, old_run), (sharing, recent_run), (new, run)):
        with patch.object(transport, "_run", side_effect=peer.receive):
            assert (
                control.recover(home, key, "status", peer.recovery(key))["execution"] == "SUCCEEDED"
            )
            assert peer.commands.count("submit") == 1
    assert verification.verify(home)["ok"]


def test_legacy_honors_cpu_limit_but_allows_parallel_distinct_cards(old):
    settings = hardware(old, [gpu(), gpu(GPU2)])
    blocked = control.prepare(old.home, dict(settings, cpu=3))
    assert not blocked["ready"] and not blocked["contract"]
    assert blocked["choice"]["candidates"][0]["blocked"] == ["RUNNER_CPU_LIMIT"]
    assert views.index(old.home)["nodes"][0]["runner"]["max_cpu"] == 2
    old.input = dict(settings, cpu=2)
    first, confirm, grant = old.prepare()
    control.reservation(old.home, first["id"], confirm, grant)
    second = control.prepare(old.home, dict(old.input, argv=["new"]))
    assert second["ready"] and second["placement"]["devices"] == [GPU2]
    assert old.commands == ["install", "hello"]


@pytest.mark.parametrize("ambiguous", [True, False])
def test_upgrade_cannot_race_an_active_or_uncertain_job(old, ambiguous):
    plan, confirm, grant = old.prepare()
    if ambiguous:
        old.mode = "lose-submit"
        with pytest.raises(Problem, match="SSH_TIMEOUT"):
            control.apply(old.home, plan["id"], confirm, grant)
    else:
        control.apply(old.home, plan["id"], confirm, grant)
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="DEPLOYMENT_BUSY"):
            commands.install(old.home, old.host.id, False, upgrade_cpu=True)
    assert workspace.host_profile(old.home, old.host.id)["install"] == old.plan["target"]["folder"]


def test_upgrade_checks_identity_and_version_before_connecting(old):
    peer = next_peer(old)
    assert not deployment.supported(dict(old.plan, version=wire.VERSION))
    assert not deployment.supported(dict(peer.plan, version=deployment.LEGACY))
    old.report["node"] = dict(old.node, boot="changed")
    old.update()
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="DEPLOYMENT_DRIFT"):
            commands.install(old.home, old.host.id, False, upgrade_cpu=True)


def test_old_pilot_approval_requires_new_review(old):
    plan = control.prepare(old.home, old.input)
    plan["choice"]["candidates"][0]["budget"].update(
        gpu_limit=2, gpu_total=0, gpu_held=False, extended=False, short_seconds=900
    )
    with records.transaction(old.home) as db:
        review = planning.Review(old.home, db, plan["created"])
        assert review.issue(plan) == "RESOURCE_POLICY_CHANGED"
    assert "submit" not in old.commands


def test_approved_separate_install_recovers_original_and_mixed_reports(old, capsys):
    home = old.home
    run = begin(old)
    finish(old, run)
    items = [dict(run=run, metric=None)]
    legacy, document, _ = reporting.capture(home, items)
    assert legacy["runner_version"] == "research-3.1"
    assert legacy["runner_sha256"] == deployment.LEGACY_SHA
    first = old.plan["target"]["folder"]
    stale, confirm, grant = old.prepare()
    peer = next_peer(old)
    args = ["install", "--host", old.host.id, "--upgrade-cpu"]
    with (
        patch.object(transport, "_run", side_effect=peer.receive),
        patch.object(deployment, "token_hex", return_value=peer.plan["target"]["folder"][4:]),
    ):
        assert call(capsys, home, *args, status=3)["error"]["code"] == "OPERATOR_REQUIRED"
        assert not peer.commands
        with patch("labmoor.operation.confirm"):
            peer.mode = "incompatible"
            assert call(capsys, home, *args, status=5)["error"]["code"] == "HANDSHAKE_MISMATCH"
            assert workspace.host_profile(home, old.host.id)["install"] == first
            peer.mode = None
            assert call(capsys, home, *args)["deployment"]["version"] == "research-3.2"
            assert peer.commands == ["install", "hello", "hello"]
            assert call(capsys, home, *args, status=3)["error"]["code"] == "ALREADY_ASSOCIATED"
        assert workspace.host_profile(home, old.host.id)["install"] != first
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            control.apply(home, stale["id"], confirm, grant)
        second = begin(peer)
        finish(peer, second)
    assert control.recover(home, run, "status", old.recovery(run))["execution"] == "SUCCEEDED"
    assert old.commands[-2:] == ["hello", "status"]
    assert verification.verify(home)["ok"]
    assert reporting.capture(home, items)[1] == document
    items.append(dict(run=second, metric=None))
    report, raw, table = reporting.capture(home, items)
    assert report["schema"] == reporting.MIXED_SCHEMA and "runner_version" not in report
    assert [r["runner_version"] for r in report["experiments"]] == ["research-3.1", "research-3.2"]
    key = policy.hash_bytes(raw)
    reporting.publish(home, key, raw, table)
    assert reporting.restore(home, key) == (report, table)
    with records.transaction(home) as db:
        assert records.load(db, run)[0]["deployment"] == first
        assert records.load(db, second)[0]["deployment"] == peer.plan["target"]["folder"]


def test_upgrade_rechecks_survey_after_prompt(old):
    assert deployment.CPU_LIMITS[old.plan["version"]] == 2
    with patch.object(transport, "_run", side_effect=AssertionError):
        # Rechecking the survey must also happen after the operator prompt.
        with patch("labmoor.operation.confirm", side_effect=lambda *_: old.update()):
            with pytest.raises(Problem, match="SURVEY_REQUIRED"):
                commands.install(old.home, old.host.id, False, upgrade_cpu=True)


def test_preflight_rechecks_actual_capacity(tmp_path):
    peer = Local(tmp_path)
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        access.keep(
            peer.home, peer.host, "system", peer.binding, dict(cpu=64, memory_mib=16384, gpus=None)
        )
        peer.input["cpu"] = 32
        plan, confirm, grant = peer.prepare()
        with pytest.raises(Problem, match="INVALID_MESSAGE"):
            control.apply(peer.home, plan["id"], confirm, grant)
        assert peer.commands[-1] == "preflight" and "submit" not in peer.commands
        assert control.existing(peer.home, plan["run"])[1]["phase"] == "NOT_SENT"


def test_preflight_accounts_for_other_reservations_under_smaller_affinity(tmp_path):
    peer = Local(tmp_path)
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        access.keep(
            peer.home, peer.host, "system", peer.binding, dict(cpu=64, memory_mib=16384, gpus=None)
        )
        peer.input["cpu"] = 3
        first = begin(peer)
        # The hardware observation sees 64 logical CPUs but the actual worker reports four.
        another = copy(peer)
        another.input = dict(peer.input, cpu=2, argv=["second"])
        another.events = []
        plan, confirm, grant = another.prepare()
        with patch.object(transport, "_run", side_effect=another.receive):
            with pytest.raises(Problem, match="CPU_RESERVED"):
                control.apply(peer.home, plan["id"], confirm, grant)
        assert peer.commands.count("submit") == 1
        assert control.existing(peer.home, plan["run"])[1]["phase"] == "NOT_SENT"
        finish(peer, first)
        with patch.object(transport, "_run", side_effect=another.receive):
            assert begin(another) != first
        assert peer.commands.count("submit") == 2
