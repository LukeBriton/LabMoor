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
from labmoor.private import Problem, digest, encode
from labmoor.research import (
    absence_evidence,
    access,
    actions,
    control,
    limits,
    records,
    refusals,
    usage,
    verification,
    views,
)
from labmoor.research import protocol as wire


def refuse(peer, code, **extra):
    def exchange(argv, payload, timeout, **options):
        msg = wire.parse(payload.split(b"\n", 1)[1], wire.REQUEST)
        if msg["op"] != "submit":
            return SimpleNamespace(pid=333), peer.receive(argv, payload, timeout, **options)[1]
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
        plan, _, grant = refuse(peer, code)
    access.revoke(peer.home, grant)
    run = plan["run"]
    assert control.existing(peer.home, run)[1]["phase"] == "AMBIGUOUS"
    return run


def unavailable(peer, run, channel="terminal"):
    def exchange(argv, payload, timeout, **options):
        msg = wire.parse(payload.split(b"\n", 1)[1])
        if msg["op"] == "hello":
            return SimpleNamespace(pid=341), peer.receive(argv, payload, timeout, **options)[1]
        assert msg["op"] == "status"
        peer.commands.append("status")
        answer = wire.reply(msg, {"code": "UNAVAILABLE"}, ok=False)
        return SimpleNamespace(pid=342), transport.Capture(answer, b"", 0, "OK", sent=True)

    review = actions.preview(peer.home, "status", dict(run=run))
    with patch.object(transport, "_run", side_effect=exchange):
        with pytest.raises(Problem, match="RUNNER_UNAVAILABLE"):
            actions.perform(peer.home, review, actions.approved(review, channel))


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
    unavailable(peer, run)
    first = refusals.reconcile(home, run, None)
    unavailable(peer, run, "workbench")
    with patch.object(transport, "_run", side_effect=AssertionError):
        for stale in (initial, first):
            with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
                refusals.reconcile(home, run, stale["confirm"])
        preview = call(capsys, home, *opts)["refusal"]
        assert preview["code"] == "RUNNER_VRAM_LOW" and preview["gpu_count"] == 2
        assert not preview["released"] and preview["confirm"] != initial["confirm"]
        assert preview["version"] == "submit-refusal-v2"
        assert preview["evidence"] != first["evidence"]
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
            assert len(entry["refusal"]["journals"]) == 7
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
        assert view["reconciled"] and not view["routes"] and "refusal" not in view
        assert not view["can_cancel"] and not view["can_retry"] and not view["accepted_at"]
        assert not usage.selection(home, peer.host.id)["attempts"]
        assert verification.verify(home)["ok"]
        for op in ("read", "status", "cancel"):
            with pytest.raises(Problem, match="NOT_SUBMITTED"):
                control.recover(home, run, op, "no-grant")
        assert peer.commands.count("submit") == 1
        # Future work must go through a separate plan. The old plan cannot be dispatched again.
        assert peer.prepare()[0]["attempt"] != preview["attempt"]


def test_missing_status_calls_cannot_be_replaced_by_state_changes(peer):
    run = historic(peer)
    control.fail(peer.home, run, "status", "RUNNER_UNAVAILABLE")
    with pytest.raises(Problem):
        refusals.reconcile(peer.home, run, None)
    assert views.detail(peer.home, run)["held"]


def test_legacy_proof_replays_without_upgrading_or_ignoring_lost_status(peer):
    home = peer.home
    run = historic(peer)
    unavailable(peer, run)
    with records.transaction(home) as db:
        _, entry, proof = refusals.review(home, db, run)
        status = home / "transport" / (proof.pop("journals")[-1] + ".json")
        del proof["trace"]
        proof["version"] = "submit-refusal-v1"
        refusals.save(db, entry, proof)
    assert verification.verify(home, run)["ok"]
    assert control.existing(home, run)[1]["refusal"] == proof
    status.unlink()
    assert refusals.INVALID in verification.verify(home, run)["runs"][0]["issues"]
    assert control.existing(home, run)[1]["refusal"] == proof


def test_inconsistent_submit_order_blocks_release_even_with_matching_reply(peer):
    run = historic(peer)
    with records.transaction(peer.home) as db:
        (fence,) = db.execute(
            "SELECT rowid FROM audit WHERE subject=? AND operation='research-send-fence'",
            (run,),
        ).fetchone()
        # Swap preflight completion and the send fence without changing either history alone.
        assert db.execute("SELECT operation FROM audit WHERE rowid=?", (fence - 1,)).fetchone() == (
            "research-transport",
        )
        db.execute("UPDATE audit SET rowid=-1 WHERE rowid=?", (fence,))
        db.execute("UPDATE audit SET rowid=? WHERE rowid=?", (fence, fence - 1))
        db.execute("UPDATE audit SET rowid=? WHERE rowid=-1", (fence - 1,))
    with pytest.raises(Problem, match=refusals.INVALID):
        refusals.reconcile(peer.home, run, None)
    assert control.existing(peer.home, run)[1]["phase"] == "AMBIGUOUS"


