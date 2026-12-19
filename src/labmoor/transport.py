"""Isolated system client arguments, bounded pipes and the fixed P01 probe."""

import base64
import os
import shlex
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from typing import BinaryIO
from uuid import uuid4

from .inventory import Host, local_path
from .private import Problem, Record, digest, encode, local_file, require
from .snapshot import policy

# Short probes use fixed liveness settings regardless of imported defaults.
KEEPALIVE_POLICY = ("TCPKeepAlive=yes", "ServerAliveInterval=0", "ServerAliveCountMax=3")
RESEARCH_IN = 12 * 1024**2
RESEARCH_OUT = 3 * 1024**2
OBJECT_OUT = 32 * 1024**2 + 4096
POLICY = (
    *KEEPALIVE_POLICY,
    "BatchMode=yes",
    "StrictHostKeyChecking=yes",
    "UpdateHostKeys=no",
    "GlobalKnownHostsFile=none",
    "VerifyHostKeyDNS=no",
    "CheckHostIP=no",
    "ForwardAgent=no",
    "ForwardX11=no",
    "ClearAllForwardings=yes",
    "Tunnel=no",
    "ControlMaster=no",
    "ControlPath=none",
    "ControlPersist=no",
    "PermitLocalCommand=no",
    "ProxyCommand=none",
    "CanonicalizeHostname=no",
    "IdentityAgent=none",
    "AddKeysToAgent=no",
    "IdentitiesOnly=yes",
    "PreferredAuthentications=publickey",
    "PasswordAuthentication=no",
    "KbdInteractiveAuthentication=no",
    "ConnectionAttempts=1",
    "ConnectTimeout=5",
    "RequestTTY=no",
)


class TransportFailure(Problem):
    """Hints are transient. The exit category alone controls quarantine."""

    def __init__(self, code: str, status: int, hint: str):
        super().__init__(code, status)
        self.hint = hint


def ssh_hint(stderr: bytes) -> str:
    # Only fixed categories leave the transport. Conflicting clues are inconclusive.
    sample = stderr[:8192].lower()
    signals = {
        "HOST_KEY": (
            b"host key verification failed",
            b"remote host identification has changed",
            b"host key is known for",
            b"host key has changed",
        ),
        "PUBLIC_KEY": (
            b"permission denied (publickey",
            b"no more authentication methods",
            b"sign_and_send_pubkey:",
            b"no such identity:",
        ),
        "PRE_BANNER_CLOSE": (
            b"kex_exchange_identification: connection closed",
            b"kex_exchange_identification: read: connection reset",
            b"ssh_exchange_identification: connection closed",
        ),
        "HANDSHAKE": (
            b"no matching key exchange",
            b"unable to negotiate with",
            b"no matching host key type",
            b"no matching cipher",
            b"protocol mismatch",
            b"key exchange failed",
            b"invalid ssh identification",
        ),
        "NETWORK_TCP": (
            b"connection refused",
            b"connection timed out",
            b"no route to host",
            b"could not resolve hostname",
            b"network is unreachable",
        ),
    }
    matches = [name for name, phrases in signals.items() if any(p in sample for p in phrases)]
    return matches[0] if len(matches) == 1 else "UNKNOWN"


def client() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("SystemRoot", ""))
        require(base.is_absolute(), "SSH_UNAVAILABLE", 4)
        return base / "System32" / "OpenSSH" / "ssh.exe"
    return Path("/usr/bin/ssh")


def client_args(host: Host, *, loopback_port: int | None = None) -> list[str]:
    address, port = host.address, host.port
    identity: tuple[str, ...] = ()
    if loopback_port is not None:
        require(type(loopback_port) is int and 1024 <= loopback_port <= 65535, "INVALID_PORT")
        # Use the approved destination's known_hosts lookup key, never the listener.
        alias = address.lower() if port == 22 else f"[{address.lower()}]:{port}"
        identity = (f"HostKeyAlias={alias}",)
        address, port = "127.0.0.1", loopback_port
    opts = (
        *identity,
        *POLICY,
        f'UserKnownHostsFile="{local_path(host.known_hosts).as_posix()}"',
        f'IdentityFile="{local_path(host.identity_file).as_posix()}"',
    )
    return [
        str(client()),
        "-F",
        "none",
        "-T",
        *[x for opt in opts for x in ("-o", opt)],
        "-p",
        str(port),
        "-l",
        host.user,
        address,
    ]


def invocation(host: Host, *, loopback_port: int | None = None) -> list[str]:
    program = Path(__file__).with_name("_probe.py").read_text(encoding="utf-8")
    # OpenSSH uses a server-side login shell even with a local argument vector.
    command = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(program)
    return [*client_args(host, loopback_port=loopback_port), command]


