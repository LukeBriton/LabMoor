"""Synthetic Gate F. Each controller and each pipe responder runs in a new process."""

import base64
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from labmoor import operation, private, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "docs/evidence/P02/cancel_trial.py"


def cancelled(sub, boot, *, escalate=False):
    spec = sub["spec"]
    rows = []

    def add(kind, **fields):
        rows.append(evidence.event(sub, rows, kind, **fields))

    add(
        "accepted",
        boot=boot,
        uid=spec["uid"],
        executable_sha256=spec["executable_sha256"],
        entry_sha256=spec["entry_sha256"],
    )
    add("supervisor", uid=spec["uid"], pid=42, start=104)
    add("started", uid=spec["uid"], pid=43, start=105)
    add("cancel_requested")
    for sig in [15, 9] if escalate else [15]:
        add("signal_requested", signal=sig)
        add("signal_sent", signal=sig)
    add(
        "exited",
        code=-9 if escalate else -15,
        stdout_bytes=15,
        stderr_bytes=0,
        stdout_truncated=False,
        stderr_truncated=False,
    )
    return rows


def client(folder):
    return [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "reply", str(folder)]


def respond(folder):
    msg = codec.parse(sys.stdin.buffer.read())
    pin = private.decode((folder / "pin.json").read_bytes())
    boot = pin["boot"]
    op = msg["operation"]
    req = msg["payload"]
    if op == "hello":
        data = dict(version=codec.RUNNER, runner=pin["runner"], uid=pin["spec"]["uid"], boot=boot)
    else:
        if op == "submit":
            rows = cancelled(req, boot)
            operation.exclusive(folder / "fixture.json", dict(rows=rows))
            rows = rows[:1]
        else:
            rows = private.decode((folder / "fixture.json").read_bytes())["rows"]
            assert codec.reference(req) == codec.reference(rows[0])
            if not (folder / "cancel-done.json").exists():
                rows = rows[:3]
        pending = op == "cancel" or len(rows) > 3
        data = dict(events=rows, boot=boot, live=len(rows) == 3, cancel_pending=pending)
        if op == "logs":
            stream = req["stream"]
            raw = b"started cancel\n" if stream == "stdout" else b""
            data["log"] = dict(stream=stream, offset=0, base64=base64.b64encode(raw).decode())
    sys.stdout.buffer.write(codec.frame(msg["request_id"], op, data, reply=True))


def controller_process(folder, label):
    # Test-only confirmation double, with an in-process ban on every non-fixture executable.
    assert controller.target(folder.parent.parent, "p10").address == "example.invalid"

    def guard(event, args):
        if event == "subprocess.Popen":
            assert args[0] in (None, sys.executable)
            assert args[1] == (subprocess.list2cmdline(argv) if sys.platform == "win32" else argv)

    argv = [*client(folder), bundle.command(bundle.build()["runner"])]
    sys.addaudithook(guard)
    helper = folder / "cancel_trial.py"
    assert helper.read_bytes() == HELPER.read_bytes()
    with (
        patch.object(transport, "client_args", return_value=client(folder)),
        patch.object(operation, "confirm") as confirm,
    ):
        sys.argv = [str(helper), label]
        runpy.run_path(str(helper), run_name="__main__")
        assert confirm.call_count == int(
            label in ("apply", "first", "cancel", "second", "stdout", "stderr")
        )


if __name__ == "__main__":
    path = Path(sys.argv[2])
    if sys.argv[1] == "reply":
        respond(path)
    else:
        controller_process(path, sys.argv[3])
    sys.exit(0)


# The installed wheel's isolated child interpreters have no test dependencies.
import pytest  # noqa: E402

pytestmark = pytest.mark.skipif(
    (ROOT / "PKG-INFO").exists() and not HELPER.exists(), reason="No records in sdist"
)


def step(folder, label, *, success=True):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "control", str(folder), label],
        capture_output=True,
        timeout=30,
    )
    assert (result.returncode == 0) == success, (result.stdout, result.stderr)


@pytest.fixture
def trial(tmp_path):
    previous = runpy.run_path(str(Path(__file__).with_name("test_gate_e.py")))
    earlier, _ = previous["trial"].__wrapped__(tmp_path)
    home = earlier.parent.parent
    folder = earlier.parent / "资格 F"
    folder.mkdir()
    for name in ("lost_ack.py", "cancel_trial.py"):
        (folder / name).write_bytes((HELPER.parent / name).read_bytes())
    h = runpy.run_path(str(HELPER))
    boot = h["read"](earlier, "pin")["boot"]
    source = earlier / "job.toml"
    (folder / "job.toml").write_text(
        source.read_text(encoding="utf8").replace("lost-ack", "cancel"), encoding="utf8"
    )
    with patch.object(transport, "client_args", return_value=client(folder)):
        p = controller.plan(home, source)
        run, _ = ledger.consume(home, p["plan"], p["plan_digest"])
        sub, _ = ledger.read_run(home, run)
        rows = previous["events"](sub, boot, (17, 18))
        ledger.failure(home, run, "submit", "SSH_TIMEOUT")
        for size in (3, 4):
            ledger.intent(home, run, "reconcile")
            ledger.record(
                home,
                run,
                "reconcile",
                dict(events=rows[:size], live=size == 3, cancel_pending=False, boot=boot),
            )
        argv = [*client(folder), bundle.command(sub["runner"])]
        pin = dict(
            spec=dict(sub["spec"], argv=["cancel"]),
            runner=sub["runner"],
            binding=sub["binding"],
            boot=boot,
            argv=private.digest(argv),
            history=h["history"](home),
        )
        operation.exclusive(folder / "pin.json", pin)
    return folder, h


