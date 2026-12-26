"""Real temporary interpreters for fixed training, bounded fault injection and EOF cleanup."""

from __future__ import annotations

import importlib.util
import os
import py_compile
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_controller_decisions import project, queue, write

from labmoor.controller import executor, identity, operations, store, training, worker
from labmoor.private import Problem, decode, digest, encode


def task(epochs=2):
    ids = {name: identity.new_id() for name in ("id", "plan", "project", "run", "attempt")}
    return dict(
        ids,
        seed=3,
        rate=17,
        epochs=epochs,
        epoch=0,
        metrics=None,
        state="QUEUED",
        source=training.source(),
    )


@pytest.fixture
def children(monkeypatch):
    observed = []
    original = executor._spawn

    def spawn(directory):
        child = original(directory)
        observed.append((child, Path(directory)))
        return child

    monkeypatch.setattr(executor, "_spawn", spawn)
    yield observed
    for child, cwd in observed:
        assert child.returncode is not None and child.stdin.closed and child.stdout.closed
        assert not cwd.exists()


def test_actual_claim_separate_interpreter_minimal_inputs_and_clean_final(
    tmp_path, monkeypatch, children
):
    home = tmp_path / "隔离控制器"
    root = store.initialize(home)
    with store.authority(root) as active:
        (item,) = queue(active, project(active), seeds=[3], rates=[17], epochs=3)
        assert worker.claim(active) == item
        expected = list(training.train(3, 17, 3))
        scratch = tmp_path / "临时 & 空格 '"
        scratch.mkdir()
        monkeypatch.setattr(executor.tempfile, "tempdir", str(scratch))
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.setenv("PYTHONPATH", str(home))
        monkeypatch.setenv("LABMOOR_START_ID", "synthetic-canary")
        monkeypatch.setenv("LABMOOR_PACKAGE", str(home))
        monkeypatch.setattr(training, "train", lambda *a, **kw: pytest.fail("in-process work"))
        original = subprocess.Popen

        def verified(argv, **options):
            assert argv[1:] == ["-I", "-B", "-S", "-X", "utf8", "-c", executor.ENTRY]
            assert Path(argv[0]).is_absolute()
            assert Path(options["cwd"]).parent == scratch
            assert not list(Path(options["cwd"]).iterdir())
            assert options["close_fds"] and options["stderr"] == subprocess.DEVNULL
            assert not options.get("shell")
            assert options["env"] == {
                "LABMOOR_PACKAGE": str(Path(training.__file__).resolve().parents[2])
            }
            return original(argv, **options)

        monkeypatch.setattr(subprocess, "Popen", verified)
        data, start = executor._prepare(dict(item, note="synthetic-canary"), None)
        assert start == 0 and len(executor._line(data)) < executor.LIMIT
        assert b"synthetic-canary" not in encode(data)
        assert all(
            item[name].encode() not in encode(data)
            for name in ("project", "plan", "id", "run", "attempt")
        )
        with executor.classifier(item, None, timeout=10) as stream:
            child, _ = children[0]
            assert child.pid != os.getpid()
            for expected_pair in expected:
                pair = next(stream)
                assert encode(pair) == encode(expected_pair)
                final = pair[0]["epoch"] == 3
                if final:
                    assert child.returncode == 0
                assert worker.persist(active, item, *pair) is not final
            assert list(stream) == []
        assert store.verify(active.db)
        assert not list(scratch.iterdir())
    assert store.offline(root)["counts"] == {"SUCCEEDED": 1}