@dataclass(frozen=True)
class Capture:
    """Transport facts only. Missing bytes are distinct from an empty stream."""

    stdout: bytes | None = field(repr=False)
    stderr: bytes | None = field(repr=False)
    returncode: int | None
    outcome: str
    stdout_overflow: bool = False
    stderr_overflow: bool = False
    sent: bool = False

    def checked(self, *, quiet: bool = True) -> bytes:
        if self.outcome == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED":
            raise TransportFailure(self.outcome, 3, ssh_hint(self.stderr or b""))
        if self.outcome == "PROBE_UNAVAILABLE":
            raise TransportFailure(self.outcome, 4, "REMOTE_COMMAND")
        if self.outcome != "OK" and (quiet or self.outcome != "UNEXPECTED_STDERR"):
            status = 4 if self.outcome in ("SSH_TIMEOUT", "SSH_UNAVAILABLE") else 5
            raise Problem(self.outcome, status)
        require(
            self.returncode == 0
            and self.stdout is not None
            and self.stderr is not None
            and self.sent
            and not self.stdout_overflow
            and not self.stderr_overflow,
            "INCOMPLETE_RESPONSE",
            5,
        )
        require(not quiet or not self.stderr, "UNEXPECTED_STDERR", 5)
        assert self.stdout is not None
        return self.stdout


def capture(
    argv: list[str], payload: bytes, timeout: float = 20, *, request_limit: int = 4096
) -> Capture:
    return _run(argv, payload, timeout, request_limit=request_limit)[1]


