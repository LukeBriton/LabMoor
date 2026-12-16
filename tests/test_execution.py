"""T0/T2 controller, protocol and fault tests. No network or real signals."""

import copy
import hashlib
import io
import json
import os
import runpy
import shlex
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import pytest

from labmoor import cli, inventory, operation, state, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger, runtime, supervisor
from labmoor.private import Problem, encode

BOOT = codec.identifier()
FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "existing-run.toml"


def qualification_path(name):
    root = FIXTURE.parents[1]
    path = root / "docs/evidence/P02" / name
    if (root / "PKG-INFO").is_file() and not path.exists():
        pytest.skip("Repository qualification records are excluded from the sdist")
    return path


def test_qualification_script_bytes():
    """The approved byte vector must survive repository-wide documentation formatting."""
    raw = qualification_path("gates.md").read_bytes()
    marker = b"```text\nimport sys, time\n"
    assert raw.count(marker) == 1
    script = raw[raw.index(marker) + len(b"```text\n") :].split(b"```", 1)[0]
    expected = "fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062"
    assert expected.encode() in raw
    assert len(script) == 134 and hashlib.sha256(script).hexdigest() == expected


def test_preflight_request_bytes():
    source = qualification_path("preflight.py").read_bytes()
    assert source.endswith(b"\n") and b"\r" not in source
    payload = source.decode("ascii")
    command = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(payload)
    assert shlex.split(command) == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c", payload]
    gate = qualification_path("gates.md").read_text(encoding="utf8")
    for data in (source, command.encode("ascii")):
        assert f"{len(data)} 字节" in gate
        assert hashlib.sha256(data).hexdigest() in gate


def test_preflight_mount_filter():
    # Load only the definitions. No live probe, procfs, HOME or remote access.
    filesystem = runpy.run_path(str(qualification_path("preflight.py")))["filesystem"]

    def classify(raw):
        return filesystem(io.BytesIO(raw), b"31", b"8:1")

    other = b"310 1 8:1 / /other rw - ext4 /dev/example rw\n"
    mount = b"31 1 8:1 / /example rw shared:7 - nfs4 server:/export rw\n"
    assert classify(other + mount) == "nfs4"
    assert classify(mount.replace(b"nfs4", b"xfs")) == "xfs"
    assert classify(other) == "unknown"
    assert classify(mount.replace(b"8:1", b"8:2")) == "unknown"
    assert classify(mount.replace(b" - ", b" ")) == "unknown"
    assert classify(mount.replace(b"nfs4", b"invalid/type")) == "unknown"
    assert classify(mount.rstrip()) == "unknown"
    assert classify(b"x" * (1024 * 1024) + b"\n" + mount) == "unknown"


@pytest.fixture
def project(tmp_path, monkeypatch):
    home = tmp_path / "私有 空间"
    home.mkdir()
    key = home / "id"
    key.write_bytes(b"unread-credential")
    trust = home / "trusted"
    trust.write_bytes(b"known-host")
    host = inventory.Host(
        "demo",
        "demo",
        "demo",
        "example.invalid",
        2222,
        "operator",
        str(key),
        str(trust),
        "external-overlay",
    )
    inventory.save(home, host, host.profile)
    source = home / "执行.toml"
    source.write_bytes(FIXTURE.read_bytes())
    monkeypatch.setattr(transport, "bounded", Mock(side_effect=AssertionError("unexpected SSH")))
    return home, source


@pytest.fixture
def prepared(project):
    home, source = project
    result = controller.plan(home, source)
    return home, result["plan"], result["plan_digest"]


@pytest.fixture
def attempt(prepared):
    home, plan, digest = prepared
    run, first = ledger.consume(home, plan, digest)
    assert first
    sub, _ = ledger.read_run(home, run)
    return home, run, sub


