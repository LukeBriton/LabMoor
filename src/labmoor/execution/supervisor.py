"""One session, one direct child, one waiter. A cancellation marker never signals a PID."""

import os
import selectors
import signal
import subprocess
import sys
import time
from contextlib import ExitStack
from typing import BinaryIO

from ..private import Problem, Record, require
from .codec import command, environment, fingerprint
from .evidence import replay
from .runtime import Receipt, boot, matches, process, sync, verify


class Output:
    def __init__(self, stack: ExitStack, receipt: Receipt):
        self.receipt = receipt
        self.limit = receipt.sub["spec"]["output_bytes"]
        self.selector = stack.enter_context(selectors.DefaultSelector())
        self.files: dict[str, BinaryIO] = {}
        self.stats: Record = {}
        self.failed = False
        for name in ("stdout", "stderr"):
            self.files[name] = stack.enter_context((receipt.folder / name).open("xb"))
            self.stats[name + "_bytes"] = 0
            self.stats[name + "_truncated"] = False
        sync(receipt.folder)

    def register(self, stack: ExitStack, child: subprocess.Popen[bytes]) -> None:
        for name in ("stdout", "stderr"):
            pipe = getattr(child, name)
            stack.enter_context(pipe)
            self.selector.register(pipe, selectors.EVENT_READ, name)

    def drain(self, timeout: float) -> bool:
        if not self.selector.get_map():
            time.sleep(timeout)
            return False
        ready = self.selector.select(timeout)
        for key, _ in ready:
            block = os.read(key.fd, 65536)
            name = key.data
            if not block:
                self.selector.unregister(key.fd)
                continue
            size = name + "_bytes"
            keep = block[: self.limit - self.stats[size]]
            if len(keep) < len(block):
                self.stats[name + "_truncated"] = True
            if keep and not self.failed:
                try:
                    out = self.files[name]
                    out.write(keep)
                    out.flush()
                    self.stats[size] += len(keep)
                except OSError:
                    self.error()
        return bool(ready)

    def error(self) -> None:
        if not self.failed:
            self.failed = True
            self.receipt.append("output_error")

    def finish(self) -> None:
        # A descendant may hold a pipe open. Never wait for that process.
        for _ in range(128):
            if not self.drain(0):
                break
        if self.selector.get_map():
            self.error()
        for stream in self.files.values():
            try:
                os.fsync(stream.fileno())
            except OSError:
                self.error()


def deliver(receipt: Receipt, secret: str, child: subprocess.Popen[bytes], number: int) -> bool:
    receipt.append("signal_requested", signal=number)
    facts = replay(receipt.sub, receipt.events)
    try:
        disk = Receipt.load(receipt.folder)
        valid = (
            disk.events == receipt.events
            and disk.sub == receipt.sub
            and disk.claim == fingerprint("claim", secret)
            and facts["boot"] == boot()
            and facts["supervisor"] == process(os.getpid())
            and child.pid == facts["child"]["pid"]
            and child.poll() is None
            and matches(facts["child"], os.getpid())
        )
        if valid:
            # SIGCHLD is default and only this thread reaps this child. Its PID cannot
            # be recycled between the check and kill, even if it exits in that interval.
            os.kill(child.pid, number)
    except (OSError, Problem, IndexError, ValueError):
        valid = False
    if valid:
        receipt.append("signal_sent", signal=number)
    else:
        receipt.append("signal_unverified")
    return valid


def monitor(receipt: Receipt, secret: str, child: subprocess.Popen[bytes], output: Output) -> int:
    spec = receipt.sub["spec"]
    deadline = time.monotonic() + spec["seconds"]
    grace: float | None = None
    requested = False
    while child.poll() is None:
        output.drain(0.05)
        if child.poll() is not None:
            break
        if not requested and (time.monotonic() >= deadline or receipt.pending()):
            receipt.append("cancel_requested" if receipt.pending() else "deadline")
            requested = True
            if deliver(receipt, secret, child, 15) and spec["escalate"]:
                grace = time.monotonic() + spec["grace_seconds"]
        elif grace is not None and time.monotonic() >= grace:
            grace = None
            deliver(receipt, secret, child, 9)
    output.finish()
    return child.wait()


def supervise(receipt: Receipt, secret: str) -> None:
    if sys.platform != "linux":
        raise Problem("UNSUPPORTED_RUNTIME", 5)
    require(
        receipt.claim == fingerprint("claim", secret)
        and len(receipt.events) == 1
        and boot() == receipt.events[0]["payload"]["boot"],
        "IDENTITY_MISMATCH",
        5,
    )
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    receipt.append("supervisor", **process(os.getpid()))
    s = receipt.sub["spec"]
    with ExitStack() as stack:
        try:
            output = Output(stack, receipt)
            actual = verify(receipt.sub)
            require(actual == receipt.events[0]["payload"], "IDENTITY_MISMATCH", 5)
        except (OSError, Problem) as exc:
            receipt.append(
                "launch_error", reason=exc.code if isinstance(exc, Problem) else "PERSISTENCE"
            )
            return
        try:
            child = subprocess.Popen(
                command(s),
                cwd=s["cwd"],
                env=environment(s),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                close_fds=True,
                start_new_session=True,
            )
        except OSError:
            receipt.append("launch_error", reason="SPAWN")
            return
        try:
            output.register(stack, child)
            identity = process(child.pid, parent=os.getpid(), running=False)
            receipt.append("started", **identity)
            code = monitor(receipt, secret, child, output)
            receipt.append("exited", code=code, **output.stats)
        finally:
            # If persistence fails, never signal by guessed identity or block on a full pipe.
            if child.poll() is None:
                stack.close()
                child.wait()
