"""One explicitly approved inspection or route-only qualification."""

import os
import subprocess
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Literal

from . import _winstate, _wintrust, state, transport
from .easytier import VERSION, Plan
from .inventory import Host, local_path
from .observations import validate
from .observer import Evidence, Observer, Runtime, environment
from .private import Problem, Record, decode, digest, encode, read, require
from .route_audit import Audit


def overlay_binding(network: str) -> str:
    """Independent consent to dynamic routing within this exact network grant."""
    return digest(
        [
            "trusted-overlay-v1",
            network,
            "configured-tcp-peers-and-control-traffic",
            "dynamic-routes:1-2",
            "unverified-intermediate-identity",
            "no-packet-path-enforcement",
        ]
    )


def elevated_binding(network: str, route_only: bool = False, *, gpu: bool = False) -> str:
    """Risk acknowledgment is separate from both network and inspection grants."""
    return digest(
        [
            "elevated-local-v2",
            network,
            "routes-only" if route_only else "system-gpu-v2" if gpu else "system-only",
            "trusted-vendor-and-overlay",
            "local-rpc",
            "raw-sockets",
            "forced-shutdown",
            "no-system-changes",
        ]
    )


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
    privilege_approval: str | None = None
    forwarding_approved: bool = False
    risks_accepted: bool = False
    route_only: bool = False
    private_acl_verified: bool = False
    forced_shutdown_accepted: bool = False
    overlay_approval: str | None = None
    gpu_approval: str | None = None

    def check_overlay(self) -> None:
        trusted = self.runtime.policy == "trusted-overlay"
        require(
            (not trusted or not self.route_only)
            and self.overlay_approval
            == (overlay_binding(self.network_approval) if trusted else None),
            "OVERLAY_NOT_APPROVED",
            3,
        )

    def check_privilege(self) -> None:
        if self.runtime.privilege == "unprivileged":
            require(
                self.ordinary_user is True
                and self.privilege_approval is None
                and self.risks_accepted is False,
                "ORDINARY_USER_REQUIRED",
                3,
            )
            return
        require(
            self.runtime.privilege == "elevated-explicit"
            and self.ordinary_user is False
            and self.risks_accepted is True
            and self.forwarding_approved is (not self.route_only)
            and self.privilege_approval
            == elevated_binding(
                self.network_approval, self.route_only, gpu=self.gpu_approval is not None
            ),
            "ELEVATED_NOT_APPROVED",
            3,
        )

    def inspection(self, scope: Record) -> str:
        require(not self.route_only, "INSPECTION_NOT_APPROVED", 3)
        self.check_overlay()
        state.scope_info(scope)
        require(scope["system"] and not scope["envs"], "INSPECTION_NOT_APPROVED", 3)
        if scope["gpu"] and (
            self.runtime.operation
            or self.runtime.policy == "trusted-overlay"
            or self.runtime.privilege == "elevated-explicit"
        ):
            require(
                self.runtime.operation is not None
                and self.gpu_approval == digest(["managed-gpu-v2", self.network_approval, scope]),
                "SYSTEM_ONLY_REQUIRED",
                3,
            )
        else:
            require(self.gpu_approval is None, "INSPECTION_NOT_APPROVED", 3)
        return digest(
            [
                "managed-inspection-v5",
                self.gpu_approval,
                self.network_approval,
                self.overlay_approval,
                self.privilege_approval,
                scope,
            ]
        )