def history(sub, n=3):
    s = sub["spec"]
    events = []
    for kind, body in (
        (
            "accepted",
            dict(
                boot=BOOT,
                uid=s["uid"],
                executable_sha256=s["executable_sha256"],
                entry_sha256=s["entry_sha256"],
            ),
        ),
        ("supervisor", dict(pid=101, start=23, uid=1001)),
        ("started", dict(pid=102, start=24, uid=1001)),
    )[:n]:
        events.append(evidence.event(sub, events, kind, **body))
    return events


def exited(sub, events, rc):
    events.append(
        evidence.event(
            sub,
            events,
            "exited",
            code=rc,
            stdout_bytes=1,
            stderr_bytes=0,
            stdout_truncated=False,
            stderr_truncated=False,
        )
    )


def response(events, live=True):
    return dict(events=events, live=live, boot=BOOT, cancel_pending=False)


def test_vectors_and_fixed_command():
    vector = {"z": [1, True, None], "a": "水 🚀"}
    assert encode(vector) == rb'{"a":"\u6c34 \ud83d\ude80","z":[1,true,null]}'
    assert codec.fingerprint("vector", vector) == (
        "697524d8ad7e1d36b542936948e2b2a93bacddf71836e436524eaf5df261e9c2"
    )
    digest = bundle.build()["runner"]
    assert shlex.split(bundle.command(digest)) == [
        "exec",
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "-c",
        bundle.BOOTSTRAP,
        digest,
    ]
    with pytest.raises(Problem):
        bundle.command("x;echo injected")


@pytest.mark.parametrize("value", [b"NaN", b"Infinity", b"1e999", b"true", b"1.0", b"2", b"{}"])
def test_frame_strict_version(value):
    raw = codec.frame(codec.identifier(), "hello", {})
    assert codec.parse(raw)["operation"] == "hello"
    with pytest.raises(Problem):
        codec.parse(raw.replace(b'"schema_version":1', b'"schema_version":' + value))


@pytest.mark.parametrize(
    "raw", [b"{}", b"x" * 65537, b'{"x":1,"x":1}\n', b"[]\n", b"\xff", b"{}\n{}\n"]
)
def test_reject_invalid_wire(raw):
    with pytest.raises(Problem):
        codec.parse(raw)


def test_protocol_binding():
    key = codec.identifier()
    raw = codec.frame(key, "status", {}, reply=True)
    for expected in [(codec.identifier(), "status"), (key, "cancel")]:
        with pytest.raises(Problem):
            codec.parse(raw, expected)
    with pytest.raises(Problem):
        codec.parse(codec.frame(key, "hello", {"hidden": True}))
    with pytest.raises(Problem):
        codec.parse(codec.frame(key, "logs", {}))
    with pytest.raises(Problem):
        codec.parse(codec.frame(key, "status", {}, reply=True, error="secret"), (key, "status"))


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("uid", 0),
        ("uid", True),
        ("entry", "/home/a/../b"),
        ("cwd", "//bad"),
        ("cwd", "relative"),
        ("executable", "-oProxyCommand"),
        ("entry_sha256", ""),
        ("executable_sha256", "x" * 64),
        ("argv", "echo hello"),
        ("argv", ["a\nb"]),
        ("argv", ["--token=hidden"]),
        ("env", {"SSH_AUTH_SOCK": "bad"}),
        ("env", {"HTTPS_PROXY": "http://invalid"}),
        ("env", {"OMP_NUM_THREADS": 1}),
        ("env", {"OPENAI_API_KEY": "bad"}),
        ("seconds", 0),
        ("output_bytes", 10**8),
        ("escalate", 1),
        ("unknown", True),
    ],
)
def test_invalid_spec(prepared, field, bad):
    _, plan, _ = prepared
    with pytest.raises(Problem):
        codec.validate_spec({**plan["spec"], field: bad})


def test_direct_executable(prepared):
    _, plan, _ = prepared
    s = dict(plan["spec"], executable="/usr/bin/sleep", entry="", entry_sha256="", argv=["2"])
    codec.validate_spec(s)
    assert codec.command(s) == ["/usr/bin/sleep", "2"]
    for other in (dict(s, argv=["-c", "whoami"]), dict(s, executable="/usr/bin/sh")):
        with pytest.raises(Problem):
            codec.validate_spec(other)