def _run(
    argv: list[str],
    payload: bytes,
    timeout: float,
    *,
    request_limit: int,
    bulk: bool = False,
    object_limit: int = 0,
) -> tuple[subprocess.Popen[bytes] | None, Capture]:
    require(len(payload) <= request_limit <= (RESEARCH_IN if bulk else 65536), "REQUEST_LIMIT")
    require(type(object_limit) is int and 0 <= object_limit <= OBJECT_OUT, "OUTPUT_LIMIT")
    reply_limit = object_limit or (RESEARCH_OUT if bulk else 65536)
    keys = ("SystemRoot", "WINDIR", "ProgramData") if os.name == "nt" else ()
    env = {k: os.environ[k] for k in keys if k in os.environ}
    # Windows OpenSSH can exit 255 before parsing even -V without this system path.
    if os.name == "nt" and not env.get("ProgramData"):
        return None, Capture(None, None, None, "SSH_UNAVAILABLE")
    env.update(LC_ALL="C", SSH_ASKPASS_REQUIRE="never")
    try:
        proc = subprocess.Popen(
            argv,
            env=env,
            shell=False,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError:
        return None, Capture(None, None, None, "SSH_UNAVAILABLE")

    output: dict[str, bytes] = {}
    sent = Event()

    def drain(stream: BinaryIO, name: str, limit: int) -> None:
        try:
            with stream:
                raw = stream.read(limit + 1)
                output[name] = raw
                if len(raw) > limit:
                    proc.kill()
        except OSError:
            return

    def send(stream: BinaryIO) -> None:
        try:
            with stream:
                written = stream.write(payload)
            if written == len(payload):
                sent.set()
        except OSError:
            return

    assert proc.stdin and proc.stdout and proc.stderr
    threads = [
        Thread(target=drain, args=(stream, name, size), daemon=True)
        for stream, name, size in ((proc.stdout, "out", reply_limit), (proc.stderr, "err", 8192))
    ]
    threads.append(Thread(target=send, args=(proc.stdin,), daemon=True))
    fault = ""
    try:
        for t in threads:
            t.start()
        proc.wait(timeout)
    except subprocess.TimeoutExpired:
        fault = "SSH_TIMEOUT"
    except (OSError, RuntimeError):
        fault = "INCOMPLETE_RESPONSE"
    finally:
        # Also reap our own client if the controller is interrupted.
        if proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                fault = "SSH_CLEANUP_UNCONFIRMED"
        for t in threads:
            if t.ident is not None:
                t.join(1)

    out, err = output.get("out"), output.get("err")
    out_limit = len(out or b"") > reply_limit
    err_limit = len(err or b"") > 8192
    if fault:
        outcome = fault
    elif out_limit or err_limit:
        outcome = "OUTPUT_LIMIT"
    elif out is None or err is None or any(t.is_alive() for t in threads):
        outcome = "INCOMPLETE_RESPONSE"
    elif proc.returncode == 255:
        outcome = "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
    elif proc.returncode != 0:
        outcome = "PROBE_UNAVAILABLE"
    elif not sent.is_set():
        outcome = "INCOMPLETE_RESPONSE"
    else:
        outcome = "UNEXPECTED_STDERR" if err else "OK"
    return proc, Capture(
        out[:reply_limit] if out is not None else None,
        err[:8192] if err is not None else None,
        proc.returncode,
        outcome,
        out_limit,
        err_limit,
        sent.is_set(),
    )


@dataclass
class _Journal:
    folder: Path
    context: Record
    used: bool = False


# Scope the existing byte API to one approved call, including nested controller helpers.
_journal: ContextVar[_Journal | None] = ContextVar("ssh_journal", default=None)


@contextmanager
def recording(home: Path, context: Record) -> Iterator[None]:
    require(_journal.get() is None, "TRANSPORT_CONFLICT", 5)
    folder = policy.folder(local_file(home).absolute(), "transport")
    token = _journal.set(_Journal(folder, context.copy()))
    try:
        yield
    finally:
        _journal.reset(token)


def _save(
    journal: _Journal,
    argv: list[str],
    payload: bytes,
    started: str,
    elapsed: int,
    result: Capture,
    pid: int | None,
) -> None:
    selected = journal.context.get("protocol") == "object-1"
    folder = policy.folder(journal.folder, "objects") if selected else journal.folder
    key = digest(journal.context) if selected else str(uuid4())

    def stream(raw: bytes | None, overflow: bool, sidecar: bool = False) -> Record | None:
        if raw is None:
            return None
        row: Record = dict(bytes=len(raw), sha256=policy.hash_bytes(raw), overflow=overflow)
        if sidecar:
            name = key + ".bin"
            policy.publish(folder / name, raw)
            require(policy.stable(folder / name, len(raw)) == raw, "TRANSPORT_EVIDENCE", 5)
            row["body"] = name
        else:
            row["base64"] = base64.b64encode(raw).decode("ascii")
        return row

    data = encode(
        dict(
            version=2 if selected else 1,
            context=journal.context,
            started_at=started,
            duration_ms=elapsed,
            argv_sha256=digest(argv),
            command_bytes=len(argv[-1].encode()),
            command_sha256=policy.hash_bytes(argv[-1].encode()),
            stdin_bytes=len(payload),
            stdin_sha256=policy.hash_bytes(payload),
            stdin_complete=result.sent,
            launched=pid is not None,
            client_pid=pid,
            exit_status=result.returncode,
            outcome=result.outcome,
            stdout=stream(result.stdout, result.stdout_overflow, selected),
            stderr=stream(result.stderr, result.stderr_overflow),
        )
    )
    path = folder / (key + ".json")
    policy.publish(path, data)
    require(policy.stable(path, len(data)) == data, "TRANSPORT_EVIDENCE", 5)


def bounded(
    argv: list[str],
    payload: bytes,
    timeout: float = 20,
    *,
    request_limit: int = 4096,
    bulk: bool = False,
    object_limit: int = 0,
) -> bytes:
    journal = _journal.get()
    if object_limit or (journal and journal.context.get("protocol") == "object-1"):
        require(
            journal
            and not bulk
            and journal.context.get("operation") == "read"
            and journal.context.get("protocol") == "object-1"
            and journal.context.get("authorization") == "download"
            and journal.context.get("response_limit") == object_limit
            and type(object_limit) is int
            and 0 < object_limit <= OBJECT_OUT,
            "RESEARCH_EVIDENCE_REQUIRED",
            3,
        )
    if bulk:
        require(
            journal and journal.context.get("operation") in ("install", "submit", "read"),
            "RESEARCH_EVIDENCE_REQUIRED",
            3,
        )
    if journal:
        require(not journal.used, "TRANSPORT_CONFLICT", 5)
        journal.used = True
    started = datetime.now(UTC).isoformat()
    start = time.monotonic_ns()
    # Retain the actual child for the original Gate E/F process audit.
    if object_limit:
        proc, result = _run(
            argv, payload, timeout, request_limit=request_limit, object_limit=object_limit
        )
    elif bulk:
        proc, result = _run(argv, payload, timeout, request_limit=request_limit, bulk=True)
    else:
        proc, result = _run(argv, payload, timeout, request_limit=request_limit)
    if journal:
        try:
            _save(
                journal,
                argv,
                payload,
                started,
                (time.monotonic_ns() - start) // 1_000_000,
                result,
                proc.pid if proc is not None else None,
            )
        except (OSError, Problem) as exc:
            # A local recording failure must not suppress the caller's trust quarantine.
            if result.returncode == 255:
                raise TransportFailure("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3, "UNKNOWN") from exc
            raise Problem("TRANSPORT_EVIDENCE", 5) from exc
    return result.checked(quiet=journal is not None)


def inspect_host(host: Host, scope: Record) -> bytes:
    if _journal.get() is not None:
        require(scope == dict(system=True, gpu=False, envs=[]), "SYSTEM_ONLY", 3)
    require(client().is_file(), "SSH_UNAVAILABLE", 4)
    require(local_path(host.identity_file).is_file(), "CREDENTIAL_UNAVAILABLE", 3)
    return bounded(invocation(host), encode(scope))