def test_real_continuation_only_updates_missing_epochs_and_freezes_frame(monkeypatch, children):
    expected = list(training.train(3, 17, 6))
    frame = decode(encode(expected[2][1]))
    item = dict(task(6), continuation=dict(epoch=3, checkpoint=digest(frame)))
    # In the disposable child only, fail if a previously committed epoch is recomputed.
    observed = """
from labmoor.controller import training
original = training._update
visited = []
def observe(data, weights, seed, epoch, lr):
    visited.append(epoch)
    return original(data, weights, seed, epoch, lr)
training._update = observe
code = _child()
sys.exit(code if visited == [4,5,6] else 88)
"""
    monkeypatch.setattr(executor, "ENTRY", executor.ENTRY.replace("sys.exit(_child())", observed))
    with executor.classifier(item, frame, timeout=10) as stream:
        frame["weights"].clear()
        item["rate"] += 1
        assert encode(list(stream)) == encode(expected[3:])
    assert len(children) == 1


@pytest.mark.parametrize("abort", [False, True])
def test_early_stop_and_consumer_fault_close_input_before_return(abort, children):
    class ConsumerFailure(OSError):
        pass

    def partial():
        with executor.classifier(task(), None, timeout=10) as stream:
            point, _ = next(stream)
            assert point["epoch"] == 1
            child, _ = children[0]
            with pytest.raises(subprocess.TimeoutExpired):
                child.wait(timeout=0.1)
            if abort:
                raise ConsumerFailure

    if abort:
        with pytest.raises(ConsumerFailure):
            partial()
    else:
        partial()
    assert children[0][0].returncode == 0


def test_input_eof_produces_only_requested_epoch(tmp_path):
    data, _ = executor._prepare(task(4), None)
    with executor._spawn(str(tmp_path)) as child:
        out, _ = child.communicate(executor._line(data) + executor._line(dict(next=1)), timeout=10)
        assert child.returncode == 0
        assert executor._validate(out, child.pid, digest(data), task(4), 1) == next(
            training.train(3, 17, 4)
        )


def test_unconsumed_stream_closes_both_sides_and_cannot_be_reused(children):
    with executor.classifier(task(), None, timeout=10) as stream:
        pass
    assert list(stream) == []
    assert children[0][0].returncode == 0


def test_parent_rejects_local_source_drift_before_yield(monkeypatch, children):
    with (
        pytest.raises(Problem, match="INPUT_CHANGED"),
        executor.classifier(task(3), None, timeout=10) as stream,
    ):
        assert next(stream)[0]["epoch"] == 1
        monkeypatch.setattr(training, "source", lambda: "e" * 64)
        next(stream)
        pytest.fail("changed source produced a point")
    assert children[0][0].returncode == 0


@pytest.mark.parametrize(
    ("fault", "code"),
    [("runtime", 41), ("operator", 42), ("rate", 42), ("pull", 42), ("length", 42)],
)
def test_child_checks_its_own_fixed_shape_and_pull_order(tmp_path, fault, code):
    data, _ = executor._prepare(task(), None)
    if fault == "runtime":
        data["runtime"] = "f" * 64
    if fault == "operator":
        data["operator"] = "extra"
    if fault == "rate":
        data["rate"] = True
    ask = executor._line(dict(next=2 if fault == "pull" else 1))
    if fault == "length":
        ask = b"x" * (executor.LIMIT + 1)
    with executor._spawn(str(tmp_path)) as child:
        out, _ = child.communicate(executor._line(data) + ask, timeout=10)
        assert child.returncode == code and out == b""


def test_parent_abrupt_exit_closes_pipe_and_real_child_finishes(tmp_path):
    # The marker exists only in this test helper's private cwd. Do not look up or signal a PID.
    launcher = """
import os, sys
sys.path.append(os.environ.pop("PACKAGE"))
from labmoor.controller import executor
executor.ENTRY = executor.ENTRY.replace("sys.exit(_child())",
    "status=_child();open('done','w').write(str(status));sys.exit(status)")
proc = executor._spawn(os.getcwd())
proc.stdin.write(sys.stdin.buffer.read())
proc.stdin.flush()
assert executor._record(proc.stdout.readline(executor.LIMIT+1))["point"]["epoch"] == 1
os._exit(31)
"""
    data, _ = executor._prepare(task(5), None)
    parent = subprocess.run(
        [executor._interpreter(), "-I", "-B", "-S", "-X", "utf8", "-c", launcher],
        input=executor._line(data) + executor._line(dict(next=1)),
        env={"PACKAGE": str(Path(training.__file__).resolve().parents[2])},
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
    )
    assert parent.returncode == 31 and not parent.stdout
    done = tmp_path / "done"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if done.exists() and done.read_bytes() == b"0":
            break
        time.sleep(0.02)
    assert done.read_bytes() == b"0"


