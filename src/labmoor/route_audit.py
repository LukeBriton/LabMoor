"""One-session evidence. Expose counts and policy decisions, never a route table."""

import time
from dataclasses import asdict
from datetime import UTC, datetime
from secrets import token_hex

from . import _winroutes, _wintrust
from .easytier import Plan
from .observer import Runtime
from .private import Record, digest, encode, require
from .routes import Route

STAGES = ("baseline", "prestart", "running", "cleaned", "stable")


class Audit:
    def __init__(self) -> None:
        self._session = token_hex(16)
        self._events: list[Record] = []
        self._windows: list[Record] = []
        self._details: list[Record] = []
        self._last: _winroutes.Snapshot | None = None
        self._retain = False
        self._started = False
        self.attempted = False
        self.starting = False
        self.route_ready = False
        self.identity_failed = False
        self.ssh_verified = False
        self.inspected = False
        self.cleaned = False
        self.changed = False
        self.saved = False

    def start(self, runtime: Runtime) -> None:
        require(not self._started, "AUDIT_ALREADY_USED", 3)
        self._started = True
        self._retain = runtime.retain_differences
        require(not self._retain or runtime.token is not None, "PRIVATE_LOCATION_REQUIRED", 3)

    def windows(self, stage: str, target: str) -> None:
        require(
            len(self._windows) < len(STAGES) and stage == STAGES[len(self._windows)],
            "INVALID_SAMPLING_SEQUENCE",
            5,
        )
        if stage in ("prestart", "stable"):
            time.sleep(1)
        snap = _winroutes.snapshot()
        changes = _winroutes.compare(self._last or snap, snap)
        self._windows.append(
            dict(stage=stage, observed_at=snap.observed_at, **_winroutes.summary(changes, target))
        )
        if changes:
            self.changed = True
            if self._retain:
                self._details.append(dict(stage=stage, changes=[asdict(c) for c in changes]))
        self._last = snap

    def record(
        self, plan: Plan, pid: int, route: Route | None, policy: str, error: str | None = None
    ) -> None:
        seq = len(self._events) + 1
        require(seq <= 32, "ROUTE_SAMPLE_LIMIT", 5)
        binding = digest([self._session, pid, plan.approval, seq])
        details = route.summary() if route else dict(policy=policy, kind="invalid")
        self._events.append(
            dict(
                request=seq,
                binding=binding,
                observed_at=datetime.now(UTC).isoformat(),
                error=error,
                ssh_attempted=self.attempted,
                **details,
            )
        )
        if self._retain and route and route.hop:
            self._details.append(dict(request=seq, next_hop=route.hop))

    def summary(self) -> Record:
        return dict(
            routes=list(self._events),
            windows=list(self._windows),
            ssh_attempted=self.attempted,
            cleanup_confirmed=self.cleaned,
            private_record_saved=self.saved,
            windows_review_required=self.changed or len(self._windows) != len(STAGES),
        )

    def finish(self, runtime: Runtime) -> None:
        self._last = None
        if not self._retain or not self._details:
            return
        try:
            token = runtime.token
            assert token
            root = runtime.root
            _wintrust.file_identity(root, directory=True)
            _wintrust.private_acl(root, token.operator)
            raw = encode(dict(routes=self._events, windows=self._windows, details=self._details))
            require(len(raw) <= 1048576, "ROUTE_RECORD_LIMIT", 5)
            path = root / ("routes-" + self._session + ".json")
            with path.open("xb") as stream:
                _wintrust.private_acl(path, token.operator)
                stream.write(raw)
            self.saved = True
        finally:
            self._details.clear()
