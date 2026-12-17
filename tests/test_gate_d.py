"""Offline checks for the one-trial observer. No SSH, terminal input or production inventory."""

import runpy
from pathlib import Path

import pytest

from labmoor import inventory, private
from labmoor.execution import codec, controller, evidence, ledger

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "docs/evidence/P02/disconnect_audit.py"
pytestmark = pytest.mark.skipif(
    (ROOT / "PKG-INFO").exists() and not MODULE.exists(), reason="No records in sdist"
)


@pytest.fixture
def audit():
    return runpy.run_path(str(MODULE))


@pytest.fixture
def preview(tmp_path):
    key, trust = tmp_path / "key", tmp_path / "trust"
    key.write_bytes(b"fixture")
    trust.write_bytes(b"pinned")
    host = inventory.Host(
        "p10",
        "demo",
        "demo",
        "example.invalid",
        2222,
        "demo",
        str(key),
        str(trust),
        "external-overlay",
    )
    inventory.save(tmp_path, host, host.profile)
    job = tmp_path / "测试 declaration.toml"
    template = (ROOT / "examples/existing-run.toml").read_text(encoding="utf8")
    job.write_text(template.replace('host = "demo"', 'host = "p10"'), encoding="utf8")
    return dict(ok=True, **controller.plan(tmp_path, job))


def test_plan_identity(audit, preview):
    plan = preview["plan"]
    first = dict(
        plan,
        plan_id=codec.identifier(),
        created_at="2000-01-01T00:00:00+00:00",
        expires_at="2000-01-01T00:05:00+00:00",
    )
    old = dict(ok=True, plan=first, plan_digest=codec.fingerprint("plan", first))
    audit["plan_check"](old, preview)
    for change in (
        dict(plan_id=first["plan_id"]),
        dict(binding="0" * 64),
        dict(expires_at=plan["created_at"]),
    ):
        changed = plan | change
        with pytest.raises(ValueError):
            audit["plan_check"](
                old, dict(ok=True, plan=changed, plan_digest=codec.fingerprint("plan", changed))
            )


def test_committed_intent_and_action_order(audit, preview, tmp_path):
    intent = audit["intent"]
    with pytest.raises(ValueError):
        intent(tmp_path, preview, 0)
    run, first = ledger.consume(tmp_path, preview["plan"], preview["plan_digest"])
    assert first
    sub, state, committed = intent(tmp_path, preview, 0)
    assert sub["run_id"] == run and state["receipt"] is None and committed["count"] == 1
    with pytest.raises(ValueError):
        intent(tmp_path, preview, 1)
    for i, op in enumerate(("reconcile", "reconcile", "logs", "logs"), 1):
        ledger.intent(tmp_path, run, op)
        assert intent(tmp_path, preview, i)[0] == sub
        with pytest.raises(ValueError):
            intent(tmp_path, preview, i - 1)


def test_recovery_from_acceptance_only(audit, preview, tmp_path):
    plan = preview["plan"]
    assert "plan_digest" not in plan
    run, first = ledger.consume(tmp_path, plan, preview["plan_digest"])
    assert first
    sub, _ = ledger.read_run(tmp_path, run)
    spec = sub["spec"]
    boot = codec.identifier()
    accepted = evidence.event(
        sub,
        [],
        "accepted",
        boot=boot,
        uid=spec["uid"],
        executable_sha256=spec["executable_sha256"],
        entry_sha256=spec["entry_sha256"],
    )
    reply = dict(events=[accepted], live=False, boot=boot, cancel_pending=False)
    ledger.record(tmp_path, run, "submit", reply)
    [listed] = ledger.runs(tmp_path)
    status = ledger.view(tmp_path, run)
    assert listed == status and codec.reference(status) == codec.reference(sub)
    assert status["observation"] == "FRESH" and status["control"] == "NONE"
    assert status["execution"] == "UNKNOWN" and status["reason"] == "START_UNVERIFIED"
    ledger.intent(tmp_path, run, "reconcile")
    recovered, state, _ = audit["intent"](tmp_path, preview, 1)
    assert recovered == sub and recovered["plan_digest"] == preview["plan_digest"]
    assert state["receipt"] == reply
    with pytest.raises(ValueError):
        audit["intent"](tmp_path, dict(preview, plan_digest="0" * 64), 1)


def test_only_pinned_requests(audit, preview, tmp_path):
    run, _ = ledger.consume(tmp_path, preview["plan"], preview["plan_digest"])
    sub, _ = ledger.read_run(tmp_path, run)
    ref = codec.reference(sub)
    request = audit["request"]
    for i, op in enumerate(("submit", "reconcile", "reconcile", "logs", "logs")):
        msg = request(codec.frame(codec.identifier(), "hello", {}), sub, i, False)
        assert msg["operation"] == "hello"
        payload = sub if not i else ref.copy()
        if i >= 3:
            payload.update(stream="stdout" if i == 3 else "stderr", offset=0, limit=4096)
        raw = codec.frame(codec.identifier(), op, payload)
        assert request(raw, sub, i, True)["payload"] == payload
        with pytest.raises(ValueError):
            request(raw, sub, i, False)
        with pytest.raises(ValueError):
            request(codec.frame(codec.identifier(), "cancel", ref), sub, i, True)
        with pytest.raises(ValueError):
            request(raw, dict(sub, attempt_id=codec.identifier()), i, True)
    for changed in (dict(limit=4095), dict(offset=1), dict(stream="stdout")):
        with pytest.raises(ValueError):
            request(codec.frame(codec.identifier(), "logs", payload | changed), sub, 4, True)


def test_budget_and_responses(audit, tmp_path):
    budget = audit["check_budget"]
    for i in range(1, 11):
        budget(tmp_path, i)
        key = codec.identifier()
        req = tmp_path / f"{i}.in.json"
        audit["save"](req, dict(request_id=key, op="hello"))
        with pytest.raises(FileExistsError):
            audit["save"](req, {})
        with pytest.raises(ValueError):
            budget(tmp_path, i)
        with pytest.raises(ValueError):
            budget(tmp_path, i + 1)
        reply = codec.frame(key, "hello", {}, reply=True)
        meta = dict(
            exit_code=0,
            started=True,
            size=len(reply),
            sha256=audit["sha"](reply),
            response=private.decode(reply),
        )
        audit["save"](tmp_path / f"{i}.out.json", meta)
        assert audit["reply_ok"](tmp_path, i) == {}
    with pytest.raises(ValueError):
        budget(tmp_path, 11)
    meta["response"]["request_id"] = codec.identifier()
    (tmp_path / "10.out.json").write_bytes(private.encode(meta))
    with pytest.raises(ValueError):
        audit["reply_ok"](tmp_path, 10)