def test_installed_bytes_checked_before_import_and_stale_bytecode_ignored(tmp_path, monkeypatch):
    original = Path(training.__file__).resolve()
    library = tmp_path / "本地库 & 空格"
    shutil.copytree(
        original.parents[1], library / "labmoor", ignore=shutil.ignore_patterns("__pycache__")
    )
    source = library / "labmoor" / "controller" / "training.py"
    monkeypatch.setattr(executor, "__file__", str(source.with_name("executor.py")))
    dummy = tmp_path / "dummy.py"
    dummy.write_text("raise RuntimeError('stale-cache')", encoding="utf-8")
    py_compile.compile(
        str(dummy),
        cfile=importlib.util.cache_from_source(str(source)),
        doraise=True,
        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
    )
    with executor.classifier(task(), None, timeout=10) as stream:
        assert list(stream) == list(training.train(3, 17, 2))
    assert source.read_bytes() == original.read_bytes()
    source.rename(source.with_name("unavailable"))
    with (
        pytest.raises(Problem, match="INPUT_CHANGED"),
        executor.classifier(task(), None, timeout=10) as stream,
    ):
        next(stream)


@pytest.mark.parametrize(
    "fault", ["missing", "unreviewed", "wrong_digest", "wrong_checkpoint", "wrong_epoch", "limit"]
)
def test_reject_continuation_mismatch_before_launch(fault, children):
    frame = next(training.train(3, 17, 2))[1]
    lineage = dict(epoch=1, checkpoint=digest(frame))
    item = dict(task(), continuation=lineage)
    if fault == "missing":
        frame = None
    if fault == "unreviewed":
        del item["continuation"]
    if fault == "wrong_digest":
        lineage["checkpoint"] = "a" * 64
    if fault == "wrong_checkpoint":
        frame["weights"][0] += 0.1
        lineage["checkpoint"] = digest(frame)
    if fault == "wrong_epoch":
        lineage["epoch"] = True
    if fault == "limit":
        item["epochs"] = 1
    with (
        pytest.raises(Problem, match="INPUT_CHANGED"),
        executor.classifier(item, frame, timeout=10),
    ):
        pytest.fail("invalid frame yielded")
    assert not children


@pytest.mark.parametrize(
    "edit",
    [
        dict(source="0" * 64),
        dict(seed=False),
        dict(rate=True),
        dict(epochs=201),
        dict(id="local text"),
        dict(attempt=""),
        dict(state="RUNNING"),
    ],
)
def test_reject_changed_claim_before_launch(edit, children):
    with (
        pytest.raises(Problem, match="INPUT_CHANGED"),
        executor.classifier(dict(task(), **edit), None, timeout=10),
    ):
        pytest.fail("invalid claim yielded")
    assert not children


@pytest.mark.parametrize("limit", [True, 0, -1, 121, float("nan"), float("inf")])
def test_finite_positive_budget_only(limit, children):
    with (
        pytest.raises(Problem, match="EXECUTOR_INVALID"),
        executor.classifier(task(), None, timeout=limit),
    ):
        pytest.fail("invalid deadline yielded")
    assert not children


@pytest.fixture(scope="module")
def packet():
    point, checkpoint = next(training.train(3, 17, 1))
    return dict(pid=23, stamp="f" * 64, point=point, checkpoint=checkpoint)


