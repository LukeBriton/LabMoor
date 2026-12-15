"""One explicitly approved Gate B session. Never started by normal doctor refresh."""

import os
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Literal

from . import state, transport
from .easytier import VERSION, Plan
from .inventory import Host, local_path
from .observations import validate
from .observer import Evidence, Observer, Runtime, environment
from .private import Problem, Record, decode, digest, encode, require


@dataclass(frozen=True)
class Preflight:
    """Operator attestations for one private folder and window, never imported from TOML."""

    plan_id: str
    version: str
    expires: float
    external: Literal["ready", "absent", "unknown"]
    runtime: Runtime
    network_approval: str
    opt_in: bool = False
    no_other_instance: bool = False
    ports_free: bool = False
    ordinary_user: bool = False
    enrollment_approved: bool = False
    rpc_approved: bool = False
    private_acl_verified: bool = False
    forced_shutdown_accepted: bool = False

    def inspection(self, scope: Record) -> str:
        state.scope_info(scope)
        require(
            not scope["envs"] and (scope["system"] or scope["gpu"]), "INSPECTION_NOT_APPROVED", 3
        )
        return digest(["managed-inspection-v2", self.network_approval, scope])


class Session:
    def __init__(self, plan: Plan, approval: Preflight):
        self.plan = plan
        self.approval = approval
        self.monitor = Observer(plan, approval.runtime)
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
            enrolled=bool(facts.local_id) if recent and facts else None,
            forwarding=facts.mapping_verified if recent and facts else None,
            ssh_service=True if self.verified else None,
            ssh_verified=self.verified,
        )

    def check(self, reserve: float = 0) -> None:
        a = self.approval
        require(
            a.plan_id == self.plan.approval
            and reserve < a.expires - time.time() <= 1800
            and a.network_approval == a.runtime.binding(self.plan, a.expires),
            "NETWORK_NOT_APPROVED",
            3,
        )

    def sample(self, deadline: float) -> bool:
        child = self.child
        if child is None:
            raise Problem("CORE_NOT_RUNNING", 4)
        self.check()
        require(child.poll() is None, "CORE_EXITED", 4)
        start = time.monotonic()
        require(start < deadline, "NETWORK_READINESS_TIMEOUT", 4)
        # A coarse monotonic clock can give consecutive samples identical timestamps.
        request = object()
        facts = self.monitor.sample(child, deadline, request)
        now = time.monotonic()
        require(child.poll() is None, "CORE_EXITED", 4)
        require(now < deadline, "NETWORK_READINESS_TIMEOUT", 4)
        require(
            facts.request is request
            and facts.pid == child.pid
            and facts.plan_id == self.plan.approval
            and self.started <= start <= facts.sampled <= now
            and now - facts.sampled <= 2,
            "STALE_NETWORK_EVIDENCE",
            3,
        )
        if self.evidence is not None and self.evidence.local_id:
            require(facts.local_id == self.evidence.local_id, "NETWORK_EVIDENCE_CHANGED", 3)
        self.evidence = facts
        self.check()
        return bool(facts.local_id) and facts.mapping_verified is True

    def ready(self) -> None:
        deadline = self.started + 30
        for _ in range(30):
            if self.sample(deadline):
                return
            time.sleep(min(1, max(0, deadline - time.monotonic())))
        raise Problem("NETWORK_READINESS_TIMEOUT", 4)

    def inspect(self, scope: Record, inspection_approval: str) -> Record:
        self.check()
        require(not self.attempted, "ALREADY_ATTEMPTED", 3)
        require(
            inspection_approval == self.approval.inspection(scope), "INSPECTION_NOT_APPROVED", 3
        )
        public = state.scope_info(scope)
        payload = encode(scope)
        self.approval.runtime.check(self.plan)
        require(local_path(self.plan.host.identity_file).is_file(), "CREDENTIAL_UNAVAILABLE", 3)
        args = transport.invocation(self.plan.host, loopback_port=self.plan.port)
        require(self.sample(time.monotonic() + 2), "NETWORK_NOT_READY", 4)
        self.check(25)
        self.attempted = True
        raw = transport.bounded(args, payload)
        data = decode(raw, "INVALID_OBSERVATION")
        missing = validate(data, public)
        observed = state.now().isoformat()
        require(self.sample(time.monotonic() + 2), "NETWORK_EVIDENCE_CHANGED", 3)
        self.approval.runtime.check(self.plan)
        self.check()
        self.verified = True
        return dict(
            data=data,
            missing=missing,
            observed_at=observed,
            runtime_usability="unverified",
            host=self.plan.host.id,
            profile=self.plan.host.profile,
            scope=public,
            endpoint="managed",
            plan=self.plan.approval,
            approval=inspection_approval,
            cached=False,
            ssh_verified=True,
        )

    def close(self) -> None:
        child = self.child
        if child is not None:
            if child.poll() is None:
                try:
                    child.terminate()
                    child.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    raise Problem("CORE_CLEANUP_UNCONFIRMED", 5) from None
            require(child.poll() is not None, "CORE_CLEANUP_UNCONFIRMED", 5)
            self.monitor.stopped(child.pid)
        self.child = None
        self.evidence = None