def test_changed_approval_and_noninteractive(prepared, monkeypatch):
    home, plan, digest = prepared
    monkeypatch.setattr(sys, "stdin", io.StringIO("yes"))
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        controller.apply(home, plan["plan_id"], "0" * 64)
    with pytest.raises(Problem, match="OPERATOR_REQUIRED"):
        controller.apply(home, plan["plan_id"], digest)
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        ledger.consume(home, dict(plan, generation=2), digest)
    monkeypatch.setattr(controller, "now", lambda: plan["expires_at"])
    with pytest.raises(Problem, match="APPROVAL_EXPIRED"):
        controller.apply(home, plan["plan_id"], digest)
    assert ledger.runs(home) == []


@pytest.mark.parametrize("name", ["执行.toml", "trusted", "id"])
def test_changed_during_review(prepared, name, monkeypatch):
    home, p, digest = prepared

    def replace(*args):
        path = home / name
        with path.open("ab") as f:
            f.write(b"\nextra = true")

    monkeypatch.setattr(operation, "confirm", replace)
    with pytest.raises(Problem, match="INVALID_EXECUTION|PREVIEW_CHANGED"):
        controller.apply(home, p["plan_id"], digest)
    assert ledger.runs(home) == []


def test_cli_offline_and_repeated_apply(capsys, attempt):
    home, run, sub = attempt

    def call(*args, status=0):
        assert cli.main(["--home", str(home), *args, "--json"]) == status
        return json.loads(capsys.readouterr().out)

    assert call("runs", "list")["runs"][0]["run_id"] == run
    assert call("status", run)["run"]["observation"] == "NEVER_OBSERVED"
    assert not call("events", run)["run"]["events"]
    assert call("receipt", run)["run"]["cursor"] == 0
    assert call("status", "missing", status=2)["error"]["code"] == "UNKNOWN_RUN"
    assert call("runner", "bundle")["runner"] == sub["runner"]
    assert call("runner", "bundle", "--directory", str(home))["saved"]
    assert call("plan", str(FIXTURE))["plan"]["mode"] == "existing"
    with ledger.transaction(home) as db:
        plan = db.execute("SELECT plan FROM runs").fetchone()[0]
    result = call("apply", plan, "--confirm", sub["plan_digest"])
    assert result["repeated"] and result["run"]["attempt_id"] == sub["attempt_id"]
    assert call("cancel", run, status=3)["error"]["code"] == "RECONCILE_FIRST"


def test_concurrent_apply_lost_ack_and_restart(prepared, monkeypatch):
    home, p, digest = prepared
    rendezvous = threading.Barrier(2)
    monkeypatch.setattr(operation, "confirm", lambda *_: rendezvous.wait(10))
    calls = []
    sub = {}

    def exchange(args, raw, **kwargs):
        request = codec.parse(raw)
        op = request["operation"]
        calls.append(op)
        assert args[-1] == bundle.command(p["runner"])
        assert b"unread-credential" not in raw and b"operator" not in raw
        assert "StrictHostKeyChecking=yes" in args and "ForwardAgent=no" in args
        if op == "hello":
            result = dict(uid=1001, version=codec.RUNNER, runner=p["runner"], boot=BOOT)
        elif op == "submit":
            sub.update(request["payload"])
            assert ledger.read_run(home, sub["run_id"])[0] == sub
            raise Problem("SSH_TIMEOUT", 4)
        else:
            assert op == "reconcile" and request["payload"] == codec.reference(sub)
            result = response(history(sub))
        return codec.frame(request["request_id"], op, result, reply=True)

    monkeypatch.setattr(transport, "bounded", exchange)
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda _: controller.apply(home, p["plan_id"], digest), range(2)))
    assert sorted(status for _, status in replies) == [0, 4]
    assert len({result["run"]["run_id"] for result, _ in replies}) == 1
    (row,) = ledger.runs(home)
    assert row["execution"] == "UNKNOWN" and row["observation"] == "UNREACHABLE"
    assert calls == ["hello", "submit"]
    monkeypatch.setattr(operation, "confirm", lambda *_: None)
    result, status = controller.query(home, row["run_id"], "reconcile")
    assert status == 0 and result["run"]["execution"] == "RUNNING"
    assert controller.apply(home, p["plan_id"], digest)[0]["repeated"]
    assert calls == ["hello", "submit", "hello", "reconcile"]
    with ledger.transaction(home) as db:
        assert db.execute("SELECT count(*) FROM runs").fetchone() == (1,)


