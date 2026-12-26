"""Pull one classifier epoch at a time from a trusted, directly supervised interpreter."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, Full, Queue

from ..private import Problem, Record, decode, digest, encode, local_file, require

LIMIT = 4096
TIMEOUT = "EXECUTOR_TIMEOUT"
EXIT = "EXECUTOR_EXIT"
UNCONFIRMED = "EXECUTOR_UNCONFIRMED"
INVALID = "EXECUTOR_INVALID"
CHANGED = "INPUT_CHANGED"
SCHEMA = "local-classifier-pipe-1"
ENTRY = (
    "import os,sys;"
    "sys.path.append(os.environ.pop('LABMOOR_PACKAGE'));"
    "from labmoor.controller.executor import _child;"
    "sys.exit(_child())"
)
Pair = tuple[Record, Record]
Requests = Queue[tuple[bytes, bool] | None]
Responses = Queue[bytes | None]
Process = subprocess.Popen[bytes]


def _line(data: Record) -> bytes:
    line = encode(data) + b"\n"
    require(len(line) <= LIMIT, INVALID, 5)
    return line


def _record(line: bytes) -> Record:
    require(0 < len(line) <= LIMIT and line.endswith(b"\n"), INVALID, 5)
    data = decode(line, INVALID)
    require(_line(data) == line, INVALID, 5)
    return data


def _start(data: Record) -> int:
    from . import continuation, training

    require(
        data.keys() == {"format", "binding", "source", "runtime", "seed", "rate", "epochs", "frame"}
        and data["format"] == SCHEMA
        and type(data["binding"]) is str
        and len(data["binding"]) == 64
        and all(c in "0123456789abcdef" for c in data["binding"]),
        INVALID,
        5,
    )
    require(
        data["source"] == training.source() and data["runtime"] == continuation.runtime(),
        CHANGED,
        3,
    )
    seed, rate, epochs = data["seed"], data["rate"], data["epochs"]
    training.parameters(seed, rate, epochs)
    start = 0 if data["frame"] is None else training.verify(data["frame"], seed, rate)
    require(start < epochs, INVALID, 5)
    return start


def _child() -> int:
    """Entry point under -I -S. There is no control root or writable ledger in the protocol."""
    try:
        line = sys.stdin.buffer.readline(LIMIT + 1)
        if not line:
            return 0
        data = _record(line)
        from ..snapshot import policy

        # Check the fixed installed source before importing it. Ignore even a timestamp-
        # matching training.pyc without discarding caches for the standard library.
        path = Path(__file__).with_name("training.py")
        try:
            source = policy.hash_bytes(policy.stable(path, 128 * 1024))
        except (OSError, Problem):
            return 41
        require(data.get("source") == source, CHANGED, 3)
        sys.pycache_prefix = os.getcwd()
        from . import training

        sys.pycache_prefix = None
        start = _start(data)
        stamp = digest(data)
        rows = training.train(data["seed"], data["rate"], data["epochs"], checkpoint=data["frame"])
        for epoch in range(start + 1, data["epochs"] + 1):
            line = sys.stdin.buffer.readline(LIMIT + 1)
            if not line:
                return 0
            require(line == _line(dict(next=epoch)), INVALID, 5)
            point, checkpoint = next(rows)
            body = dict(pid=os.getpid(), stamp=stamp, point=point, checkpoint=checkpoint)
            sys.stdout.buffer.write(_line(body))
            sys.stdout.buffer.flush()
        return 0
    except Problem as exc:
        return 41 if exc.code == CHANGED else 42
    except (OSError, ValueError, ArithmeticError, StopIteration):
        return 43


def _prepare(item: Record, frame: Record | None) -> tuple[Record, int]:
    from . import analysis, continuation

    try:
        analysis._validate(item)
        require(item["state"] == "QUEUED" and (frame is not None) == ("continuation" in item))
        binding = digest([item[k] for k in ("project", "plan", "id", "run", "attempt")])
        data = dict(
            format=SCHEMA,
            binding=binding,
            source=item["source"],
            runtime=continuation.runtime(),
            seed=item["seed"],
            rate=item["rate"],
            epochs=item["epochs"],
            frame=frame,
        )
        start = _start(data)
        if frame is not None:
            lineage = item["continuation"]
            require(
                type(lineage) is dict
                and type(lineage["epoch"]) is int
                and lineage["epoch"] == start
                and lineage["checkpoint"] == digest(frame)
            )
        return _record(_line(data)), start
    except (KeyError, TypeError, ValueError, OSError, Problem, ArithmeticError):
        raise Problem(CHANGED, 3) from None


def _validate(raw: bytes, pid: int, stamp: str, item: Record, epoch: int) -> Pair:
    from . import analysis, training

    try:
        body = _record(raw)
        require(
            body.keys() == {"pid", "stamp", "point", "checkpoint"}
            and type(body["pid"]) is int
            and body["pid"] == pid
            and body["stamp"] == stamp
        )
        point, frame = body["point"], body["checkpoint"]
        analysis._validate(dict(item, state="RUNNING", epoch=epoch, metrics=point))
        require(all(type(point[key]) is float for key in (*analysis.MEASURES, "lr")))
        require(frame["source"] == item["source"])
        require(training.verify(frame, item["seed"], item["rate"]) == epoch)
        return point, frame
    except (KeyError, TypeError, ValueError, OSError, Problem, ArithmeticError):
        try:
            current = training.source()
        except (OSError, Problem):
            current = None
        if current == item["source"]:
            raise Problem(INVALID, 5) from None
        raise Problem(CHANGED, 3) from None


def _interpreter() -> str:
    # A Windows venv launcher spawns a second process. Own the actual interpreter instead.
    executable = sys.executable
    if sys.platform == "win32" and sys.prefix != sys.base_prefix:
        executable = getattr(sys, "_base_executable", "")
    require(type(executable) is str and executable, EXIT, 5)
    path = local_file(Path(executable))
    require(path.is_absolute() and path.is_file(), EXIT, 5)
    if sys.platform == "win32":
        require(path.resolve().parent == Path(sys.base_prefix).resolve(), EXIT, 5)
    return str(path)


def _spawn(directory: str) -> Process:
    package = local_file(Path(__file__).absolute()).resolve().parents[2]
    return subprocess.Popen(
        [_interpreter(), "-I", "-B", "-S", "-X", "utf8", "-c", ENTRY],
        cwd=directory,
        env={"LABMOOR_PACKAGE": str(package)},
        close_fds=True,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def _exchange(child: Process, requests: Requests, responses: Responses, deadline: float) -> None:
    """Keep blocking cross-platform pipe operations off the deadline-enforcing thread."""
    assert child.stdin and child.stdout
    try:
        while request := requests.get(timeout=max(0, deadline - time.monotonic())):
            payload, last = request
            child.stdin.write(payload)
            child.stdin.flush()
            line = child.stdout.readline(LIMIT + 1)
            if not line:
                responses.put_nowait(None)
                return
            if last and len(line) <= LIMIT and child.stdout.read(1):
                line = b""
            responses.put_nowait(line)
            if last:
                return
    except Empty:
        return
    except (OSError, ValueError):
        responses.put_nowait(None)
    finally:
        with suppress(OSError):
            child.stdin.close()
        with suppress(OSError):
            child.stdout.close()


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    require(remaining > 0, TIMEOUT, 5)
    return remaining


@dataclass
class _Channel:
    child: Process
    deadline: float
    # Allow one outstanding pull plus a stop signal, including during a timeout.
    requests: Requests = field(default_factory=lambda: Queue(2))
    responses: Responses = field(default_factory=lambda: Queue(1))
    thread: threading.Thread | None = None
    closed: bool = False

    def start(self) -> None:
        try:
            args = (self.child, self.requests, self.responses, self.deadline)
            self.thread = threading.Thread(target=_exchange, args=args, daemon=True)
            self.thread.start()
        except (OSError, RuntimeError):
            raise Problem(EXIT, 5) from None

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            _finish(self.child, self.thread, self.requests)
            require(
                self.child.returncode is not None
                and self.child.stdin
                and self.child.stdin.closed
                and self.child.stdout
                and self.child.stdout.closed,
                UNCONFIRMED,
                5,
            )
        except (OSError, ValueError, RuntimeError, Full, subprocess.SubprocessError):
            raise Problem(UNCONFIRMED, 5) from None


def _stream(
    channel: _Channel, item: Record, data: Record, start: int
) -> Generator[Pair, None, None]:
    child, deadline = channel.child, channel.deadline
    prefix = _line(data)
    stamp = digest(data)
    for epoch in range(start + 1, data["epochs"] + 1):
        last = epoch == data["epochs"]
        _remaining(deadline)
        channel.requests.put_nowait((prefix + _line(dict(next=epoch)), last))
        prefix = b""
        try:
            raw = channel.responses.get(timeout=_remaining(deadline))
            if raw is None or (last and 0 < len(raw) <= LIMIT):
                code = child.wait(timeout=_remaining(deadline))
                require(code != 41, CHANGED, 3)
                require(code != 42, INVALID, 5)
                require(raw is not None and code == 0, EXIT, 5)
        except (Empty, subprocess.TimeoutExpired):
            raise Problem(TIMEOUT, 5) from None
        except OSError:
            raise Problem(EXIT, 5) from None
        assert raw is not None
        pair = _validate(raw, child.pid, stamp, item, epoch)
        if last:
            channel.close()
        _remaining(deadline)
        yield pair


def _finish(child: Process, thread: threading.Thread | None, requests: Requests) -> None:
    requests.put_nowait(None)
    if not thread or thread.ident is None:
        assert child.stdin and child.stdout
        child.stdin.close()
        child.stdout.close()
    try:
        child.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=2)
    if thread and thread.ident is not None:
        thread.join(timeout=1)
        require(not thread.is_alive(), UNCONFIRMED, 5)


@contextmanager
def _process(deadline: float) -> Iterator[_Channel]:
    try:
        directory = tempfile.mkdtemp(prefix="lm-cpu-")
    except OSError:
        raise Problem(EXIT, 5) from None
    try:
        _remaining(deadline)
        try:
            child = _spawn(directory)
        except (OSError, ValueError, Problem, subprocess.SubprocessError):
            raise Problem(EXIT, 5) from None
        channel = _Channel(child, deadline)
        try:
            channel.start()
            yield channel
        finally:
            channel.close()
        require(child.returncode == 0, EXIT, 5)
    finally:
        # The trusted child writes nothing. Never recursively delete unexpected content.
        with suppress(OSError):
            os.rmdir(directory)


@contextmanager
def classifier(item: Record, frame: Record | None, *, timeout: float) -> Iterator[Iterator[Pair]]:
    """Publish the final epoch only after a clean EOF and a successful direct-child exit."""
    require(type(timeout) in (float, int) and 0 < timeout <= 120, INVALID, 5)
    deadline = time.monotonic() + timeout
    require(type(item) is dict, CHANGED, 3)
    snapshot = dict(item)
    data, start = _prepare(snapshot, frame)
    with _process(deadline) as channel:
        with closing(_stream(channel, snapshot, data, start)) as stream:
            yield stream
