"""Isolated system client arguments, bounded pipes and the fixed P01 probe."""

import os
import shlex
import subprocess
from pathlib import Path
from threading import Event, Thread
from typing import BinaryIO

from .inventory import Host, local_path
from .private import Problem, Record, encode, require

# Short probes use fixed liveness settings regardless of imported defaults.
KEEPALIVE_POLICY = ("TCPKeepAlive=yes", "ServerAliveInterval=0", "ServerAliveCountMax=3")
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


def bounded(
    argv: list[str], payload: bytes, timeout: float = 20, *, request_limit: int = 4096
) -> bytes:
    require(len(payload) <= request_limit <= 65536, "REQUEST_LIMIT")
    # Windows OpenSSH needs ProgramData even with -F none.
    keys = ("SystemRoot", "WINDIR", "ProgramData") if os.name == "nt" else ()
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.update(LC_ALL="C", SSH_ASKPASS_REQUIRE="never")
    overflow = Event()
    output: dict[str, bytes] = {}
    try:
        proc = subprocess.Popen(
            argv,
            env=env,
            shell=False,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise Problem("SSH_UNAVAILABLE", 4) from exc

    def drain(stream: BinaryIO, name: str, limit: int) -> None:
        try:
            with stream:
                raw = stream.read(limit + 1)
                if len(raw) > limit:
                    overflow.set()
                    proc.kill()
                output[name] = raw
        except OSError:
            # An absent stream is reported as an incomplete response by the caller.
            return

    def send(stream: BinaryIO) -> None:
        try:
            with stream:
                stream.write(payload)
        except OSError:
            # A rejected connection can close the pipe before the request is sent.
            return

    assert proc.stdin and proc.stdout and proc.stderr
    readers = [
        Thread(target=drain, args=(stream, name, size), daemon=True)
        for stream, name, size in ((proc.stdout, "out", 65536), (proc.stderr, "err", 8192))
    ]
    readers.append(Thread(target=send, args=(proc.stdin,), daemon=True))
    try:
        for t in readers:
            t.start()
        proc.wait(timeout)
    except subprocess.TimeoutExpired as exc:
        raise Problem("SSH_TIMEOUT", 4) from exc
    finally:
        # Includes interruption while the owned SSH child is still waiting for input.
        if proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                raise Problem("SSH_CLEANUP_UNCONFIRMED", 5) from None
        for t in readers:
            if t.ident is not None:
                t.join(1)
    require(not overflow.is_set(), "OUTPUT_LIMIT", 5)
    require(len(output) == 2, "INCOMPLETE_RESPONSE", 5)
    if proc.returncode == 255:
        # Never infer successful authentication or retry from translated stderr.
        raise TransportFailure("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3, ssh_hint(output["err"]))
    if proc.returncode != 0:
        raise TransportFailure("PROBE_UNAVAILABLE", 4, "REMOTE_COMMAND")
    return output["out"]


def inspect_host(host: Host, scope: Record) -> bytes:
    require(client().is_file(), "SSH_UNAVAILABLE", 4)
    require(local_path(host.identity_file).is_file(), "CREDENTIAL_UNAVAILABLE", 3)
    return bounded(invocation(host), encode(scope))