def test_atomic_rollback_and_unknown_schema(prepared, monkeypatch):
    home, plan, digest = prepared
    with monkeypatch.context() as m:
        m.setattr(ledger, "audit", Mock(side_effect=sqlite3.OperationalError()))
        with pytest.raises(Problem, match="LEDGER_UNAVAILABLE"):
            ledger.consume(home, plan, digest)
    assert ledger.runs(home) == []
    with ledger.transaction(home) as db:
        db.execute("PRAGMA user_version=99")
    with pytest.raises(Problem, match="LEDGER_VERSION"):
        ledger.consume(home, plan, digest)


def test_run_bound_to_account(attempt, monkeypatch):
    home, run, _ = attempt
    monkeypatch.setattr(ledger, "actor", lambda: "unrelated")
    with pytest.raises(Problem, match="OPERATOR_MISMATCH"):
        controller.query(home, run, "cancel")


def test_expiry_while_operator_is_reviewing(prepared, monkeypatch):
    home, plan, digest = prepared

    def wait(*_):
        monkeypatch.setattr(ledger, "now", lambda: plan["expires_at"])

    monkeypatch.setattr(operation, "confirm", wait)
    with pytest.raises(Problem, match="APPROVAL_EXPIRED"):
        controller.apply(home, plan["plan_id"], digest)
    assert not ledger.runs(home)


def test_corrupt_log_block(attempt):
    home, run, sub = attempt
    events = history(sub)
    exited(sub, events, 0)
    data = response(events, False)
    request = dict(codec.reference(sub), stream="stdout", offset=0, limit=1)
    for value in ("!", "AAAA", ""):
        data["log"] = dict(stream="stdout", offset=0, base64=value)
        with pytest.raises(Problem):
            ledger.record(home, run, "logs", data, request)
        assert ledger.view(home, run)["cursor"] == 0


def test_incompatible_never_submits(prepared, monkeypatch):
    home, p, digest = prepared
    monkeypatch.setattr(operation, "confirm", Mock())
    hello = dict(uid=1001, boot=BOOT, runner=p["runner"], version="p02.0")
    rpc = Mock(return_value=hello)
    monkeypatch.setattr(controller, "_exchange", rpc)
    result, code = controller.apply(home, p["plan_id"], digest)
    assert code == 5 and result["error"]["code"] == "INCOMPATIBLE"
    assert rpc.call_count == 1 and rpc.call_args.args[-2] == "hello"


def test_trust_failure_quarantines_execution(prepared, monkeypatch):
    home, p, digest = prepared
    monkeypatch.setattr(operation, "confirm", lambda *_: None)
    transport.bounded.side_effect = transport.TransportFailure(
        "SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3, "HOST_KEY"
    )
    result, status = controller.apply(home, p["plan_id"], digest)
    assert status == 3 and result["run"]["execution"] == "UNKNOWN"
    host = controller.target(home, "demo")
    assert state.record_path(home, host, "unverified").is_file()
    with pytest.raises(Problem, match="IDENTITY_UNVERIFIED"):
        controller.plan(home, FIXTURE)
    assert transport.bounded.call_count == 1


