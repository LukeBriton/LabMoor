"""Separate managed observations. Backups carry neither decisions nor quarantine state."""

import re
from pathlib import Path

from . import managed, operation, state
from .inventory import Host
from .observations import validate
from .private import Problem, Record, digest, require, write
from .provider import Provider, load, locked, path, registered, writer
from .route_audit import STAGES, Audit


def provenance(p: Provider, scope: Record) -> Record:
    public = state.scope_info(scope)
    require(scope["system"] and not scope["envs"], "CACHE_INVALID", 5)
    return dict(
        version=1,
        host=p.host.id,
        endpoint="managed",
        provider="easytier",
        registration=p.identity,
        profile=p.host.profile,
        plan=p.plan.approval,
        target=state.binding(p.host, scope),
        build=p.runtime.build,
        runtime=p.directory,
        route_policy=p.runtime.policy,
        profile_policy=p.plan.policy,
        privilege=p.runtime.privilege,
        scope=public,
        ttl=state.TTL,
    )


def receipt(p: Provider, key: str) -> Path:
    return p.home / "managed" / f"result-{key}.json"


def outcome(d: Record) -> Record:
    # Preserve the safety outcome for each operation after the next replaces the cache.
    return dict(
        binding=digest(d),
        **{
            k: d.get(k)
            for k in (
                "at",
                "host",
                "registration",
                "plan",
                "failure",
                "identity_failed",
                "scope",
                "observed_at",
                "cleanup_confirmed",
                "windows_audit",
                "ssh_attempted",
                "ssh_verified",
                "inspection_complete",
            )
        },
    )


def check(p: Provider, file: Path) -> Record:
    d = load(file)
    key = operation.identifier(d)
    require(load(receipt(p, key)) == outcome(d), "CACHE_INVALID", 5)
    require(isinstance(d.get("request"), dict), "CACHE_INVALID", 5)
    expected = provenance(p, d["request"])
    require(digest({k: d.get(k) for k in expected}) == digest(expected), "IDENTITY_INVALIDATED", 3)
    state.timestamp(d["at"])
    if d["data"] is not None:
        require(
            d["failure"] is None
            and d["cleanup_confirmed"] is True
            and d["windows_audit"] == "unchanged"
            and d["ssh_verified"] is True
            and d["inspection_complete"] is True,
            "CACHE_INVALID",
            5,
        )
        state.timestamp(d["observed_at"])
        validate(d["data"], d["scope"])
    return d


def transfer(home: Path, host: Host, restore: bool) -> Record:
    with writer(home):
        p = registered(home, host)
        source, target = path(home, host, "cache"), path(home, host, "backup")
        if restore:
            source, target = target, source
        d = check(p, source)
        write(target, d)
        return dict(
            host=host.id, endpoint="managed", restored=restore, observed_at=d["observed_at"]
        )


def review(home: Path, host: Host) -> bool:
    marker = path(home, host, "review")
    return marker.exists()


def view(p: Provider, *, cached: bool) -> Record:
    home, host = p.home, p.host
    quarantine = (
        path(home, host, "unverified").exists()
        or state.record_path(home, host, "unverified").exists()
    )
    blocked = review(home, host) or p.residual() or (cached and locked(home))
    file = path(home, host, "cache")
    row: Record = dict(
        host=host.id,
        endpoint="managed",
        provider="easytier",
        cached=cached,
        state="unavailable",
        data=None,
        failure=None,
        observed_at=None,
        missing=[],
        runtime_usability="unverified",
        review_required=blocked,
    )
    if file.exists():
        d = check(p, file)
        for key in (
            "scope",
            "ttl",
            "build",
            "profile_policy",
            "route_policy",
            "privilege",
            "at",
            "observed_at",
            "failure",
            "cleanup_confirmed",
            "windows_audit",
            "network_starting",
            "route_ready",
            "ssh_verified",
            "inspection_complete",
            "identity_failed",
            "windows_samples",
            "ssh_attempted",
            "private_record_saved",
        ):
            row[key] = d[key]
        if d["data"] is not None:
            age = (state.now() - state.timestamp(d["observed_at"])).total_seconds()
            row.update(
                data=d["data"],
                missing=validate(d["data"], d["scope"]),
                state="fresh" if age < state.TTL else "stale",
            )
        quarantine |= d["identity_failed"]
    if quarantine or blocked:
        row.update(
            state="identity_unverified" if quarantine else "review_required", data=None, missing=[]
        )
    return row