def _launch(plan: Plan, config: Path) -> subprocess.Popen[bytes]:
    require(
        os.name == "nt" and plan.core.name.lower() == "easytier-core.exe",
        "UNQUALIFIED_CORE_PLATFORM",
        4,
    )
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
        env=environment(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@contextmanager
def connect(root: Path, plan: Plan, approval: Preflight) -> Iterator[Session | None]:
    """Qualification controller. An external path never transfers process ownership."""
    session = Session(plan, approval)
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
        and approval.enrollment_approved is True
        and approval.private_acl_verified is True
        and approval.forced_shutdown_accepted is True
        and root == approval.runtime.root,
        "NETWORK_NOT_APPROVED",
        3,
    )
    require(
        approval.no_other_instance is True and approval.ports_free is True, "NETWORK_CONFLICT", 3
    )
    approval.runtime.check(plan)
    lock = root / "managed.lock"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise Problem("NETWORK_CONFLICT", 3) from None
    config = lock / "core.toml"
    created = False
    try:
        # Tombstone survives failure and normal shutdown. Never reuse this window.
        try:
            (root / ("used-" + approval.network_approval)).touch(exist_ok=False)
        except FileExistsError:
            raise Problem("APPROVAL_CONSUMED", 3) from None
        session.check(65)
        session.monitor.preflight()
        approval.runtime.check(plan)
        with config.open("xb") as stream:
            created = True
            stream.write(plan.config)
        session.check(60)
        session.started = time.monotonic()
        try:
            session.child = _launch(plan, config)
        except OSError:
            raise Problem("CORE_START_FAILED", 4) from None
        session.ready()
        yield session
    finally:
        # Unconfirmed termination or a residual listener leaves the lock and config for review.
        try:
            session.close()
        except OSError:
            raise Problem("CORE_CLEANUP_UNCONFIRMED", 5) from None
        try:
            if created:
                config.unlink(missing_ok=True)
            lock.rmdir()
        except OSError:
            raise Problem("RESIDUAL_MANAGED_FILES", 5) from None


def refresh(
    root: Path,
    host: Host,
    *,
    external: Literal["ready", "absent", "unknown"],
    plan: Plan | None = None,
    approval: Preflight | None = None,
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
        or plan.host != host
        or approval.external != external
    ):
        raise Problem("NETWORK_NOT_APPROVED", 3)
    if scope is None or inspection_approval != approval.inspection(scope):
        raise Problem("INSPECTION_NOT_APPROVED", 3)
    with connect(root, plan, approval) as session:
        if session is None:
            raise Problem("NETWORK_NOT_READY", 4)
        result = session.inspect(scope, inspection_approval)
    return {**result, "cleanup_confirmed": True}