def test_handoff_and_rejections(trial):
    folder, h = trial
    home = folder.parent.parent

    def read(name):
        return h["read"](folder, name)

    for name in ("plan", "apply", "first"):
        step(folder, name)
    assert read("apply")["run"]["reason"] == "START_UNVERIFIED"
    preview, pin = read("plan"), read("pin")
    sub, state = h["prior"](folder, preview, 2)
    row = read("first")["run"]
    data = state["receipt"]
    h["live"](sub, data, row, pin["boot"])
    for bad in (
        dict(execution="SUCCEEDED"),
        dict(observation="STALE"),
        dict(control="CANCEL_REQUESTED"),
        dict(run_id=codec.identifier()),
        dict(attempt_id=codec.identifier()),
        dict(submission_digest="0" * 64),
    ):
        with pytest.raises(ValueError):
            h["live"](sub, data, row | bad, pin["boot"])
    with pytest.raises(ValueError):
        h["live"](sub, data, row, codec.identifier())
    with pytest.raises(ValueError):
        h["live"](sub, dict(data, live=False), row, pin["boot"])
    with pytest.raises(ValueError):
        h["identity"](home, dict(preview, plan_digest="0" * 64), 2)
    with (
        patch.object(ledger, "now", return_value="2100-01-01T00:00:00+00:00"),
        pytest.raises(ValueError),
    ):
        h["arguments"](folder, "cancel", preview, pin)
    natural = data["events"].copy()
    natural.append(
        evidence.event(
            sub,
            natural,
            "exited",
            code=0,
            stdout_bytes=15,
            stderr_bytes=16,
            stdout_truncated=False,
            stderr_truncated=False,
        )
    )
    with pytest.raises(ValueError):
        h["live"](sub, dict(data, events=natural, live=False), row, pin["boot"])
    step(folder, "apply", success=False)
    step(folder, "cancel")
    assert read("cancel")["run"]["control"] == "CANCEL_REQUESTED"
    assert read("cancel")["run"]["execution"] == "RUNNING"
    _, pending = h["prior"](folder, preview, 3)
    with pytest.raises(ValueError):
        h["terminal"](sub, pending["receipt"], read("cancel")["run"], pin["boot"])
    with pytest.raises(ValueError):
        h["arguments"](folder, "cancel", preview, pin)
    step(folder, "cancel", success=False)
    for name in ("second", "receipt", "events", "stdout", "stderr"):
        step(folder, name)
    assert read("second")["run"]["exit_code"] == -15
    assert read("second")["run"]["control"] == "CANCEL_REQUESTED"
    assert read("stderr")["log"]["base64"] == ""
    step(folder, "stderr", success=False)
    assert len(list(folder.glob("*-in.json"))) == 12
    assert [read(f"{i}-in")["op"] for i in range(1, 13)] == [
        s for op in h["OPS"] for s in ("hello", op)
    ]
    assert len(ledger.runs(home)) == 3
    assert h["history"](home, preview["plan"]["plan_id"]) == pin["history"]
    observer = h["Trial"](folder, "cancel", pin, preview)
    observer.calls = observer.launches = 2
    with pytest.raises(ValueError):
        observer.audit("subprocess.Popen", ())


def test_signal_and_output_evidence(trial):
    folder, h = trial
    step(folder, "plan")
    step(folder, "apply")
    sub, _ = h["prior"](folder, h["read"](folder, "plan"), 1)
    boot = h["read"](folder, "pin")["boot"]
    for escalate in (False, True):
        events = cancelled(sub, boot, escalate=escalate)
        data = dict(events=events, boot=boot, live=False, cancel_pending=True)
        row = dict(
            **codec.reference(sub),
            **evidence.observation(sub, data),
            observation="FRESH",
            logs_synced=False,
        )
        h["terminal"](sub, data, row, boot)
        for wrong in (
            events[:4] + events[-1:],
            events[:-2] + events[-1:],
            events[:-1] + [dict(events[-1], payload=dict(events[-1]["payload"], code=-2))],
            events[:-1] + [dict(events[-1], payload=dict(events[-1]["payload"], code=0))],
        ):
            with pytest.raises((private.Problem, ValueError)):
                h["terminal"](sub, dict(data, events=wrong), row, boot)
    for stream, actual in (("stderr", b"x"), ("stdout", b""), ("stdout", b"started cancel\r\n")):
        with pytest.raises(ValueError):
            h["output"](
                stream, dict(stream=stream, offset=0, base64=base64.b64encode(actual).decode())
            )