@pytest.mark.parametrize(
    ("section", "edit"),
    [
        ("", dict(pid=24)),
        ("", dict(extra=1)),
        ("", dict(stamp="0" * 64)),
        ("point", dict(accuracy=1.01)),
        ("point", dict(samples=True)),
        ("point", dict(epoch=True)),
        ("point", dict(f1=1)),
        ("point", dict(uar=-1.0)),
        ("point", dict(loss=1e6)),
        ("point", dict(val_loss=-0.1)),
        ("point", dict(lr=0.018)),
        ("point", dict(lr=0.017, reason="unknown")),
        ("checkpoint", dict(weights=[0.0] * 4)),
        ("checkpoint", dict(weights=[100.0] * 5)),
        ("checkpoint", dict(epoch=2)),
        ("checkpoint", dict(epoch=True)),
        ("checkpoint", dict(seed=2)),
        ("checkpoint", dict(rate=18)),
        ("checkpoint", dict(source="2" * 64)),
        ("checkpoint", dict(format="unknown")),
        ("checkpoint", dict(note=0)),
        ("checkpoint", dict(digest="1" * 64)),
    ],
)
def test_parent_checks_typed_frames_even_with_recomputed_digest(packet, section, edit):
    body = decode(encode(packet))
    (body[section] if section else body).update(edit)
    if section == "checkpoint" and "digest" not in edit:
        frame = body["checkpoint"]
        del frame["digest"]
        frame["digest"] = digest(frame)
    with pytest.raises(Problem, match="EXECUTOR_INVALID"):
        executor._validate(executor._line(body), 23, packet["stamp"], task(1), 1)


@pytest.mark.parametrize(
    "line",
    [
        b'{"pid":1,"pid":2}\n',
        b'{"point":NaN}\n',
        b'{"point":1e999}\n',
        b"{} {}\n",
        b"{}",
        b"\xff\n",
        b"[" * 1800 + b"]" * 1800 + b"\n",
        b"X" * executor.LIMIT + b"\n",
    ],
)
def test_reject_noncanonical_or_unbounded_wire(line):
    with pytest.raises(Problem, match="EXECUTOR_INVALID"):
        executor._validate(line, 23, "f" * 64, task(1), 1)


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        ("import sys;sys.exit(0)", "EXECUTOR_EXIT"),
        ("import sys;sys.exit(7)", "EXECUTOR_EXIT"),
        ("import sys;sys.stderr.write('private-canary');sys.exit(3)", "EXECUTOR_EXIT"),
        ("import sys;sys.stdout.buffer.write(b'X'*50000)", "EXECUTOR_INVALID"),
        ("import sys;sys.stdout.write('partial')", "EXECUTOR_INVALID"),
        (executor.ENTRY.replace("sys.exit(_child())", "_child();sys.exit(9)"), "EXECUTOR_EXIT"),
        (
            executor.ENTRY.replace("sys.exit(_child())", "_child();print('extra')"),
            "EXECUTOR_INVALID",
        ),
    ],
)
def test_partial_extra_or_crash_never_publishes_final(monkeypatch, children, entry, reason, capfd):
    monkeypatch.setattr(executor, "ENTRY", entry)
    with pytest.raises(Problem) as caught, executor.classifier(task(1), None, timeout=10) as stream:
        next(stream)
        pytest.fail("invalid result reached caller")
    assert caught.value.code == reason and caught.value.status == 5
    assert len(children) == 1 and "private-canary" not in str(capfd.readouterr())


def test_blocked_child_is_reaped_on_deadline(monkeypatch, children):
    monkeypatch.setattr(executor, "ENTRY", "import time;time.sleep(30)")
    start = time.monotonic()
    with (
        pytest.raises(Problem, match="EXECUTOR_TIMEOUT"),
        executor.classifier(task(), None, timeout=0.4) as stream,
    ):
        next(stream)
    assert len(children) == 1 and children[0][0].returncode != 0
    assert time.monotonic() - start < 8


