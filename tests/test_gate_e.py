"""Synthetic Gate E. Each controller and each pipe responder runs in a new process."""

import base64
import hashlib
import runpy
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from labmoor import inventory, operation, private, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "docs/evidence/P02/lost_ack.py"


def events(sub, boot, sizes):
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
    add(
        "exited",
        code=0,
        stdout_bytes=sizes[0],
        stderr_bytes=sizes[1],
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
            if (folder / "transport-error").exists():
                sys.exit(7)
            if (folder / "wrong-reply").exists():
                msg["request_id"] = codec.identifier()
            rows = events(req, boot, (17, 18))
            if (folder / "wrong-acceptance").exists():
                rows[0]["attempt_id"] = codec.identifier()
            operation.exclusive(folder / "synthetic.json", dict(rows=rows))
            rows = rows[:1]
        else:
            rows = private.decode((folder / "synthetic.json").read_bytes())["rows"]
            assert codec.reference(req) == codec.reference(rows[0])
            if not (folder / "first-done.json").exists() and not (folder / "late").exists():
                rows = rows[:3]
        data = dict(events=rows, boot=boot, live=len(rows) == 3, cancel_pending=False)
        if op == "logs":
            stream = req["stream"]
            raw = b"started lost-ack\n" if stream == "stdout" else b"finished lost-ack\n"
            data["log"] = dict(stream=stream, offset=0, base64=base64.b64encode(raw).decode())
    sys.stdout.buffer.write(codec.frame(msg["request_id"], op, data, reply=True))


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def trace_submit(folder: Path, steps: list):
    # Trial replaces transport.bounded and audits its original frame. Observe without
    # wrapping it. Only non-None returns prove successful completion of these calls.
    bounded = transport.bounded.__code__

    def observe(frame, event, result):
        code = frame.f_code
        if event == "call" and code is operation.exclusive.__code__:
            if frame.f_locals["file"] == folder / "injected.json":
                steps.append(["injected", private.digest(frame.f_locals["data"])])
        if event != "return" or result is None:
            return
        if code is bounded:
            payload = frame.f_locals["payload"]
            if private.decode(payload)["operation"] == "submit":
                steps.append(
                    ["returned", frame.f_locals["proc"].returncode, sha(payload), sha(result)]
                )
        elif code is codec.parse.__code__:
            expected = frame.f_locals["expected"]
            if expected and expected[1] == "submit":
                raw = frame.f_locals["raw"]
                steps.append(["parsed", expected[0], sha(raw), private.digest(result["payload"])])
        elif code is evidence.observation.__code__:
            sub, data = frame.f_locals["sub"], frame.f_locals["data"]
            steps.append(["validated", codec.reference(sub), private.digest(data), result["boot"]])

    return observe


def controller_process(folder, label):
    # Test-only confirmation double, with an in-process ban on every non-fixture executable.
    assert controller.target(folder.parent.parent, "p10").address == "example.invalid"

    def guard(event, args):
        if event == "subprocess.Popen":
            assert args[0] in (None, sys.executable)
            assert args[1] == (subprocess.list2cmdline(argv) if sys.platform == "win32" else argv)

    argv = [*client(folder), bundle.command(bundle.build()["runner"])]
    sys.addaudithook(guard)
    helper = folder / "lost_ack.py"
    assert helper.read_bytes() == HELPER.read_bytes()
    with (
        ExitStack() as stack,
        patch.object(transport, "client_args", return_value=client(folder)),
        patch.object(operation, "confirm") as confirm,
    ):
        if label == "apply":
            steps = []
            if (folder / "constant-clock").exists():
                stack.enter_context(patch.object(time, "monotonic_ns", lambda: 165562000000))
            stack.callback(sys.setprofile, sys.getprofile())
            sys.setprofile(trace_submit(folder, steps))
        sys.argv = [str(helper), label]
        runpy.run_path(str(helper), run_name="__main__")
        assert confirm.call_count == int(label in ("apply", "first", "second", "stdout", "stderr"))
    if label == "apply":
        operation.exclusive(folder / "trace.json", dict(steps=steps))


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
    root = tmp_path.resolve()
    folder = root / "state" / "资格 E"
    folder.mkdir(parents=True)
    (folder / "lost_ack.py").write_bytes(HELPER.read_bytes())
    for key in ("trust", "key"):
        (root / key).write_bytes(b"synthetic")
    host = inventory.Host(
        "p10",
        "demo",
        "demo",
        "example.invalid",
        2222,
        "demo",
        str(root / "key"),
        str(root / "trust"),
        "external-overlay",
    )
    inventory.save(root, host, host.profile)
    fixture = (ROOT / "examples/existing-run.toml").read_text(encoding="utf8")
    fixture = (
        fixture.replace('host = "demo"', 'host = "p10"')
        .replace("trial 1", "disconnect")
        .replace("seconds = 30", "seconds = 90")
    )
    old = root / "earlier.toml"
    old.write_text(fixture, encoding="utf8")
    (folder / "job.toml").write_text(fixture.replace("disconnect", "lost-ack"), encoding="utf8")
    boot = codec.identifier()
    helper = runpy.run_path(str(HELPER))
    with patch.object(transport, "client_args", return_value=client(folder)):
        expired = controller.proposal(root, old, codec.identifier(), "2000-01-01T00:00:00+00:00")
        ledger.save(root, old, expired)
        d = controller.plan(root, old)
        run, _ = ledger.consume(root, d["plan"], d["plan_digest"])
        sub, _ = ledger.read_run(root, run)
        rows = events(sub, boot, (19, 20))
        ledger.record(
            root, run, "submit", dict(events=rows[:1], live=False, cancel_pending=False, boot=boot)
        )
        ledger.intent(root, run, "reconcile")
        ledger.record(
            root, run, "reconcile", dict(events=rows, live=False, cancel_pending=False, boot=boot)
        )
        spec = dict(sub["spec"], argv=["lost-ack"])
        argv = [*client(folder), bundle.command(sub["runner"])]
        pin = dict(
            spec=spec,
            binding=sub["binding"],
            runner=sub["runner"],
            boot=boot,
            argv=private.digest(argv),
            history=helper["history"](root),
        )
        operation.exclusive(folder / "pin.json", pin)
    return folder, helper


def verify_submit(read, sub: dict, steps: list, injected: dict) -> None:
    # Reconstruct both wire frames independently from the ledger and pipe responder.
    sent, received = read("2-in"), read("2-out")
    key, ref = sent["key"], codec.reference(sub)
    request = codec.frame(key, "submit", sub)
    accepted = read("synthetic")["rows"][:1]
    boot = read("pin")["boot"]
    data = dict(events=accepted, boot=boot, live=False, cancel_pending=False)
    reply = codec.frame(key, "submit", data, reply=True)
    assert sent["op"] == "submit" and sent["ref"] == ref
    assert (sent["size"], sent["sha"]) == (len(request), sha(request))
    assert (received["exit"], received["size"], received["sha"]) == (0, len(reply), sha(reply))
    assert accepted[0]["kind"] == "accepted" and codec.reference(accepted[0]) == ref
    assert evidence.observation(sub, data)["boot"] == boot
    assert injected["request"] == key and injected["ref"] == ref
    assert injected["response"] == sha(reply) and injected["fault"] == "SSH_TIMEOUT"
    assert injected["count"] == 1 and injected["prefix"] == private.digest(accepted)
    assert steps == [
        ["returned", 0, sha(request), sha(reply)],
        ["parsed", key, sha(reply), private.digest(data)],
        ["validated", ref, private.digest(data), boot],
        ["injected", private.digest(injected)],
    ]


@pytest.mark.parametrize("late", [False, True])
def test_full_process_handoff(trial, late):
    folder, h = trial
    home = folder.parent.parent
    if late:
        (folder / "late").touch()

    def read(label):
        return h["read"](folder, label)

    for label in h["ORDER"]:
        step(folder, label)
        if label == "apply":
            before = h["history"](home)
            key = read("plan")["plan"]["plan_id"]
            assert read("apply-exit")["code"] == 4
            assert read("apply")["run"]["failure"]["code"] == "SSH_TIMEOUT"
            sub = h["pending"](folder, read("plan"))
            assert sub["plan_digest"] == read("plan")["plan_digest"]
            verify_submit(read, sub, read("trace")["steps"], read("injected"))
            with pytest.raises(ValueError):
                h["identity"](home, dict(read("plan"), plan_digest="0" * 64), 1)
            step(folder, "apply", success=False)
            assert h["history"](home) == before
        if label == "repeat":
            assert read("repeat")["repeated"] and read("repeat-exit")["launches"] == 0
            assert read("repeat")["run"] == read("apply")["run"]
            assert h["history"](home) == before and len(list(folder.glob("*-in.json"))) == 2
        if label == "first":
            assert read("first-observed")["live"] is not late
            assert read("first")["run"]["execution"] == ("SUCCEEDED" if late else "RUNNING")
    assert read("second")["run"]["execution"] == "SUCCEEDED"
    assert h["history"](home, key) == read("pin")["history"]
    assert [read(f"{n}-in")["op"] for n in range(1, 11)] == [
        op for name in h["OPS"] for op in ("hello", name)
    ]
    assert len(ledger.runs(home)) == 2
    step(folder, "first", success=False)
    with ledger.transaction(home) as db:
        db.execute("UPDATE runs SET state=? WHERE plan<>?", (b"{}", key))
    assert h["history"](home, key) != read("pin")["history"]


def test_equal_ticks_and_invalid_evidence(trial):
    folder, h = trial

    def read(label):
        return h["read"](folder, label)

    step(folder, "plan")
    (folder / "constant-clock").touch()
    step(folder, "apply")
    sub = h["pending"](folder, read("plan"))
    steps, injected = read("trace")["steps"], read("injected")
    assert read("2-out")["end"] == injected["ns"] == 165562000000
    verify_submit(read, sub, steps, injected)

    returned, parsed, validated, loss = steps
    for invalid in (
        [loss, returned, parsed, validated],
        [returned, loss, parsed, validated],
        [returned, parsed, loss, validated],
        [returned, validated, parsed, loss],
        [["returned", 7, *returned[2:]], parsed, validated, loss],
        [returned, ["parsed", parsed[1], "0" * 64, parsed[3]], validated, loss],
        *[steps[:i] + steps[i + 1 :] for i in range(len(steps))],
    ):
        with pytest.raises(AssertionError):
            verify_submit(read, sub, invalid, injected)
    for change in (
        dict(request=codec.identifier()),
        dict(response="0" * 64),
        dict(prefix="0" * 64),
        dict(ref=dict(injected["ref"], run_id=codec.identifier())),
        dict(ref=dict(injected["ref"], attempt_id=codec.identifier())),
        dict(ref=dict(injected["ref"], submission_digest="0" * 64)),
    ):
        # Even a matching trace of the wrong injection must fail independent binding.
        wrong = dict(injected, **change)
        with pytest.raises(AssertionError):
            verify_submit(read, sub, [*steps[:-1], ["injected", private.digest(wrong)]], wrong)


@pytest.mark.parametrize(
    "fault, code",
    [
        ("transport-error", "RUNNER_UNAVAILABLE"),
        ("wrong-reply", "INVALID_MESSAGE"),
        ("wrong-acceptance", "CONFLICT"),
    ],
)
def test_no_injection_after_failure(trial, fault, code):
    folder, h = trial
    step(folder, "plan")
    (folder / fault).touch()
    step(folder, "apply", success=False)
    assert not (folder / "injected.json").exists()
    assert (folder / "2-in.json").exists()
    _, state, _ = h["identity"](folder.parent.parent, h["read"](folder, "plan"), 1)
    assert state["receipt"] is None and state["failure"]["code"] == code
    step(folder, "apply", success=False)
    step(folder, "repeat", success=False)
    assert len(list(folder.glob("*-in.json"))) == 2
