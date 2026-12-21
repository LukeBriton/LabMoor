"""Detached supervisor. Only the sole waiter may signal its verified direct child."""

from __future__ import annotations

import hashlib
import os
import selectors
import signal
import subprocess
import sys
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path
from typing import BinaryIO

from ..execution import codec, runtime
from ..private import Problem, Record, encode, require
from . import admission, evidence, physical, receipts
from . import protocol as wire
from .receipts import Receipt


def elapsed_clock() -> float:
    if hasattr(time, "CLOCK_BOOTTIME"):
        try:
            return float(getattr(time, "clock_gettime")(time.CLOCK_BOOTTIME))
        except OSError:
            pass
    return time.monotonic()


def environment(folder: Path, contract: Record, env: Record | None) -> dict[str, str]:
    cards = wire.cards(contract["gpu"])
    cpu = str(contract["inputs"]["cpu"])
    values = dict(
        PATH="/usr/bin:/bin",
        LC_ALL="C.UTF-8",
        LANG="C.UTF-8",
        HOME=str(folder / "home"),
        TMPDIR=str(folder / "tmp"),
        XDG_CACHE_HOME=str(folder / "home" / "cache"),
        LABMOOR_OUTPUT_DIR=str(folder / "output"),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_DATASETS_OFFLINE="1",
        WANDB_MODE="disabled",
        TOKENIZERS_PARALLELISM="false",
        CUDA_VISIBLE_DEVICES=",".join("GPU-" + card["uuid"][4:] for card in cards),
        OMP_NUM_THREADS=cpu,
        OPENBLAS_NUM_THREADS=cpu,
        MKL_NUM_THREADS=cpu,
        NUMEXPR_NUM_THREADS=cpu,
    )
    if env:
        prefix = env["prefix"]["physical"]
        values["PATH"] = prefix + "/bin:" + values["PATH"]
        values["CONDA_PREFIX"] = prefix
        if contract["env"]["libraries"]:
            values["LD_LIBRARY_PATH"] = prefix + "/lib"
    for ref in contract["references"]:
        values["LABMOOR_" + ref["kind"].upper() + "_" + ref["name"].upper()] = ref["path"]
    return values


def send_term(receipt: Receipt, claim: str, child: subprocess.Popen[bytes]) -> bool:
    """No process groups, scans, numeric PID input or escalation."""
    descriptor = None
    try:
        receipt.recheck()
        facts = evidence.replay(receipt.sub, receipt.events, receipt.node)
        me = os.getpid()
        if not (
            facts["reason"]
            and not facts["signal"]
            and receipt.claim == wire.h("claim", claim)
            and receipt.node["boot"] == runtime.boot()
            and facts["supervisor"] == runtime.process(me)
            and facts["child"]["pid"] == child.pid
            and child.poll() is None
            and runtime.matches(facts["child"], me)
        ):
            return False
        if sys.platform != "linux":
            return False
        try:
            descriptor = os.pidfd_open(child.pid)
        except OSError:
            # Local WSL1 tests lack pidfds. SIGCHLD is default and only this thread
            # reaps this child, so its PID cannot be recycled until wait/poll.
            if receipt.sub["contract"]["gpu"] or not runtime.matches(facts["child"], me):
                return False
            os.kill(child.pid, signal.SIGTERM)
        else:
            if not runtime.matches(facts["child"], me):
                return False
            signal.pidfd_send_signal(descriptor, signal.SIGTERM)
        return True
    except (OSError, Problem, IndexError, ValueError, AttributeError):
        return False
    finally:
        if descriptor is not None:
            os.close(descriptor)


class Output:
    def __init__(self, stack: ExitStack, receipt: Receipt):
        self.selector = stack.enter_context(selectors.DefaultSelector())
        self.truncated = {name: False for name in wire.LOGS}
        self.files: dict[str, BinaryIO] = {}
        self.limit = receipt.sub["contract"]["inputs"]["log_bytes"]
        self.failed = False
        self.pending = bytearray()
        self.sent = False
        self.started = False
        for name in wire.LOGS:
            self.files[name] = stack.enter_context((receipt.folder / name).open("xb"))
        runtime.sync(receipt.folder)

    def attach(self, stack: ExitStack, child: subprocess.Popen[bytes], channel: int) -> None:
        assert child.stdin and child.stdout and child.stderr
        stack.enter_context(child.stdin)
        self.selector.register(stack.enter_context(child.stdout), selectors.EVENT_READ, "stdout")
        self.selector.register(stack.enter_context(child.stderr), selectors.EVENT_READ, "stderr")
        self.selector.register(channel, selectors.EVENT_READ, "proof")

    def pump(self, timeout: float) -> bool:
        ready = self.selector.select(timeout)
        for key, _ in ready:
            name = key.data
            raw = os.read(key.fd, 65536)
            if not raw:
                self.selector.unregister(key.fd)
                continue
            if name == "proof":
                require(len(self.pending) + len(raw) <= 4096, "INVALID_STARTUP", 5)
                self.pending.extend(raw)
            elif not self.failed:
                out = self.files[name]
                try:
                    remaining = self.limit - out.tell()
                    if len(raw) > remaining:
                        self.truncated[name] = True
                    if remaining:
                        out.write(raw[:remaining])
                        out.flush()
                except OSError:
                    self.failed = True
        return bool(ready)

    def proof(self, receipt: Receipt, child: subprocess.Popen[bytes], can_start: bool) -> None:
        if b"\n" not in self.pending:
            return
        raw = bytes(self.pending)
        self.pending.clear()
        if not self.sent:
            if not can_start:
                return
            actual = wire.parse(raw, 4096)
            facts = evidence.replay(receipt.sub, receipt.events, receipt.node)
            require(
                facts["phase"] == "SPAWNED"
                and actual.get("pid") == child.pid
                and runtime.matches(facts["child"], os.getpid()),
                "INVALID_STARTUP",
                5,
            )
            receipt.append("ready", **actual)
            require(receipt.sub["expires"] > codec.now(), "APPROVAL_EXPIRED", 3)
            assert child.stdin
            child.stdin.write(b"G")
            child.stdin.flush()
            child.stdin.close()
            self.sent = True
        else:
            require(not self.started and raw == b"S\n", "INVALID_STARTUP", 5)
            receipt.append("started")
            self.started = True

    def finish(self) -> None:
        for _ in range(128):
            if not self.pump(0):
                break
        if self.selector.get_map():
            self.failed = True
        for output in self.files.values():
            try:
                os.fsync(output.fileno())
            except OSError:
                self.failed = True


