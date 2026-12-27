"""Offline discovery must not join a live session, grant access or initialize a store."""

import json
import sqlite3
from contextlib import closing
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_verification import ledger, offline_state

from labmoor import __version__, capabilities, transport
from labmoor.agent import grants, stdio
from labmoor.private import Problem
from labmoor.research import access, compatibility, control, onboarding, views


def test_package_catalog_needs_no_controller_or_grant(tmp_path, capsys):
    missing = tmp_path / "尚未初始化"
    with (
        patch.object(sqlite3, "connect", side_effect=AssertionError),
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(grants, "load", side_effect=AssertionError),
    ):
        info = call(capsys, missing, "capabilities")["capabilities"]
    assert not missing.exists()
    assert info["package"] == info["controller"] == info["workbench"] == __version__
    assert not info["network"] and not info["automatic_migration"] and info["ledger"] is None
    assert info["ledger_schema"] == info["cli_schema"] == 1
    assert info["runners"] == [
        "p02.1",
        "p03.1",
        "research-3.1",
        "research-3.2",
        "research-3.3",
        "research-3.4",
        "research-3.5",
    ]
    assert info["research"]["offline_recovery"] == "research-recovery-1"
    assert info["research"]["report_library"] == "research-report-library-1"
    assert info["research"]["report_series"] == "research-report-series-1"
    assert info["research"]["desktop"] == "research-maintenance-1"
    assert info["research"]["background"] == "research-workbench-1"
    assert info["research"]["argument_review"] == "research-arguments-1"
    assert info["research"]["resource_directories_per_host"] == 64
    assert info["research"]["references_per_experiment"] == 8
    assert info["research"]["cpu_by_runner"] == {
        "research-3.1": 2,
        "research-3.2": 2**20,
        "research-3.3": 2**20,
        "research-3.4": 2**20,
        "research-3.5": 2**20,
    }
    assert info["research"]["max_seconds"] is None
    assert info["research"]["unlimited_seconds"] == 0
    assert info["research"]["seconds_by_runner"] == {
        "research-3.1": 7200,
        "research-3.2": 7200,
        "research-3.3": None,
        "research-3.4": None,
        "research-3.5": None,
    }
    assert {"optional-deadline", "available-vram", "shared-vram"} <= set(
        info["research"]["capabilities"]
    )
    assert info["research"]["max_gpu_utilization"] == 80
    assert info["research"]["max_shared_gpu_utilization"] == 100
    assert info["research"]["gpu_per_run"] == 8
    assert info["research"]["limits"]["memory_mib"] == 65536
    assert info["research"]["memory_by_runner"]["research-3.4"] == 8192
    assert info["research"]["gpu_by_runner"] == {
        "research-3.1": 1,
        "research-3.2": 1,
        "research-3.3": 1,
        "research-3.4": 2,
        "research-3.5": 8,
    }
    assert "dual-gpu" in info["research"]["capabilities"]
    assert info["research"]["gpu_jobs_total"] is info["research"]["gpu_jobs_per_host"] is None
    assert info["research"]["storage_policy"] == "storage-budget-v1"
    assert info["research"]["default_storage_bytes"] == 100 * 1024**3
    assert info["research"]["reconciliation"] == {
        "read": ["submit-refusal-v1", "submit-refusal-v2", "handshake-absence-v1"],
        "write": ["submit-refusal-v2", "handshake-absence-v1"],
    }
    assert info["research"]["range_bytes"] == 32 * 1024**2
    assert info["mcp"]["protocols"] == [stdio.MODERN, *stdio.LEGACY]
    tools = info["mcp"]["tools"]
    assert {k: len(items) for k, items in tools.items()} == {"brief": 2, "live": 22, "study": 5}
    assert len({name for mode in tools.values() for name in mode}) == 29
    assert "labmoor_run_trial" in tools["study"] and info["mcp"]["grant_required"]
    assert len(info["mcp"]["typed_contract"]) == 64
    assert (
        call(capsys, missing, "capabilities", "--controller", status=3)["error"]["code"]
        == "LEDGER_MISSING"
    )
    assert not missing.exists()


def test_snapshot_does_not_block_or_pair_with_open_workbench(peer, capsys):
    plan, confirm, grant = peer.prepare()
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(peer.home, plan["id"], confirm, grant)
    # On Windows a held byte-range lock also excludes the test's raw file reader.
    with access.local_lock(peer.home, "workbench"), access.writer(peer.home):
        pass
    before = offline_state(peer.home)
    with access.local_lock(peer.home, "workbench"), access.writer(peer.home):
        with patch.object(transport, "_run", side_effect=AssertionError):
            info = call(capsys, peer.home, "capabilities", "--controller")["capabilities"]
        assert info["ledger"]["runs"] == info["ledger"]["held"] == 1
        assert info["ledger"]["uncertain_submissions"] == 1
        assert info["ledger"]["controller_tag"] == compatibility.identity(peer.home)[:16]
        raw = json.dumps(info)
        assert not any(
            value in raw for value in (plan["id"], plan["attempt"], plan["run"], peer.host.address)
        )
        with pytest.raises(Problem, match="CONTROLLER_BUSY"):
            compatibility.review(peer.home)
    assert before == offline_state(peer.home)
    assert peer.commands.count("submit") == 1


@pytest.mark.parametrize("kind", ["version", "journal", "wal"])
def test_snapshot_fails_closed_before_opportunistic_repair(tmp_path, kind):
    home = tmp_path / "private # 1"
    onboarding.create(home)
    path = ledger(home)
    if kind == "version":
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA user_version=2")
    else:
        path.with_name(path.name + "-" + kind).write_bytes(b"interrupted")
    before = offline_state(home)
    code = "LEDGER_VERSION" if kind == "version" else "LEDGER_SIDECAR"
    with pytest.raises(Problem, match=code):
        capabilities.describe(home)
    assert offline_state(home) == before


def test_dashboard_and_discovery_describe_same_versions(tmp_path):
    root = tmp_path / "private"
    onboarding.create(root)
    index = views.index(root)
    assert index["compatibility"] == capabilities.local()
    assert index["compatibility"]["edition"] in ("development", "candidate")
    assert index["compatibility"]["package"] == index["controller_version"]
    assert "tools" not in index["compatibility"]
