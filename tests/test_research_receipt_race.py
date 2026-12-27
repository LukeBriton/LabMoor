"""A concurrent receipt publication can invalidate one status observation."""

import inspect
import os
import shlex
import time

import pytest
from test_research_worker import Worker, linux, make_sub

from labmoor.private import Problem, decode, encode, write
from labmoor.research import deployment, evidence
from labmoor.research import protocol as wire
from labmoor.snapshot import policy


@pytest.mark.parametrize("when", ["before_open", "after_read"])
@pytest.mark.parametrize("append", [False, True], ids=["identical", "append"])
def test_atomic_replacement_during_stable_read(tmp_path, monkeypatch, when, append):
    """Use real files and the writer's os.replace, even for byte-identical snapshots."""
    path = tmp_path / "本地合成" / "receipt.json"
    old = dict(events=["accepted"])
    new = dict(events=["accepted", "supervisor"]) if append else old
    write(path, old)
    assert policy.stable(path, 262144) == encode(old)
    first = path.lstat()
    plain = policy.plain
    calls = 0

    def interleave(selected, *, directory=False):
        nonlocal calls
        if selected != path or directory:
            return plain(selected, directory=directory)
        calls += 1
        if calls == 2 and when == "after_read":
            write(path, new)
        actual = plain(selected)
        if calls == 1 and when == "before_open":
            write(path, new)
        return actual

    with monkeypatch.context() as hook:
        hook.setattr(policy, "plain", interleave)
        with pytest.raises(Problem, match="^INPUT_CHANGED$"):
            policy.stable(path, 262144)
    assert calls == (1 if append and when == "before_open" else 2)
    assert not os.path.samestat(first, path.lstat())
    assert policy.stable(path, 262144) == encode(new)


# One bounded script. Each actual entry contributes one byte, independent of RPC counts.
SOURCE = b"""import os, time
from pathlib import Path
folder = Path(os.environ["TMPDIR"])
with (folder / "visits").open("ab") as visits:
    visits.write(b"1")
deadline = time.monotonic() + 10
while not (folder / "release").exists():
    if time.monotonic() > deadline:
        raise TimeoutError
    time.sleep(0.01)
"""


def pause_reader():
    """Runs only in the local status reader, before its normal bootstrap."""
    import os
    import sys
    import time

    def profile(frame, event, arg):
        if (
            event != "call"
            or frame.f_code.co_name != "plain"
            or frame.f_globals.get("__name__") != "labmoor.snapshot.policy"
            or frame.f_back.f_code.co_name != "stable"
        ):
            return
        path = frame.f_locals["path"]
        prior = frame.f_back.f_locals
        if path.name != "receipt.json" or "actual" not in prior:
            return
        # stable() read the old file and closed it, but has yet to recheck the name.
        sys.setprofile(None)
        before = prior["before"]
        assert os.path.samestat(before, prior["actual"])
        assert len(prior["data"]) == before.st_size
        (path.parent / "tmp" / "release").touch(exist_ok=False)
        deadline = time.monotonic() + 4
        while os.path.samestat(before, path.lstat()):
            if time.monotonic() > deadline:
                raise TimeoutError
            time.sleep(0.01)

    sys.setprofile(profile)


def await_event(path, expected):
    """Fixture synchronization only. These bytes never substitute for a status reply."""
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        last = decode(path.read_bytes())["events"][-1]["kind"]
        if last in expected:
            return
        if last in {"rejected", "exited"}:
            break
        time.sleep(0.01)
    pytest.fail("worker did not reach the fixture barrier")


@linux
def test_one_frozen_33_status_rejected_then_same_attempt_reconciles(tmp_path, monkeypatch):
    worker = Worker(tmp_path, version="research-3.3")
    assert worker.runner == deployment.FROZEN["research-3.3"]
    worker.install()
    assert worker.rpc("hello", {})["version"] == "research-3.3"
    sub = make_sub(worker.target, SOURCE, seconds=20)
    sub["contract"]["inputs"].update(outputs=[], checkpoints=[])
    ref = wire.reference(sub)
    folder = tmp_path / worker.target["folder"] / sub["attempt"]
    path = folder / "receipt.json"
    release = folder / "tmp" / "release"
    calls = []
    pipe = worker.pipe

    def counted(packet):
        message = wire.parse(packet.split(b"\n", 1)[1], wire.REQUEST)
        calls.append(message)
        return pipe(packet)

    monkeypatch.setattr(worker, "pipe", counted)
    accepted = worker.submit(sub, SOURCE)
    try:
        prior = evidence.reconcile(sub, worker.node, None, accepted)
        assert prior["phase"] == "ACCEPTED"
        await_event(path, {"started"})
        running = worker.rpc("status", dict(ref=ref))
        prior = evidence.reconcile(sub, worker.node, prior, running)
        assert prior["execution"] == "RUNNING"
        before = path.lstat()
        assert not release.exists() and not (folder / "cancel").exists()

        # Add a scheduling barrier to just this local reader. No archive edits or
        # patched return values. Only the detached, original supervisor writes receipt.json.
        args = shlex.split(worker.cmd)
        assert args[:6] == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c"]
        args[-1] = inspect.getsource(pause_reader) + "\npause_reader()\n" + args[-1]
        with monkeypatch.context() as hook:
            hook.setattr(worker, "cmd", shlex.join(args))
            with pytest.raises(Problem, match="^RUNNER_INPUT_CHANGED$"):
                worker.rpc("status", dict(ref=ref))
        assert release.is_file() and not os.path.samestat(before, path.lstat())
        assert not (folder / "cancel").exists()
        result = worker.rpc("status", dict(ref=ref))
        terminal = evidence.reconcile(sub, worker.node, prior, result)
        assert terminal["execution"] == "SUCCEEDED" and terminal["code"] == 0
        assert result["events"][:-1] == running["events"]
        assert [event["kind"] for event in result["events"]] == [
            "accepted",
            "supervisor",
            "spawn",
            "ready",
            "started",
            "exited",
        ]
        assert [msg["op"] for msg in calls] == ["submit", "status", "status", "status"]
        assert len({msg["id"] for msg in calls}) == len(calls)
        assert all(msg["body"] == {"ref": ref} for msg in calls[1:])
        assert (folder / "tmp" / "visits").read_bytes() == b"1"
    finally:
        if release.parent.is_dir():
            release.touch(exist_ok=True)
            await_event(path, {"exited", "rejected"})
