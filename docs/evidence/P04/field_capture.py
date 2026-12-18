"""Bounded evidence for one already launched direct child. This module cannot dispatch."""

import hashlib
import subprocess
import time
from threading import Event, Thread


def collect(process, packet, launched_ns, timeout=20):
    streams = {}
    overflow = Event()
    sent = Event()
    problem = None

    def receive(pipe, key, cap):
        try:
            with pipe:
                data = pipe.read(cap + 1)
                streams[key] = data[:cap]
                if len(data) > cap:
                    overflow.set()
                    process.kill()
        except OSError:
            return

    def send():
        try:
            with process.stdin as pipe:
                if pipe.write(packet) != len(packet):
                    return
            sent.set()
        except OSError:
            return

    threads = [
        Thread(target=receive, args=(process.stdout, "out", 65536), daemon=True),
        Thread(target=receive, args=(process.stderr, "err", 8192), daemon=True),
        Thread(target=send, daemon=True),
    ]
    try:
        for thread in threads:
            thread.start()
        remaining = timeout - (time.monotonic_ns() - launched_ns) / 1e9
        process.wait(timeout=max(0, remaining))
        if time.monotonic_ns() - launched_ns > timeout * 10**9:
            problem = "TIMEOUT"
    except subprocess.TimeoutExpired:
        problem = "TIMEOUT"
    except BaseException:
        problem = "INTERRUPTED"
    finally:
        try:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            problem = "UNCONFIRMED_EXIT"
        for thread in threads:
            if thread.ident is not None:
                thread.join(1)
    if any(t.is_alive() for t in threads) or len(streams) != 2 or not sent.is_set():
        problem = problem or "INCOMPLETE"
    if overflow.is_set():
        problem = problem or "OVERFLOW"
    out, err = streams.get("out", b""), streams.get("err", b"")
    return (
        dict(
            elapsed_ns=time.monotonic_ns() - launched_ns,
            exit_code=process.returncode,
            problem=problem,
            overflow=overflow.is_set(),
            sent=sent.is_set(),
            both=len(streams) == 2,
            stdout_length=len(out),
            stderr_length=len(err),
            stdout_sha=hashlib.sha256(out).hexdigest(),
            stderr_sha=hashlib.sha256(err).hexdigest(),
            accepted_transport=problem is None and process.returncode == 0 and not err,
        ),
        out,
        err,
    )