def monitor(
    receipt: Receipt,
    claim: str,
    child: subprocess.Popen[bytes],
    output: Output,
    deadline: float | None,
) -> None:
    requested = False
    startup_error = False
    while child.poll() is None:
        output.pump(0.05)
        cancelled = not requested and receipt.pending()
        if cancelled or (not requested and deadline is not None and elapsed_clock() >= deadline):
            # Process any entry acknowledgement before the control event.
            if output.sent:
                output.proof(receipt, child, False)
            receipt.append("cancel_requested" if cancelled else "deadline")
            requested = True
            sent = send_term(receipt, claim, child)
            receipt.append("signal_sent" if sent else "signal_unverified")
        if not startup_error:
            try:
                output.proof(receipt, child, not requested)
            except (Problem, OSError, ValueError):
                startup_error = True
                if child.stdin:
                    child.stdin.close()
    output.finish()
    if output.sent and not output.started and not requested:
        output.proof(receipt, child, False)
    files = receipts.seal(receipt, output.truncated)
    receipt.append("exited", code=child.wait(), files=files, output_error=output.failed)


def supervise(receipt: Receipt, claim: str, program: str) -> None:
    require(
        sys.platform == "linux"
        and receipt.claim == wire.h("claim", claim)
        and receipt.node["boot"] == runtime.boot()
        and len(receipt.events) == 1,
        "IDENTITY_MISMATCH",
        5,
    )
    signal.signal(getattr(signal, "SIGCHLD"), signal.SIG_DFL)
    receipt.append("supervisor", **runtime.process(os.getpid()))
    contract = receipt.sub["contract"]
    spec = contract["inputs"]
    folder = receipt.folder
    with ExitStack() as stack:
        try:
            deadline = elapsed_clock() + spec["seconds"] if spec["seconds"] else None
            capacity, env = admission.check(receipt.target, contract)
            output = Output(stack, receipt)
            executable = env["executable"] if env else sys.executable
            identity = physical.identity(os.stat(executable))[:2]
            if env:
                require(identity == env["python"]["file"]["identity"][:2], "ENVIRONMENT_CHANGED", 3)
            config = dict(
                inputs=spec,
                executable=executable,
                gpu=len(wire.cards(contract["gpu"])),
                site=env["site"] if env else None,
                prefix=env["prefix"]["physical"] if env else None,
                python=env["version"] if env else None,
            )
            channel, send = os.pipe()
            stack.callback(os.close, channel)
            try:
                require(
                    receipt.sub["expires"] > codec.now()
                    and (deadline is None or elapsed_clock() < deadline),
                    "APPROVAL_EXPIRED",
                    3,
                )
                receipt.recheck()
                child = subprocess.Popen(
                    [executable, "-I", "-S", "-B", "-u", "-c", program, str(send)],
                    cwd=folder / "source",
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    pass_fds=(send,),
                    close_fds=True,
                    env=environment(folder, contract, env),
                    start_new_session=True,
                )
            finally:
                os.close(send)
        except (OSError, Problem, physical.Refused, ValueError) as exc:
            error = exc.code if isinstance(exc, (Problem, physical.Refused)) else "LAUNCH_FAILURE"
            receipt.append("rejected", code=error)
            return
        output.attach(stack, child, channel)
        try:
            identity_child = runtime.process(child.pid, parent=os.getpid(), running=False)
            receipt.append("spawn", child=identity_child, executable=identity, capacity=capacity)
            assert child.stdin
            child.stdin.write(encode(config) + b"\n")
            child.stdin.flush()
            monitor(receipt, claim, child, output, deadline)
        finally:
            if child.stdin:
                child.stdin.close()
            # Before the gate, EOF aborts startup. Never infer termination from pipe EOF.
            if child.poll() is None and not output.sent:
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass


def main() -> None:
    os.umask(0o077)
    attempt = sys.argv[1]
    codec.uuid(attempt)
    claim = sys.stdin.buffer.read(65).decode("ascii")
    require(len(claim) == 64, "IDENTITY_MISMATCH", 5)
    receipt = Receipt.load(Path.cwd() / attempt)
    with open(sys.argv[0], "rb") as archive:
        require(
            hashlib.file_digest(archive, "sha256").hexdigest() == receipt.target["runner"],
            "RUNNER_CHANGED",
            5,
        )
        with zipfile.ZipFile(archive) as bundle:
            program = bundle.read("entry.py").decode()
    supervise(receipt, claim, program)
