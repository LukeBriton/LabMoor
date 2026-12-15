"""One scoped EasyTier child. No CLI launch path until the Gate B monitor is qualified."""

import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from typing import Iterator, Literal

from . import state, transport
from .easytier import VERSION, Plan
from .inventory import Host, local_path
from .observations import validate
from .private import Problem, Record, decode, digest, encode, local_file, require


@dataclass(frozen=True)
class Preflight:
    """Operator attestations for a specific window, never populated from imported TOML."""

    plan_id: str
    version: str
    expires: float
    external: Literal["ready", "absent", "unknown"]
    opt_in: bool = False
    no_other_instance: bool = False
    ports_free: bool = False
    ordinary_user: bool = False
    enrollment_approved: bool = False
    rpc_approved: bool = False


@dataclass(frozen=True)
class Evidence:
    """Fresh facts from a trusted local observer, not from core logs."""

    pid: int
    plan_id: str
    sampled: float
    enrolled: bool = False
    mapping_verified: bool = False
    service_ready: bool = False
    unexpected_listener: bool = False


class Session:
    def __init__(self, plan: Plan, approval: Preflight, monitor: Queue[Evidence]):
        self.plan = plan
        self.approval = approval
        self.monitor = monitor
        self.child: subprocess.Popen[bytes] | None = None
        self.started = 0.0
        self.evidence: Evidence | None = None
        self.verified = False
        self.attempted = False

    def status(self) -> Record:
        live = self.child is not None and self.child.poll() is None
        facts = self.evidence
        recent = live and facts is not None and 0 <= time.monotonic() - facts.sampled <= 2
        return dict(
            process_running=live,
            enrolled=facts.enrolled if recent and facts else None,
            forwarding=facts.mapping_verified if recent and facts else None,
            ssh_service=facts.service_ready if recent and facts else None,
            ssh_verified=self.verified,
        )

    def check(self) -> None:
        require(
            self.approval.plan_id == self.plan.approval and time.time() < self.approval.expires,
            "NETWORK_NOT_APPROVED",
            3,
        )

    def ready(self, deadline: float) -> None:
        child = self.child
        if child is None:
            raise Problem("CORE_NOT_RUNNING", 4)
        while True:
            self.check()
            require(child.poll() is None, "CORE_EXITED", 4)
            left = deadline - time.monotonic()
            require(left > 0, "NETWORK_READINESS_TIMEOUT", 4)
            try:
                facts = self.monitor.get(timeout=min(left, 0.2))
            except Empty:
                continue
            require(
                facts.pid == child.pid
                and facts.plan_id == self.plan.approval
                and self.started <= facts.sampled <= time.monotonic()
                and time.monotonic() - facts.sampled <= 2,
                "STALE_NETWORK_EVIDENCE",
                3,
            )
            require(not facts.unexpected_listener, "UNEXPECTED_LISTENER", 3)
            self.evidence = facts
            if (
                facts.enrolled is True
                and facts.mapping_verified is True
                and facts.service_ready is True
                and self.monitor.empty()
            ):
                self.check()
                require(time.monotonic() < deadline, "NETWORK_READINESS_TIMEOUT", 4)
                require(child.poll() is None, "CORE_EXITED", 4)
                return

    def inspect(self, scope: Record, inspection_approval: str) -> Record:
        """An independent one-shot SSH approval. Never populate direct endpoint caches."""
        self.check()
        require(not self.attempted, "ALREADY_ATTEMPTED", 3)
        public = state.scope_info(scope)
        require(
            not scope["envs"]
            and inspection_approval
            == digest(["managed-inspection-v1", self.plan.approval, self.approval.expires, scope]),
            "INSPECTION_NOT_APPROVED",
            3,
        )
        self.plan.recheck()
        require(self.monitor.empty(), "NETWORK_EVIDENCE_CHANGED", 3)
        require(
            self.status()["ssh_service"] is True
            and self.status()["forwarding"] is True
            and self.status()["enrolled"] is True,
            "NETWORK_NOT_READY",
            4,
        )
        require(local_path(self.plan.host.identity_file).is_file(), "CREDENTIAL_UNAVAILABLE", 3)
        self.check()
        self.attempted = True
        args = transport.invocation(self.plan.host, loopback_port=self.plan.port)
        raw = transport.bounded(args, encode(scope))
        data = decode(raw, "INVALID_OBSERVATION")
        missing = validate(data, public)
        self.plan.recheck()
        require(self.child is not None and self.child.poll() is None, "CORE_EXITED", 4)
        require(self.monitor.empty(), "NETWORK_EVIDENCE_CHANGED", 3)
        self.verified = True
        return dict(
            data=data,
            missing=missing,
            observed_at=state.now().isoformat(),
            runtime_usability="unverified",
            host=self.plan.host.id,
        )

    def close(self) -> None:
        child = self.child
        if child is not None and child.poll() is None:
            try:
                # Only this object's own Popen handle, never a discovered PID.
                child.terminate()
                child.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                raise Problem("CORE_CLEANUP_UNCONFIRMED", 5) from None
        self.child = None
        self.evidence = None