@pytest.mark.parametrize("field", ["argv", "env", "host", "entry_sha256"])
def test_submission_content(attempt, field):
    _, _, s = attempt
    s["spec"][field] = dict(argv=["b"], env={}, host="other", entry_sha256="f" * 64)[field]
    s["input_digest"] = codec.input_digest(s["spec"])
    with pytest.raises(Problem, match="CONFLICT"):
        codec.validate_submission(s)


def test_terminal_replay_gap_stale_and_conflict(attempt, monkeypatch):
    home, run, sub = attempt
    events = history(sub)
    ledger.record(home, run, "status", response(events))
    ledger.failure(home, run, "status", "SSH_TIMEOUT")
    row = ledger.view(home, run)
    assert row["execution"] == "RUNNING" and row["observation"] == "UNREACHABLE"
    exited(sub, events, 0)
    with pytest.raises(Problem, match="EVENT_GAP"):
        ledger.record(home, run, "events", response(events[:2] + events[3:]))
    for _ in range(2):
        ledger.record(home, run, "events", response(events, False))
    row = ledger.view(home, run, events=True)
    assert row["cursor"] == 4 and row["events"] == events and row["execution"] == "SUCCEEDED"
    for changed in (events[:-1], history(sub)):
        with pytest.raises(Problem, match="CONFLICT"):
            ledger.record(home, run, "events", response(changed))
    corrupt = copy.deepcopy(events)
    corrupt[-1]["payload"]["code"] = 1
    with pytest.raises(Problem, match="CONFLICT"):
        ledger.record(home, run, "events", response(corrupt, False))
    monkeypatch.setattr(ledger, "now", lambda: "2100-01-01T00:00:00+00:00")
    assert ledger.view(home, run)["observation"] == "STALE"
    assert ledger.view(home, run)["execution"] == "SUCCEEDED"


def test_synthetic_boot_and_disappearance(attempt):
    home, run, sub = attempt
    data = response(history(sub), False)
    ledger.record(home, run, "status", data)
    assert ledger.view(home, run)["execution"] == "UNKNOWN"
    changed = dict(data, boot=codec.identifier())
    ledger.record(home, run, "reconcile", changed)
    assert ledger.view(home, run)["execution"] == "INTERRUPTED"
    with pytest.raises(Problem, match="CONFLICT"):
        ledger.record(home, run, "status", data)


def test_missing_receipt_and_malformed(attempt, monkeypatch):
    home, run, sub = attempt
    monkeypatch.setattr(runtime, "private", Mock())
    folder = home / sub["attempt_id"]
    folder.mkdir()
    with pytest.raises(Problem, match="MISSING_RECEIPT"):
        runtime.submit(folder, sub)
    (folder / "receipt.json").write_bytes(b'{"untrusted":"secret"}')
    with pytest.raises(Problem, match="INVALID_RECEIPT"):
        runtime.submit(folder, sub)
    assert ledger.view(home, run)["execution"] == "UNKNOWN"


def test_cancel_lost_ack_racing_exit(attempt, monkeypatch):
    home, run, sub = attempt
    events = history(sub)
    ledger.record(home, run, "status", response(events))
    monkeypatch.setattr(operation, "confirm", Mock())
    monkeypatch.setattr(controller, "_hello", Mock(return_value=dict(uid=1001, boot=BOOT)))
    monkeypatch.setattr(controller, "_exchange", Mock(side_effect=Problem("SSH_TIMEOUT", 4)))
    result, status = controller.query(home, run, "cancel")
    assert status == 4 and result["run"]["control"] == "CANCEL_REQUESTED"
    assert result["run"]["execution"] == "RUNNING"
    with pytest.raises(Problem, match="RECONCILE_FIRST"):
        controller.query(home, run, "cancel")
    events.append(evidence.event(sub, events, "cancel_requested"))
    events.append(evidence.event(sub, events, "signal_requested", signal=15))
    events.append(evidence.event(sub, events, "signal_sent", signal=15))
    exited(sub, events, 0)
    ledger.record(home, run, "status", response(events, False))
    assert ledger.view(home, run)["execution"] == "SUCCEEDED"