class Session:
    def __init__(self, plan: Plan, approval: Preflight, audit: Audit | None = None):
        self.audit = audit or Audit()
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
            and a.route_only is self.plan.route_only
            and a.forwarding_approved is (not self.plan.route_only)
            and reserve < a.expires - time.time() <= 1800
            and a.network_approval == a.runtime.binding(self.plan, a.expires),
            "NETWORK_NOT_APPROVED",
            3,
        )
        a.check_overlay()
        a.check_privilege()
        a.runtime.verify_context(self.plan)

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
        policy = self.approval.runtime.policy
        try:
            facts = self.monitor.sample(child, deadline, request)
        except Problem as exc:
            self.audit.record(self.plan, child.pid, None, policy, exc.code)
            raise
        now = time.monotonic()
        require(child.poll() is None, "CORE_EXITED", 4)
        require(now < deadline, "NETWORK_READINESS_TIMEOUT", 4)
        require(
            facts.request is request
            and facts.pid == child.pid
            and facts.plan_id == self.plan.approval
            and (
                (facts.route is None and facts.local_id is None and not facts.mapping_verified)
                or (
                    facts.route is not None
                    and facts.route.policy == policy
                    and facts.route.local_id == facts.local_id
                )
            )
            and self.started <= start <= facts.sampled <= now
            and now - facts.sampled <= 2,
            "STALE_NETWORK_EVIDENCE",
            3,
        )
        previous = self.evidence
        # Each new route has been classified under the original, bound policy.
        dynamic = (
            policy == "trusted-overlay"
            and facts.route is not None
            and facts.route.length in (1, 2)
            and facts.route.rejection is None
        )
        changed = previous is not None and (
            (previous.local_id is not None and previous.local_id != facts.local_id)
            or (previous.mapping_verified and not facts.mapping_verified)
            or (
                previous.route is not None
                and previous.route.length is not None
                and previous.route != facts.route
                and not dynamic
            )
        )
        if facts.route or changed:
            self.audit.record(
                self.plan,
                child.pid,
                facts.route,
                policy,
                "NETWORK_EVIDENCE_CHANGED" if changed else None,
            )
        require(not changed, "NETWORK_EVIDENCE_CHANGED", 3)
        self.evidence = facts
        self.check()
        if self.plan.route_only:
            return facts.route is not None and facts.route.length is not None
        return (
            facts.route is not None
            and bool(facts.route.allowed())
            and facts.mapping_verified is True
        )

    def ready(self) -> None:
        deadline = self.started + 30
        for _ in range(30):
            if self.sample(deadline):
                return
            time.sleep(min(1, max(0, deadline - time.monotonic())))
        raise Problem("NETWORK_READINESS_TIMEOUT", 4)

    def inspect(self, scope: Record, inspection_approval: str) -> Record:
        require(not self.plan.route_only, "INSPECTION_NOT_APPROVED", 3)
        require(not self.audit.changed, "OS_ROUTES_CHANGED", 3)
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
        if self.approval.runtime.operation:
            require(
                digest(args) == self.approval.runtime.ssh_invocation, "INSPECTION_NOT_APPROVED", 3
            )
        require(self.sample(time.monotonic() + 2), "NETWORK_NOT_READY", 4)
        self.check(25)
        self.attempted = True
        self.audit.attempted = True
        try:
            raw = transport.bounded(args, payload)
        except Problem as exc:
            self.audit.identity_failed = exc.code == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
            raise
        self.audit.ssh_verified = True
        data = decode(raw, "INVALID_OBSERVATION")
        missing = validate(data, public)
        self.audit.inspected = True
        observed = state.now().isoformat()
        require(self.sample(time.monotonic() + 2), "NETWORK_EVIDENCE_CHANGED", 3)
        self.approval.runtime.check(self.plan)
        self.check()
        self.verified = True
        return dict(
            data=data,
            privilege=self.approval.runtime.privilege,
            token_elevated=self.approval.runtime.token is not None,
            token_type=(
                self.approval.runtime.token.elevation_type if self.approval.runtime.token else None
            ),
            missing=missing,
            observed_at=observed,
            runtime_usability="unverified",
            host=self.plan.host.id,
            profile=self.plan.host.profile,
            scope=public,
            endpoint="managed",
            route_policy=self.approval.runtime.policy,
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
            if self.approval.runtime.operation:
                self.monitor.vacant()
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
        "--console-log-level",
        "off",
        "--file-log-level",
        "off",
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
def connect(
    root: Path, plan: Plan, approval: Preflight, *, audit: Audit | None = None
) -> Iterator[Session | None]:
    """Qualification controller. An external path never transfers process ownership."""
    if approval.external == "ready":
        yield None
        return
    session = Session(plan, approval, audit)
    session.check()
    require(
        approval.external == "absent"
        and approval.opt_in is True
        and approval.version == VERSION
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
    with ExitStack() as held:
        if approval.runtime.privilege == "elevated-explicit" or approval.runtime.operation:
            held.enter_context(
                _wintrust.hold(
                    approval.runtime.components(plan)
                    + (
                        local_path(plan.host.known_hosts),
                        local_path(plan.host.identity_file),
                    )
                )
            )
        session.check()
        approval.runtime.check(plan)
        session.audit.start(approval.runtime)
        try:
            session.audit.windows("baseline", plan.host.address)
            with _owned_session(root, session) as connected:
                yield connected
        finally:
            try:
                if session.audit.cleaned:
                    session.audit.windows("cleaned", plan.host.address)
                    session.audit.windows("stable", plan.host.address)
            finally:
                session.audit.finish(approval.runtime)


@contextmanager
def _owned_session(root: Path, session: Session) -> Iterator[Session]:
    plan, approval = session.plan, session.approval
    lock = root / "managed.lock"
    try:
        # Windows 3.13's special 0700 ACL can replace the verified inherited DACL.
        if os.name == "nt" and (approval.runtime.token is not None or approval.runtime.operation):
            lock.mkdir()
        else:
            lock.mkdir(mode=0o700)
    except FileExistsError:
        raise Problem("NETWORK_CONFLICT", 3) from None
    config = lock / "core.toml"
    created = False
    config_id: list[int] | None = None
    pinned = ExitStack()
    sampled = False
    lock_id = _wintrust.file_identity(lock, directory=True)
    try:
        # Tombstone survives failure and normal shutdown. Never reuse this window.
        try:
            (root / ("used-" + approval.network_approval)).touch(exist_ok=False)
        except FileExistsError:
            raise Problem("APPROVAL_CONSUMED", 3) from None
        session.check(65)
        session.monitor.preflight()
        approval.runtime.check(plan)
        token = approval.runtime.token
        if token is not None or approval.runtime.operation:
            token = token or _winstate.token_state()
            _wintrust.file_identity(lock, directory=True)
            _wintrust.private_acl(lock, token.operator)
        with config.open("xb") as stream:
            created = True
            stream.write(plan.config)
        config_id = _wintrust.file_identity(config)
        if token is not None:
            _wintrust.private_acl(config, token.operator)
            pinned.enter_context(_wintrust.hold((config,)))
        require(read(config, 65536) == plan.config, "MANAGED_CONFIG_CHANGED", 3)
        session.audit.windows("prestart", plan.host.address)
        require(not session.audit.changed, "OS_ROUTES_CHANGED", 3)
        session.check(60)
        require(
            config_id == _wintrust.file_identity(config) and read(config, 65536) == plan.config,
            "MANAGED_CONFIG_CHANGED",
            3,
        )
        if approval.runtime.operation:
            session.monitor.vacant()
        session.audit.starting = True
        session.started = time.monotonic()
        try:
            session.child = _launch(plan, config)
        except OSError:
            raise Problem("CORE_START_FAILED", 4) from None
        try:
            session.ready()
            session.audit.route_ready = True
        finally:
            if session.child.poll() is None:
                session.audit.windows("running", plan.host.address)
                sampled = True
        require(sampled, "CORE_EXITED", 4)
        yield session
    finally:
        # Unconfirmed termination or a residual listener leaves the lock and config for review.
        try:
            session.close()
        except OSError:
            raise Problem("CORE_CLEANUP_UNCONFIRMED", 5) from None
        finally:
            pinned.close()
        try:
            require(
                _wintrust.file_identity(lock, directory=True) == lock_id,
                "RESIDUAL_MANAGED_FILES",
                5,
            )
            if created:
                require(config_id == _wintrust.file_identity(config), "RESIDUAL_MANAGED_FILES", 5)
                config.unlink()
                log = lock / "easytier.log"
                if log.exists():
                    require(_wintrust.file_identity(log)[2] == 0, "RESIDUAL_MANAGED_FILES", 5)
                    log.unlink()
            lock.rmdir()
            session.audit.cleaned = sampled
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
    audit: Audit | None = None,
) -> Record:
    """Route once using approved evidence. No discovery or fallback after a failure."""
    require(
        not (plan and plan.route_only) and not (approval and approval.route_only),
        "INSPECTION_NOT_APPROVED",
        3,
    )
    if approval and approval.runtime.policy == "trusted-overlay":
        require(host.mode == "external-overlay" and external == "absent", "NETWORK_NOT_APPROVED", 3)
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
    audit = audit or Audit()
    with connect(root, plan, approval, audit=audit) as session:
        if session is None:
            raise Problem("NETWORK_NOT_READY", 4)
        result = session.inspect(scope, inspection_approval)
    if approval.runtime.operation:
        require(audit.cleaned, "CORE_CLEANUP_UNCONFIRMED", 5)
        require(not audit.summary()["windows_review_required"], "OS_ROUTES_CHANGED", 3)
    return {**result, "cleanup_confirmed": True, "route_evidence": audit.summary()}


def diagnose(plan: Plan, approval: Preflight, audit: Audit) -> Record:
    require(
        plan.route_only and approval.route_only and approval.external == "absent",
        "ROUTE_ONLY_REQUIRED",
        3,
    )
    with connect(approval.runtime.root, plan, approval, audit=audit) as session:
        require(session is not None, "NETWORK_NOT_READY", 4)
    return audit.summary()