def _launch(plan: Plan, config: Path) -> subprocess.Popen[bytes]:
    require(
        os.name == "nt" and plan.core.name.lower() == "easytier-core.exe",
        "UNQUALIFIED_CORE_PLATFORM",
        4,
    )
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ProgramData") if k in os.environ}
    args = [
        str(plan.core),
        "--config-file",
        str(config),
        "--disable-env-parsing",
        "--no-listener",
        "--rpc-portal",
        f"127.0.0.1:{plan.rpc_port}",
        "--rpc-portal-whitelist",
        "127.0.0.1/32",
    ]
    return subprocess.Popen(
        args,
        shell=False,
        cwd=config.parent,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@contextmanager
def connect(
    root: Path, plan: Plan, approval: Preflight, monitor: Queue[Evidence]
) -> Iterator[Session | None]:
    """None selects the independently authorized external path. Never fail over."""
    session = Session(plan, approval, monitor)
    session.check()
    if approval.external == "ready":
        yield None
        return
    require(
        approval.external == "absent"
        and approval.opt_in is True
        and approval.version == VERSION
        and approval.ordinary_user is True
        and approval.rpc_approved is True
        and approval.enrollment_approved is True,
        "NETWORK_NOT_APPROVED",
        3,
    )
    require(
        approval.no_other_instance is True and approval.ports_free is True, "NETWORK_CONFLICT", 3
    )
    require(
        local_file(root).is_absolute() and root.is_dir() and not root.is_symlink(),
        "PRIVATE_DIRECTORY_REQUIRED",
    )
    require(monitor.empty(), "STALE_NETWORK_EVIDENCE", 3)
    lock = root / "managed.lock"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise Problem("NETWORK_CONFLICT", 3) from None
    clean = True
    try:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            path = Path(tmp) / "core.toml"
            plan.recheck()
            with path.open("xb") as stream:
                stream.write(plan.config)
            session.check()
            session.started = time.monotonic()
            session.child = _launch(plan, path)
            try:
                session.ready(session.started + 30)
                yield session
            finally:
                clean = False
                session.close()
                clean = True
    finally:
        if clean:
            lock.rmdir()


def refresh(
    root: Path,
    host: Host,
    *,
    external: Literal["ready", "absent", "unknown"],
    plan: Plan | None = None,
    approval: Preflight | None = None,
    monitor: Queue[Evidence] | None = None,
    scope: Record | None = None,
    inspection_approval: str | None = None,
) -> Record:
    """Route once using approved evidence. No discovery or fallback after a failure."""
    if host.mode == "native" or external == "ready":
        return state.observe(root, host, refresh=True)
    if (
        external != "absent"
        or plan is None
        or approval is None
        or monitor is None
        or plan.host != host
        or approval.external != external
        or not inspection_approval
        or scope is None
    ):
        raise Problem("NETWORK_NOT_APPROVED", 3)
    state.scope_info(scope)
    require(
        not scope["envs"]
        and inspection_approval
        == digest(["managed-inspection-v1", plan.approval, approval.expires, scope]),
        "INSPECTION_NOT_APPROVED",
        3,
    )
    with connect(root, plan, approval, monitor) as session:
        if session is None:
            raise Problem("NETWORK_NOT_READY", 4)
        return session.inspect(scope, inspection_approval)
