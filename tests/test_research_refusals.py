"""Submit-stage admission failure. All processes and credentials are synthetic."""

import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_dual import dual

from labmoor import transport
from labmoor.private import Problem, encode
from labmoor.research import control, limits, records, refusals, usage, verification, views
from labmoor.research import protocol as wire


def refuse(peer, code, **extra):
    def exchange(argv, payload, timeout, **options):
        msg = wire.parse(payload.split(b"\n", 1)[1], wire.REQUEST)
        if msg["op"] != "submit":
            return peer.receive(argv, payload, timeout, **options)
        peer.commands.append("submit")
        raw = wire.reply(msg, {"code": code}, ok=False)
        return SimpleNamespace(pid=333), transport.Capture(raw, b"", 0, "OK", sent=True, **extra)

    plan, confirm, grant = peer.prepare()
    with patch.object(transport, "_run", side_effect=exchange):
        with pytest.raises(Problem, match="RUNNER_" + code):
            control.apply(peer.home, plan["id"], confirm, grant)
    return plan, confirm, grant


@pytest.mark.parametrize("code", ["VRAM_LOW", "GPU_BUSY"])
def test_late_refusal_releases_both_gpus_without_inventing_events(peer, code):
    dual(peer)
    plan, confirm, grant = refuse(peer, code)
    run = plan["run"]
    with records.transaction(peer.home) as db:
        preview, entry = records.load(db, run)
        assert entry["phase"] == "REJECTED"
        assert entry["error"] == "RUNNER_" + code
        assert entry["status"] is None and entry["preflight"] and entry["release_at"]
        assert not records.reservations(db)
        assert not records.describe(preview, entry)["held"]
    assert verification.verify(peer.home, run)["ok"]
    assert control.apply(peer.home, plan["id"], confirm, grant)["execution"] == "REJECTED"
    assert peer.commands.count("submit") == 1


def historic(peer, code="VRAM_LOW"):
    dual(peer)
    with patch.object(refusals, "automatic"):
        plan, _, _ = refuse(peer, code)
    run = plan["run"]
    assert control.existing(peer.home, run)[1]["phase"] == "AMBIGUOUS"
    return run


def receipt(home):
    paths = []
    for p in (home / "transport").glob("*.json"):
        value = json.loads(p.read_bytes())
        if value["context"]["operation"] == "submit":
            paths.append(p)
    assert len(paths) == 1
    return paths[0]


def test_historical_cli_review_two_status_failures_then_release(peer, capsys):
    home = peer.home
    run = historic(peer)
    opts = ("reconcile-refusal", "--run", run)
    initial = call(capsys, home, *opts)["refusal"]
    assert not initial["released"] and not initial["remote"]
    for _ in range(2):
        control.fail(home, run, "status", "RUNNER_UNAVAILABLE")
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
            refusals.reconcile(home, run, initial["confirm"])
        preview = call(capsys, home, *opts)["refusal"]
        assert preview["code"] == "RUNNER_VRAM_LOW" and preview["gpu_count"] == 2
        assert not preview["released"] and preview["confirm"] != initial["confirm"]
        with records.transaction(home) as db:
            prior = db.execute("SELECT * FROM audit ORDER BY rowid").fetchall()
            assert len(records.reservations(db)) == 1
        released = call(capsys, home, *opts, "--confirm", preview["confirm"])["refusal"]
        assert released["released"] and released["phase"] == "REJECTED"
        with pytest.raises(Problem):
            refusals.reconcile(home, run, preview["confirm"])
        with records.transaction(home) as db:
            changed = db.execute("SELECT * FROM audit ORDER BY rowid").fetchall()
            assert changed[: len(prior)] == prior and len(changed) == len(prior) + 2
            plan, entry = records.load(db, run)
            assert not records.reservations(db)
            assert entry["refusal"]["prior_error"] == "RUNNER_UNAVAILABLE"
            assert entry["error"] == "RUNNER_VRAM_LOW" and entry["status"] is None
            charge = limits.charge(plan, entry)
            assert charge.declared == records.cost(plan) and not charge.held
            assert (
                charge.storage
                == plan["contract"]["inputs"]["manifest"]["bytes"] + records.METADATA_BYTES
            )
            assert not charge.receipt
        view = views.detail(home, run)
        assert view["execution"] == "REJECTED" and not view["held"] and not view["can_recover"]
        assert not view["can_cancel"] and not view["can_retry"] and not view["accepted_at"]
        assert not usage.selection(home, peer.host.id)["attempts"]
        assert verification.verify(home)["ok"]
        for op in ("read", "status", "cancel"):
            with pytest.raises(Problem, match="NOT_SUBMITTED"):
                control.recover(home, run, op, "no-grant")
        assert peer.commands.count("submit") == 1
        # Future work must go through a separate plan. The old plan cannot be dispatched again.
        assert peer.prepare()[0]["attempt"] != preview["attempt"]