def test_startup_failures_are_bounded_and_sanitized(monkeypatch, children):
    def refuse(*_):
        raise OSError("private-canary")

    monkeypatch.setattr(executor, "_interpreter", refuse)
    with pytest.raises(Problem) as error, executor.classifier(task(), None, timeout=10):
        pytest.fail("unavailable interpreter yielded")
    assert str(error.value) == "EXECUTOR_EXIT" and not children


def test_thread_start_failure_reaps_an_already_spawned_child(monkeypatch, children):
    def refuse(_):
        raise RuntimeError("private-canary")

    monkeypatch.setattr(executor.threading.Thread, "start", refuse)
    with (
        pytest.raises(Problem, match="EXECUTOR_EXIT"),
        executor.classifier(task(), None, timeout=10),
    ):
        pytest.fail("no reader thread")
    assert len(children) == 1


@pytest.mark.parametrize("fault", ["lost_wait", "lost_kill", "reader_live", "cancel_wait"])
def test_unverified_cleanup_supersedes_success_or_cancellation(monkeypatch, children, fault):
    # Inject a loss of exit evidence only *after* observing the real process end.
    original = executor._finish

    def lose_evidence(child, thread, requests):
        wait = child.wait

        def uncertain_wait(*, timeout):
            assert wait(timeout=5) == 0
            if fault == "lost_kill":
                raise subprocess.TimeoutExpired("simulated", timeout)
            raise OSError("private-canary")

        def uncertain_kill():
            assert child.returncode == 0
            raise PermissionError("private-canary")

        if fault == "reader_live":
            monkeypatch.setattr(thread, "is_alive", lambda: True)
        else:
            monkeypatch.setattr(child, "wait", uncertain_wait)
            monkeypatch.setattr(child, "kill", uncertain_kill)
        original(child, thread, requests)

    monkeypatch.setattr(executor, "_finish", lose_evidence)
    with pytest.raises(Problem) as error, executor.classifier(task(), None, timeout=10) as stream:
        assert next(stream)[0]["epoch"] == 1
        if fault != "cancel_wait":
            next(stream)
            pytest.fail("unconfirmed exit reached final publication")
    assert error.value.code == "EXECUTOR_UNCONFIRMED" and error.value.status == 5
    assert len(children) == 1 and children[0][0].returncode == 0


def test_no_path_or_windows_launcher_fallback(monkeypatch):
    assert Path(executor._interpreter()).is_absolute()
    monkeypatch.setattr(sys, "executable", "python")
    monkeypatch.setattr(sys, "_base_executable", "", raising=False)
    with pytest.raises(Problem, match="EXECUTOR_EXIT"):
        executor._interpreter()


def cancel_on_second(monkeypatch, children):
    observed = []
    original = worker.persist

    def request(service, item, point, frame):
        if point["epoch"] != 2:
            return original(service, item, point, frame)
        response = write(service, "cancel", task=item["id"])
        accepted = original(service, item, point, frame)
        state = operations.handle(service, "task", dict(task=item["id"]))["task"]
        observed.append(
            (
                response["task"]["state"],
                accepted,
                children[0][0].poll(),
                state["state"],
                state["epoch"],
            )
        )
        return accepted

    monkeypatch.setattr(worker, "persist", request)
    return observed