def publish(
    p: Provider, record: Record, audit: Audit, result: Record | None, failure: Problem | None
) -> Record:
    home, host = p.home, p.host
    hold = path(home, host, "unverified")
    marker = path(home, host, "review")
    key = operation.identifier(record)
    if audit.identity_failed:
        write(hold, dict(version=1, id=key))
    summary = audit.summary()
    windows = summary["windows"]
    complete = tuple(w["stage"] for w in windows) == STAGES
    clean = (
        audit.cleaned
        and not p.residual()
        and (
            not failure
            or failure.code not in {"SSH_CLEANUP_UNCONFIRMED", "OBSERVER_CLEANUP_UNCONFIRMED"}
        )
    )
    ok = complete and not summary["windows_review_required"] and clean
    if not failure and not (
        ok
        and result
        and audit.inspected
        and audit.ssh_verified
        and result.get("cleanup_confirmed") is True
    ):
        failure = Problem("MANAGED_REVIEW_REQUIRED", 5)
    scope = record["inspection"]
    data = None
    observed = None
    if result is not None and not failure:
        data = result["data"]
        observed = result["observed_at"]
        state.timestamp(observed)
        validate(data, state.scope_info(scope))
    now = state.now().isoformat()
    code = failure.code if failure else None
    if code and not re.fullmatch("[A-Z_0-9]{1,64}", code):
        code = "INSPECTION_FAILED"
    d = dict(
        **provenance(p, scope),
        id=key,
        request=scope,
        at=now,
        observed_at=observed,
        data=data,
        failure=dict(code=code, at=now) if code else None,
        network_starting=audit.starting,
        route_ready=audit.route_ready,
        ssh_attempted=audit.attempted,
        ssh_verified=audit.ssh_verified,
        inspection_complete=audit.inspected,
        identity_failed=audit.identity_failed,
        cleanup_confirmed=clean,
        windows_samples=len(windows),
        private_record_saved=audit.saved,
        windows_audit="changed" if audit.changed else "unchanged" if complete else "incomplete",
    )
    operation.exclusive(receipt(p, key), outcome(d))
    write(path(home, host, "cache"), d)
    if not failure:
        hold.unlink(missing_ok=True)
    if ok or (
        not audit.starting
        and not audit.changed
        and not p.residual()
        and code != "OBSERVER_CLEANUP_UNCONFIRMED"
    ):
        marker.unlink()
    return view(p, cached=False)


def observe(home: Path, host: Host, refresh: bool) -> Record:
    p = registered(home, host)
    if not refresh:
        return view(p, cached=True)
    with operation.claim(p) as (current, record, grant):
        p = current
        audit = Audit()
        result = None
        failure = None
        scope = record["inspection"]
        try:
            result = managed.refresh(
                p.runtime.root,
                host,
                external="absent",
                plan=p.plan,
                approval=grant,
                scope=scope,
                inspection_approval=grant.inspection(scope),
                audit=audit,
            )
            require(registered(home, host).identity == p.identity, "PROVIDER_CHANGED", 3)
        except Problem as exc:
            failure = exc
        except KeyboardInterrupt:
            failure = Problem("CONTROLLER_INTERRUPTED", 5)
        except (OSError, RuntimeError, ValueError):
            failure = Problem("LOCAL_IO", 5)
        row = publish(p, record, audit, result, failure)
        if failure:
            row["exit_status"] = failure.status
        return row
