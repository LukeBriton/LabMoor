"""Offline inspection of synthetic research ledgers. No listener, worker, or SSH process."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_control import Local
from test_research_control import peer as peer
from test_research_dual import dual
from test_research_plan_replay import completed, reserve
from test_research_reading import begin, finish
from test_research_runtime import configure

from labmoor import state, transport
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest, encode, write
from labmoor.research import (
    access,
    control,
    deployment,
    evidence,
    offline,
    onboarding,
    records,
    recovery,
    requalification,
    verification,
    workspace,
)
from labmoor.research.exposure import ref
from labmoor.scheduling import store

TOP = set("format at network scope total held cpu memory_mib gpu_slots items next evidence".split())
ROW = set(
    "run attempt node phase execution observation control created_at release_at accepted_at "
    "started_at observed_at finished_at held cpu memory_mib gpu_slots storage_bytes "
    "fence proof changes issues next_step".split()
)
TIMES = {field for field in ROW if field.endswith("_at")}


def inspect(home, **args):
    # This boundary must never follow the ordinary first-use, send or repair paths.
    with (
        patch.object(records, "transaction", side_effect=AssertionError),
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(access, "writer", side_effect=AssertionError),
        patch.object(access, "record", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
        patch.object(store, "queue_holds", side_effect=AssertionError),
        patch.object(verification, "outputs", side_effect=AssertionError),
        patch.object(offline, "view", wraps=offline.view) as snapshots,
    ):
        page = recovery.inspect(home, args)
    snapshots.assert_called_once_with(home.absolute())
    assert set(page) == TOP
    assert page["format"] == "research-recovery-1" and page["network"] is False
    assert page["scope"] == ("ONE" if "run" in args else "HELD")
    assert page["evidence"] == digest({k: v for k, v in page.items() if k != "evidence"})
    codec.timestamp(page["at"])
    assert 0 <= page["held"] <= page["total"]
    assert len(page["items"]) <= args.get("limit", 10)
    assert all(
        type(page[field]) is int for field in ("total", "held", "cpu", "memory_mib", "gpu_slots")
    )
    for row in page["items"]:
        assert set(row) == ROW
        assert row["held"] is (row["phase"] in records.HELD)
        assert row["held"] or "run" in args
        assert row["storage_bytes"] == str(int(row["storage_bytes"]))
        assert all(type(row[field]) is int for field in ("cpu", "memory_mib", "gpu_slots"))
        codec.uuid(row["run"])
        codec.uuid(row["attempt"])
        for name in TIMES:
            if row[name] is not None:
                codec.timestamp(row[name])
    if "run" in args:
        (row,) = page["items"]
        assert row["run"] == args["run"] and page["next"] is None
        assert page["total"] == 1 and page["held"] == int(row["held"])
        for name in ("cpu", "memory_mib", "gpu_slots"):
            assert page[name] == (row[name] if row["held"] else 0)
    return page


def one(home, run):
    return inspect(home, run=run)["items"][0]


def snapshot(home):
    return {p.relative_to(home): (p.stat().st_size, p.stat().st_mtime_ns) for p in home.rglob("*")}


def test_no_root_or_empty_ledger_never_creates_storage(tmp_path):
    home = tmp_path.resolve() / "研究 & 证据 #1"
    with pytest.raises(Problem, match="LEDGER_MISSING"):
        recovery.inspect(home, {})
    assert not home.exists()
    onboarding.create(home)
    before = snapshot(home)
    view = inspect(home)
    assert view["items"] == [] and view["next"] is None
    assert (
        view["total"] == view["held"] == view["cpu"] == view["memory_mib"] == view["gpu_slots"] == 0
    )
    assert before == snapshot(home)


@pytest.mark.parametrize(
    "args",
    [
        None,
        [],
        "run",
        {"run": None},
        {"run": []},
        {"run": "private path"},
        {"before": None},
        {"before": True},
        {"before": "../…"},
        {"before": "00000000-0000-0000-0000-000000000000"},
        {"run": codec.identifier(), "limit": 1},
        {"run": codec.identifier(), "before": codec.identifier()},
        {"limit": None},
        {"limit": True},
        {"limit": False},
        {"limit": 1.0},
        {"limit": "10"},
        {"limit": 0},
        {"limit": 26},
        {"host": "private"},
        {"grant": "private"},
        {"offset": 1},
        {"run": codec.identifier(), "force": False},
    ],
)
def test_arguments_fail_before_opening_any_root(args, tmp_path):
    with (
        patch.object(offline, "view", side_effect=AssertionError),
        pytest.raises(Problem, match="^INVALID_REQUEST$"),
    ):
        recovery.inspect(tmp_path, args)


@pytest.mark.parametrize("key", ["run", "before"])
def test_a_plan_without_a_reservation_is_not_a_cursor_or_a_run(peer, key):
    draft = peer.prepare()[0]
    with pytest.raises(Problem, match="UNKNOWN_RESEARCH_RUN"):
        inspect(peer.home, **{key: draft["run"]})
    assert inspect(peer.home)["total"] == 0


def test_before_the_fence_and_aborted_preparation(peer):
    plan = reserve(peer)
    home, run = peer.home, plan["run"]
    before = one(home, run)
    assert before["proof"] == "NONE" and before["fence"] == "BEFORE"
    assert before["phase"] == "PREPARING" and before["next_step"] == "CHECK_SENDER"
    assert before["observation"] == "NEVER_OBSERVED" and before["execution"] == "UNKNOWN"
    assert before["held"] and before["storage_bytes"] == str(records.cost(plan))
    assert all(before[key] is None for key in TIMES - {"created_at"})
    control.abandon_unsent(home, run)
    after = one(home, run)
    assert after["attempt"] == before["attempt"]
    assert after["phase"] == after["execution"] == "NOT_SENT"
    assert after["proof"] == after["fence"] == after["next_step"] == "UNSENT"
    assert not after["held"] and after["storage_bytes"] == "0"
    assert all(after[key] is None for key in TIMES - {"created_at"})
    assert not inspect(home)["items"] and "submit" not in peer.commands


def test_crash_after_send_fence_then_timeout(peer):
    home = peer.home
    plan, stamp, grant = peer.prepare()
    run = plan["run"]
    exchange = deployment.rpc

    def crash(*args, **kwargs):
        if args[5] == "submit":
            raise InterruptedErrorDuringSubmit
        return exchange(*args, **kwargs)

    class InterruptedErrorDuringSubmit(Exception):
        pass

    with (
        patch.object(deployment, "rpc", side_effect=crash),
        pytest.raises(InterruptedErrorDuringSubmit),
    ):
        control.apply(home, plan["id"], stamp, grant)
    unknown = one(home, run)
    assert unknown["phase"] == "IN_FLIGHT" and unknown["held"]
    assert unknown["fence"] == "CROSSED" and unknown["proof"] == "NONE"
    assert unknown["release_at"] and unknown["next_step"] == "RECONCILE_ORIGINAL"
    assert unknown["accepted_at"] is unknown["observed_at"] is None
    control.fail(home, run, "submit", "SSH_TIMEOUT")
    lost = one(home, run)
    assert lost["phase"] == "AMBIGUOUS" and lost["proof"] == "NONE"
    assert lost["held"] and lost["execution"] == "UNKNOWN"
    assert lost["observation"] == "UNREACHABLE" and lost["next_step"] == "RECONCILE_ORIGINAL"


@pytest.mark.parametrize(
    "count,live,execution,step",
    [
        (1, False, "UNKNOWN", "RECONCILE_ORIGINAL"),
        (2, True, "STARTING", "OBSERVE"),
        (5, False, "UNKNOWN", "RECONCILE_ORIGINAL"),
        (5, True, "RUNNING", "OBSERVE"),
    ],
)
def test_lost_reply_does_not_hide_a_later_receipt(peer, count, live, execution, step):
    home = peer.home
    plan, stamp, grant = peer.prepare()
    run = plan["run"]
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(home, plan["id"], stamp, grant)
    assert one(home, run)["next_step"] == "RECONCILE_ORIGINAL"
    peer.events = peer.events[:count]
    peer.live = live
    control.recover(home, run, "status", peer.recovery(run))
    seen = one(home, run)
    assert seen["fence"] == "CROSSED" and seen["proof"] == "RECEIPT"
    assert seen["accepted_at"] == peer.events[0]["at"] and seen["observed_at"]
    assert seen["started_at"] == (peer.events[-1]["at"] if count == 5 else None)
    assert seen["finished_at"] is None and seen["held"]
    assert seen["execution"] == execution and seen["next_step"] == step
    assert peer.commands.count("submit") == 1


def test_runner_rejection_is_backed_by_events_without_an_invented_start(peer):
    home = peer.home
    plan, stamp, grant = peer.prepare()
    run = plan["run"]
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(home, plan["id"], stamp, grant)
    peer.events = peer.events[:1]
    peer.events.append(evidence.event(peer.ref, peer.events, "rejected", {"code": "PRIVATE"}))
    peer.live = False
    control.recover(home, run, "status", peer.recovery(run))
    row = one(home, run)
    assert row["proof"] == "TERMINAL" and row["next_step"] == "REVIEW_RESULT"
    assert row["phase"] == "REJECTED" and not row["held"]
    assert row["finished_at"] == peer.events[-1]["at"] and row["started_at"] is None
    assert b"PRIVATE" not in encode(row)


def test_last_confirmed_run_survives_clock_skew_staleness_and_outage(peer):
    home, run = peer.home, begin(peer)
    now = datetime.fromisoformat(one(home, run)["observed_at"])
    for age in (-1, 0, records.STATUS_AGE - 1, records.STATUS_AGE):
        with patch.object(state, "now", return_value=now + timedelta(seconds=age)):
            row = one(home, run)
        fresh = 0 <= age < records.STATUS_AGE
        assert row["observation"] == ("FRESH" if fresh else "STALE")
        assert row["next_step"] == ("OBSERVE" if fresh else "RECONCILE_ORIGINAL")
        assert row["execution"] == "RUNNING" and row["held"]
    peer.mode = "lose-status"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.recover(home, run, "status", peer.recovery(run))
    lost = one(home, run)
    assert lost["observation"] == "UNREACHABLE" and lost["execution"] == "RUNNING"
    assert lost["held"] and lost["next_step"] == "RECONCILE_ORIGINAL"


@pytest.mark.parametrize("intent", ["marker", "uncertain", "confirmed"])
def test_cancel_is_not_terminal_until_the_matching_exit(peer, intent):
    home, run = peer.home, begin(peer)
    if intent == "marker":
        peer.pending = True
        control.recover(home, run, "status", peer.recovery(run))
    elif intent == "uncertain":
        peer.mode = "lose-cancel"
        with pytest.raises(Problem, match="SSH_TIMEOUT"):
            control.recover(home, run, "cancel", peer.recovery(run))
    else:
        control.recover(home, run, "cancel", peer.recovery(run))
    before = one(home, run)
    assert before["control"] == ("NONE" if intent == "marker" else "CANCEL_REQUESTED")
    assert before["next_step"] == "VERIFY_CANCEL" and before["held"]
    assert before["execution"] == "RUNNING" and before["finished_at"] is None
    if intent == "confirmed":
        for kind in ("cancel_requested", "signal_sent"):
            peer.events.append(evidence.event(peer.ref, peer.events, kind, {}))
        finish(peer, run, notify=False, code=-15)
        control.recover(home, run, "status", peer.recovery(run))
    else:
        finish(peer, run)
    row = one(home, run)
    assert row["proof"] == "TERMINAL" and row["next_step"] == "REVIEW_RESULT"
    assert not row["held"] and row["finished_at"] == peer.events[-1]["at"]
    assert row["phase"] == ("CANCELLED" if intent == "confirmed" else "SUCCEEDED")


def test_page_order_exclusive_cursor_and_global_totals_under_state_changes(peer):
    home = peer.home
    terminal = completed(peer)
    access.keep(home, peer.host, "system", peer.binding, dict(cpu=64, memory_mib=65536, gpus=None))
    runs = []
    for i in range(12):
        peer.input = dict(peer.input, argv=[f"trial-{i}"], cpu=1, memory_mib=128)
        runs.append(reserve(peer)["run"])
    with (
        patch.object(records, "load", wraps=records.load) as replay,
        patch.object(requalification, "conflicts", wraps=requalification.conflicts) as check,
        patch.object(verification, "archive", wraps=verification.archive) as runner,
    ):
        first = inspect(home)
    assert [call.args[1] for call in replay.call_args_list] == runs[::-1] + [terminal]
    assert check.call_count == runner.call_count == 1
    assert [row["run"] for row in first["items"]] == runs[::-1][:10]
    assert first["next"] == runs[2] and first["held"] == first["cpu"] == 12
    assert first["total"] == 13 and first["memory_mib"] == 12 * 128
    control.abandon_unsent(home, runs[2])
    peer.input["argv"] = ["later"]
    fresh = reserve(peer)["run"]
    page = inspect(home, before=first["next"], limit=2)
    assert [row["run"] for row in page["items"]] == runs[1::-1]
    assert page["total"] == 14 and page["held"] == 12 and page["next"] is None
    assert page["cpu"] == 12 and page["memory_mib"] == 12 * 128
    all_rows = inspect(home, limit=25)
    assert all_rows["next"] is None and len(all_rows["items"]) == 12
    assert all_rows["items"][0]["run"] == fresh
    empty = inspect(home, before=runs[0])
    assert not empty["items"] and empty["next"] is None and empty["held"] == 12


@pytest.mark.parametrize("mode", ["dual", "shared"])
def test_gpu_count_is_the_number_of_requested_slots_not_deduplicated_devices(peer, mode):
    home = peer.home
    if mode == "dual":
        dual(peer)
        run = begin(peer)
        first = one(home, run)
        assert first["gpu_slots"] == 2
    else:
        configure(peer)
        run = begin(peer)
        peer.input = dict(peer.input, argv=["second"])
        other = reserve(peer)
        assert one(home, other["run"])["gpu_slots"] == 1
    view = inspect(home, limit=1)
    assert view["gpu_slots"] == 2 and len(view["items"]) == 1
    finish(peer, run)
    assert one(home, run)["gpu_slots"] == (2 if mode == "dual" else 1)
    assert inspect(home)["gpu_slots"] == (0 if mode == "dual" else 1)


@pytest.mark.parametrize(
    "version", ["research-3.1", "research-3.2", "research-3.3", "research-3.4"]
)
def test_historical_runners_and_audits_without_a_lookup_index(tmp_path, version):
    peer = Local(tmp_path, version=version)
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        run = begin(peer)
    with records.transaction(peer.home) as db:
        db.execute("DROP INDEX research_audit_subject")
        db.execute("DELETE FROM audit WHERE operation='research-state'")
        if version == deployment.LEGACY:
            item = decode(db.execute("SELECT body FROM research_deployments").fetchone()[0])
            del item["capacity_group"]
            db.execute(
                "UPDATE research_deployments SET digest=?,body=?", (digest(item), encode(item))
            )
    before = snapshot(peer.home)
    row = one(peer.home, run)
    assert not row["changes"] and not row["issues"] and row["next_step"] == "OBSERVE"
    assert before == snapshot(peer.home)


def test_terminal_checkpoints_above_javascript_safe_integer_remain_decimal_strings(peer):
    home, run = peer.home, begin(peer)
    finish(peer, run, notify=False, code=1)
    data = deepcopy(peer.events[-1]["data"])
    data["files"][-1]["bytes"] = 2**60 + 13
    peer.events.pop()
    peer.events.append(evidence.event(peer.ref, peer.events, "exited", data))
    control.recover(home, run, "status", peer.recovery(run))
    before = snapshot(home)
    plan, entry = control.existing(home, run)
    ordinary = Path.open

    def guarded(path, *args, **kwargs):
        assert path != home / "reference"
        assert not path.is_relative_to(home / "transport")
        assert not path.is_relative_to(home / "research" / "snapshots")
        assert not path.is_relative_to(home.parent / "项目")
        return ordinary(path, *args, **kwargs)

    with patch.object(Path, "open", guarded):
        row = one(home, run)
    assert row["phase"] == "FAILED" and row["proof"] == "TERMINAL"
    assert row["storage_bytes"] == str(records.storage_charge(plan, entry)[0])
    assert int(row["storage_bytes"]) > 2**60 and row["node"] == ref("node", peer.host.id)
    assert before == snapshot(home)


def test_review_keeps_all_private_names_paths_and_errors_local(peer):
    home, run = peer.home, begin(peer)
    control.fail(home, run, "status", "SSH_PRIVATE_DIAGNOSTIC")
    write(state.record_path(home, peer.host, "unverified"), {"private": "detail"})
    plan, entry = control.existing(home, run)
    before = snapshot(home)
    page = inspect(home)
    (row,) = page["items"]
    assert row["issues"] == ["IDENTITY_REVIEW"] and row["next_step"] == "REVIEW_IDENTITY"
    assert row["held"] and row["observation"] == "UNREACHABLE"
    for text in (
        peer.host.id,
        peer.host.user,
        peer.host.address,
        str(home),
        plan["id"],
        plan["node"]["boot"],
        plan["settings"]["project"],
        entry["approval"]["grant"],
        entry["submission_digest"],
        "metrics.json",
        "PRIVATE_DIAGNOSTIC",
        "/fixture",
        "run.py",
        "argv",
        "profile",
    ):
        assert encode(text) not in encode(page)
    assert before == snapshot(home)