@pytest.mark.parametrize(
    "reason",
    [
        "missing",
        "duplicate",
        "overflow",
        "stdin",
        "wrong_id",
        "reply",
        "context",
        "not_launched",
        "stderr",
        "exit_code",
        "bound",
        "deployment",
        "source",
        "other_error",
        "incomplete",
    ],
)
def test_modified_or_missing_evidence_keeps_reservation(peer, reason):
    home = peer.home
    run = historic(peer)
    path = receipt(home)
    plan, entry = control.existing(home, run)
    snapshot = home / "research" / "snapshots" / plan["contract"]["snapshot"]
    proof = refusals.reconcile(home, run, None)
    raw = path.read_bytes()
    value = json.loads(raw)
    if reason == "missing":
        path.unlink()
    elif reason == "duplicate":
        path.with_name(str(uuid4()) + ".json").write_bytes(raw)
    elif reason == "source":
        snapshot.write_bytes(b"changed")
    elif reason == "other_error":
        control.fail(home, run, "status", "SSH_TIMEOUT")
    elif reason == "deployment":
        with patch.object(refusals, "RUNNER", "f" * 64), pytest.raises(Problem):
            refusals.reconcile(home, run, proof["confirm"])
        assert control.existing(home, run)[1]["phase"] == "AMBIGUOUS"
        return
    else:
        if reason == "overflow":
            value["stdout"]["overflow"] = True
        if reason == "stdin":
            value["stdin_sha256"] = "f" * 64
        if reason == "context":
            value["context"]["scope"] = "0" * 64
        if reason == "not_launched":
            value["launched"] = False
        if reason == "stderr":
            value["stderr"]["bytes"] = 1
        if reason == "exit_code":
            value["exit_status"] = 1
        if reason == "bound":
            value["command_sha256"] = "a" * 64
        if reason == "incomplete":
            value["stdin_complete"] = False
        if reason in ("wrong_id", "reply"):
            response = wire.parse(wire.unb64(value["stdout"]["base64"], 512))
            if reason == "wrong_id":
                response["id"] = "0" * 32
            else:
                response["request"] = "0" * 64
            from labmoor.snapshot.policy import hash_bytes

            reply = wire.frame(response)
            value["stdout"].update(sha256=hash_bytes(reply), base64=wire.b64(reply))
        path.write_bytes(encode(value))
    with pytest.raises(Problem):
        refusals.reconcile(home, run, proof["confirm"])
    with records.transaction(home) as db:
        assert records.load(db, run)[1]["phase"] == "AMBIGUOUS"
        assert len(records.reservations(db)) == 1


@pytest.mark.parametrize("code", ["UNAVAILABLE", "CONFLICT", "GPU_CHANGED", "APPROVAL_EXPIRED"])
def test_non_admission_failures_cannot_release(peer, code):
    run = historic(peer, code)
    with pytest.raises(Problem):
        refusals.reconcile(peer.home, run, None)
    assert control.existing(peer.home, run)[1]["phase"] == "AMBIGUOUS"


def test_connection_loss_and_acceptance_never_release_by_error_string(peer):
    dual(peer)
    plan, confirm, grant = peer.prepare()
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(peer.home, plan["id"], confirm, grant)
    run = plan["run"]
    with pytest.raises(Problem):
        refusals.reconcile(peer.home, run, None)
    assert control.recover(peer.home, run, "status", peer.recovery(run))["execution"] == "RUNNING"
    control.fail(peer.home, run, "status", "RUNNER_VRAM_LOW")
    with pytest.raises(Problem):
        refusals.reconcile(peer.home, run, None)
    assert views.detail(peer.home, run)["held"]
    assert peer.commands.count("submit") == 1


def test_lost_journal_after_release_is_reported(peer):
    dual(peer)
    plan, _, _ = refuse(peer, "GPU_BUSY")
    receipt(peer.home).unlink()
    report = verification.verify(peer.home, plan["run"])
    assert not report["ok"] and refusals.INVALID in report["runs"][0]["issues"]