@pytest.mark.parametrize(
    "defect",
    [
        "missing",
        "duplicate",
        "unpaired",
        "unfinished",
        "wrong-host",
        "wrong-grant",
        "missing-grant",
        "missing-decision",
        "launch-audit",
        "out-of-order",
        "future",
        "accepted",
        "other-error",
        "wrong-id",
        "bad-length",
        "bad-stdin",
        "no-hello",
        "no-preflight",
        "no-revocation",
        "extra-invocation",
    ],
)
def test_recheck_every_status_before_release(peer, defect):
    home = peer.home
    run = historic(peer)
    unavailable(peer, run)
    preview = refusals.reconcile(home, run, None)
    files = {
        body["context"]["operation"]: (path, body)
        for path in (home / "transport").glob("*.json")
        if (body := json.loads(path.read_bytes()))["context"].get("attempt") == preview["attempt"]
    }
    path, env = files["status"]
    intent = env["context"]
    grant = intent["grant"]
    with records.transaction(home) as db:
        if defect == "missing":
            path.unlink()
        elif defect == "duplicate":
            path.with_name(str(uuid4()) + ".json").write_bytes(path.read_bytes())
        elif defect == "unpaired":
            db.execute("DELETE FROM research_calls WHERE id=?", (intent["id"],))
            path.unlink()
        elif defect == "unfinished":
            db.execute("UPDATE research_calls SET finished=NULL WHERE id=?", (intent["id"],))
        elif defect == "wrong-host":
            db.execute("UPDATE research_calls SET host='other' WHERE id=?", (intent["id"],))
        elif defect == "wrong-grant":
            db.execute("UPDATE research_calls SET grant_id='other' WHERE id=?", (intent["id"],))
        elif defect == "missing-grant":
            db.execute("DELETE FROM research_grants WHERE id=?", (grant,))
        elif defect == "missing-decision":
            db.execute("DELETE FROM research_decisions")
        elif defect == "launch-audit":
            launch = files["submit"][1]["context"]["grant"]
            db.execute(
                "DELETE FROM audit WHERE subject=? AND operation='research-authority'", (launch,)
            )
        elif defect == "out-of-order":
            db.execute(
                "UPDATE audit SET rowid=(SELECT MAX(rowid)+1 FROM audit) "
                "WHERE subject=? AND operation='research-transport'",
                (intent["id"],),
            )
        elif defect == "future":
            db.execute(
                "UPDATE research_grants SET revoked='2099-01-01T00:00:00+00:00' WHERE id=?",
                (grant,),
            )
        elif defect == "no-revocation":
            db.execute("UPDATE research_grants SET revoked=NULL WHERE id=?", (grant,))
        elif defect == "extra-invocation":
            db.execute(
                "INSERT INTO research_calls VALUES(?,?,?,?,NULL,NULL,NULL)",
                (uuid4().hex, intent["host"], grant, encode(dict(intent, attempt=str(uuid4())))),
            )
        elif defect in ("no-hello", "no-preflight"):
            files[defect[3:]][0].unlink()
        else:
            if defect == "bad-stdin":
                env["stdin_sha256"] = digest("different request")
            elif defect == "bad-length":
                db.execute("UPDATE research_calls SET received=1 WHERE id=?", (intent["id"],))
            else:
                reply = wire.parse(wire.unb64(env["stdout"]["base64"], 512))
                if defect == "accepted":
                    reply.update(ok=True, body=dict(events=[dict(kind="accepted")]))
                elif defect == "other-error":
                    reply["body"] = dict(code="OTHER_ERROR")
                else:
                    reply["id"] = uuid4().hex
                raw = wire.frame(reply)
                env["stdout"] = absence_evidence.stream(raw)
                db.execute(
                    "UPDATE research_calls SET received=? WHERE id=?", (len(raw), intent["id"])
                )
            path.write_bytes(encode(env))
    with patch.object(transport, "_run", side_effect=AssertionError):
        for marker in (None, preview["confirm"]):
            with pytest.raises(Problem):
                refusals.reconcile(home, run, marker)
        assert control.existing(home, run)[1]["phase"] == "AMBIGUOUS"
        assert peer.commands.count("submit") == 1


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