@pytest.mark.parametrize(
    "error", ["owner", "start", "boot", "token", "reaped", "pid", "supervisor"]
)
def test_no_wrong_signal(attempt, monkeypatch, error):
    home, run, sub = attempt
    folder = home / sub["attempt_id"]
    folder.mkdir()
    monkeypatch.setattr(runtime, "private", Mock())
    monkeypatch.setattr(runtime, "sync", Mock())
    monkeypatch.setattr(supervisor, "boot", lambda: codec.identifier() if error == "boot" else BOOT)
    events = history(sub)
    receipt = runtime.Receipt(folder, sub, codec.fingerprint("claim", "mine"), events)
    receipt.append("cancel_requested")
    child = Mock(pid=103 if error == "pid" else 102)
    child.poll.return_value = 0 if error == "reaped" else None
    actual = dict(events[2]["payload"])
    if error == "owner":
        actual["uid"] = 1002
    if error == "start":
        actual["start"] = 999
    monkeypatch.setattr(runtime, "process", lambda *args, **kwargs: actual)
    monkeypatch.setattr(
        supervisor, "process", lambda _: {} if error == "supervisor" else events[1]["payload"]
    )
    kill = Mock()
    monkeypatch.setattr(os, "kill", kill)
    assert not supervisor.deliver(receipt, "other" if error == "token" else "mine", child, 15)
    kill.assert_not_called()
    assert receipt.events[-1]["kind"] == "signal_unverified"


@pytest.mark.parametrize(
    "stage",
    ["pre_receipt", "accepted", "supervisor", "spawn", "identity", "terminal", "launch_error"],
)
def test_fault_windows(attempt, monkeypatch, stage):
    home, run, sub = attempt
    folder = home / sub["attempt_id"]
    monkeypatch.setattr(runtime, "private", Mock())
    monkeypatch.setattr(runtime, "sync", Mock())
    monkeypatch.setattr(runtime, "boot", lambda: BOOT)
    monkeypatch.setattr(runtime, "matches", lambda *_: False)
    expected = history(sub)
    monkeypatch.setattr(runtime, "verify", lambda _: expected[0]["payload"])

    def launch(receipt, secret):
        if stage == "launch_error":
            raise OSError
        if stage == "accepted":
            return
        receipt.append("supervisor", **expected[1]["payload"])
        if stage == "supervisor":
            return
        # Model failure after Popen returned, before identity reached stable storage.
        if stage == "spawn":
            raise RuntimeError("crash")
        receipt.append("started", **expected[2]["payload"])
        if stage == "terminal":
            with monkeypatch.context() as m:
                m.setattr(os, "replace", Mock(side_effect=OSError("disk full")))
                with pytest.raises(OSError):
                    receipt.append(
                        "exited",
                        code=0,
                        stdout_bytes=1,
                        stderr_bytes=0,
                        stdout_truncated=False,
                        stderr_truncated=False,
                    )

    launcher = Mock(side_effect=launch)
    monkeypatch.setattr(runtime, "launch", launcher)
    if stage == "pre_receipt":
        with monkeypatch.context() as m:
            m.setattr(os, "fsync", Mock(side_effect=OSError("disk full")))
            with pytest.raises(OSError):
                runtime.submit(folder, sub)
        with pytest.raises(Problem, match="MISSING_RECEIPT"):
            runtime.submit(folder, sub)
        launcher.assert_not_called()
        return
    if stage == "spawn":
        with pytest.raises(RuntimeError):
            runtime.submit(folder, sub)
    else:
        runtime.submit(folder, sub)
    duplicate = runtime.submit(folder, sub)
    assert launcher.call_count == 1
    ledger.record(home, run, "reconcile", duplicate.status("status", codec.reference(sub)))
    row = ledger.view(home, run)
    assert row["execution"] == "UNKNOWN" and row["exit_code"] is None
    if stage == "launch_error":
        assert row["reason"] == "SUPERVISOR_LAUNCH"