def test_worker_acknowledges_mid_attempt_cancel_only_after_clean_child_exit(
    tmp_path, monkeypatch, children
):
    root = store.initialize(tmp_path / "取消")
    pending = cancel_on_second(monkeypatch, children)
    terminal = []
    original = worker.transition

    def observe(db, item, state, reason=None):
        if state == "CANCELLED":
            child, directory = children[0]
            terminal.append((child.returncode, child.stdout.closed, directory.exists()))
        original(db, item, state, reason)

    monkeypatch.setattr(worker, "transition", observe)
    with store.authority(root) as active:
        (row,) = queue(active, project(active), epochs=4)
        worker.execute(active, worker.claim(active))
        assert pending == [("CANCEL_REQUESTED", False, None, "CANCEL_REQUESTED", 1)]
        assert terminal == [(0, True, False)]
        result = operations.handle(active, "task", dict(task=row["id"]))
        assert result["task"]["state"] == "CANCELLED"
        assert result["task"]["reason"] == "CANCELLED_BY_OPERATOR"
        assert result["points"] == [next(training.train(2, 80, 4))[0]]
        assert not active.failed.is_set()
    assert store.offline(root)["counts"] == {"CANCELLED": 1}


@pytest.mark.parametrize("cancel", [False, True])
def test_worker_lost_exit_proof_stops_writer_then_reopens_as_interrupted(
    tmp_path, monkeypatch, children, cancel
):
    root = store.initialize(tmp_path / "保留现场")
    state = "CANCEL_REQUESTED" if cancel else "RUNNING"
    pending = cancel_on_second(monkeypatch, children) if cancel else []
    original = executor._finish
    lost = []

    def lose_exit_status(child, thread, requests):
        original(child, thread, requests)
        lost.append(child.returncode)
        raise OSError("simulated missing exit proof")

    monkeypatch.setattr(executor, "_finish", lose_exit_status)
    with store.authority(root) as active:
        (row,) = queue(active, project(active), epochs=4 if cancel else 2)
        with worker.running(active):
            assert active.failed.wait(timeout=15)
        assert lost == [0] and active.stopping.is_set()
        if cancel:
            assert pending == [("CANCEL_REQUESTED", False, None, "CANCEL_REQUESTED", 1)]
        result = operations.handle(active, "task", dict(task=row["id"]))
        assert result["task"]["state"] == state and result["task"]["reason"] is None
        assert result["task"]["epoch"] == len(result["points"]) == 1
    offline = store.offline(root)
    assert offline["service"] == "UNCONFIRMED" and offline["counts"] == {state: 1}
    with store.authority(root) as recovered:
        assert worker.claim(recovered) is None
        after = operations.handle(recovered, "task", dict(task=row["id"]))
        assert after["task"]["attempt"] == row["attempt"]
        assert after["task"]["state"] == "INTERRUPTED"
        assert after["task"]["reason"] == "SERVICE_INTERRUPTED"
        assert after["points"] == result["points"] and after["checkpoint"] == result["checkpoint"]
    assert len(children) == 1 and store.offline(root)["counts"] == {"INTERRUPTED": 1}


@pytest.mark.parametrize(
    ("entry", "reason", "completed"),
    [
        ("import time;time.sleep(30)", "EXECUTOR_TIMEOUT", 0),
        ("print('malformed')", "EXECUTOR_INVALID", 0),
        (executor.ENTRY.replace("sys.exit(_child())", "_child();sys.exit(9)"), "EXECUTOR_EXIT", 1),
        ("import sys;sys.exit(41)", "INPUT_CHANGED", 0),
    ],
)
def test_worker_records_only_confirmed_failures_and_valid_prefix(
    tmp_path, monkeypatch, children, entry, reason, completed
):
    root = store.initialize(tmp_path / "失败")
    monkeypatch.setattr(executor, "ENTRY", entry)
    monkeypatch.setattr(worker, "TIME_LIMIT", 0.5 if reason == "EXECUTOR_TIMEOUT" else 10)
    with store.authority(root) as active:
        (row,) = queue(active, project(active))
        worker.execute(active, worker.claim(active))
        result = operations.handle(active, "task", dict(task=row["id"]))
        assert result["task"]["state"] == "FAILED" and result["task"]["reason"] == reason
        assert result["task"]["epoch"] == len(result["points"]) == completed
        assert children[0][0].returncode is not None
        assert not active.failed.is_set() and worker.claim(active) is None
    assert store.offline(root)["counts"] == {"FAILED": 1}
