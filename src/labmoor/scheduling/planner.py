"""Pure capacity and identity decisions. No authority to start a process."""

from collections import defaultdict
from datetime import timedelta

from ..private import Record
from .spec import timestamp


def capabilities(job: Record, synthetic: bool) -> list[str]:
    limits = [
        "LOCAL_ONLY",
        "REMOTE_APPROVAL_REQUIRED",
        "SYNTHETIC_ONLY" if synthetic else "CACHE_ONLY",
    ]
    if job["environment"]:
        limits.append("ENVIRONMENT_BINDING_UNSUPPORTED")
    if job["resources"]:
        limits.append("RESOURCE_BINDING_UNSUPPORTED")
    if job["gpu_count"]:
        limits.append("GPU_BINDING_UNSUPPORTED")
    return limits


def gpu_conflicts(job: Record, nodes: dict[str, Record]) -> set[str]:
    """Don't resolve contradictory device observations by ranking one above the other."""
    if not job["gpu_count"]:
        return set()
    owners: dict[str, set[str]] = defaultdict(set)
    samples: dict[tuple[str, str, str], set[tuple[int | None, int | None]]] = defaultdict(set)
    hosts: dict[str, set[str]] = defaultdict(set)
    for name in job["hosts"]:
        obs = nodes.get(name, {})
        group = obs.get("capacity_group") or obs.get("profile") or name
        for gpu in obs.get("gpus") or []:
            key = gpu["uuid"].lower()
            owners[key].add(group)
            hosts[key].add(name)
            samples[group, key, obs.get("observed_at") or ""].add(
                (gpu.get("total_mib"), gpu["free_mib"])
            )
    disputed = {key for key in owners if len(owners[key]) > 1}
    disputed.update(k for (_, k, _), values in samples.items() if len(values) > 1)
    return {host for key in disputed for host in hosts[key]}


def devices(
    job: Record,
    obs: Record,
    held: set[str],
    pinned: Record | None,
    blocked: list[str],
    wait: list[str],
    *,
    shareable: frozenset[str] = frozenset(),
) -> tuple[list[str], int]:
    count = job["gpu_count"]
    if not count:
        return [], 0
    fixed = pinned["devices"] if pinned else job["gpu_uuids"]
    if obs.get("gpus") is None:
        wait.append("GPU_UNKNOWN")
        return list(fixed), 0
    if obs.get("mode") in ("native", "external-overlay") and any(
        not card.get("total_mib") for card in obs["gpus"]
    ):
        wait.append("GPU_CAPACITY_UNKNOWN")
    free = {card["uuid"].lower(): card["free_mib"] for card in obs["gpus"]}
    if len(free) != len(obs["gpus"]):
        blocked.append("GPU_IDENTITY_CONFLICT")
    if len(free) < count:
        blocked.append("GPU_COUNT")
    if fixed and not set(fixed) <= free.keys():
        blocked.append("GPU_IDENTITY_CHANGED" if pinned else "GPU_NOT_FOUND")

    exclusive = held - shareable

    def order(key: str) -> tuple[bool, bool, bool, bool, int, str]:
        value = free[key]
        return (
            key in exclusive,
            value is None,
            (value or 0) < job["min_free_mib"],
            key in shareable,
            -(value or 0),
            key,
        )

    chosen = list(fixed) or sorted(sorted(free, key=order)[:count])
    if exclusive.intersection(chosen):
        wait.append("GPU_RESERVED")
    values = [free.get(k) for k in chosen]
    if None in values:
        wait.append("VRAM_UNKNOWN")
    if any(v is not None and v < job["min_free_mib"] for v in values):
        wait.append("VRAM_LOW")
    return chosen, min((v or 0 for v in values), default=0)


def local_holds(
    holds: list[Record], host: str, group: str | None, boot: str | None = None
) -> list[Record]:
    """Reuse a reservation once even when several identifiers match."""
    return [
        r
        for r in holds
        if r["host"].lower() == host.lower()
        or (group and r.get("capacity_group") == group)
        or (boot and r.get("boot") == boot)
        or r.get("legacy_address")
    ]


def candidate(
    job: Record,
    host: str,
    obs: Record,
    now: str,
    holds: list[Record],
    pinned: Record | None = None,
    *,
    conflict: bool = False,
    shareable: frozenset[str] = frozenset(),
) -> Record:
    blocked: list[str] = []
    wait: list[str] = []
    if conflict:
        blocked.append("GPU_IDENTITY_CONFLICT")
    if job["gpu_count"] and obs.get("gpu_authorized") is False:
        blocked.append("GPU_NOT_AUTHORIZED")
    if not obs:
        blocked.append("HOST_UNKNOWN")
    if obs.get("issue"):
        blocked.append(obs["issue"])
    if obs.get("trusted") is not True:
        blocked.append("TRUST_UNVERIFIED")
    if obs.get("authorized") is not True:
        blocked.append("NOT_AUTHORIZED")
    if obs.get("isolated") is not False:
        blocked.append("ISOLATED" if obs.get("isolated") else "ISOLATION_UNKNOWN")
    if obs.get("reachable") is not True:
        wait.append("UNREACHABLE" if obs.get("reachable") is False else "NETWORK_UNKNOWN")
    at = obs.get("observed_at")
    until = None
    if at is None:
        wait.append("OBSERVATION_MISSING")
    else:
        if at > now:
            blocked.append("OBSERVATION_FUTURE")
        else:
            until = (timestamp(at) + timedelta(seconds=job["max_age_seconds"])).isoformat()
            if now >= until:
                wait.append("STALE")
    group = obs.get("capacity_group") or obs.get("profile")
    local = local_holds(holds, host, group, obs.get("boot"))
    remaining = {}
    for key, label in (("cpu", "CPU"), ("memory_mib", "MEMORY")):
        available = obs.get(key)
        used = sum(r[key] for r in local)
        remaining[key] = None if available is None else max(0, available - used)
        if available is None:
            wait.append(label + "_UNKNOWN")
        elif available < job[key]:
            blocked.append(label + "_CAPACITY")
        elif available - used < job[key]:
            wait.append(label + "_RESERVED")
    held = {uuid.lower() for r in holds for uuid in r["devices"]}
    chosen, margin = devices(job, obs, held, pinned, blocked, wait, shareable=shareable)
    if job["environment"]:
        evidence = obs.get("environment")
        if not evidence or not evidence["verified"]:
            blocked.append("ENV_UNVERIFIED")
        elif evidence["fingerprint"] != job["environment"]:
            blocked.append("ENV_MISMATCH")
    actual = {(r["kind"], r["id"]): r for r in obs.get("resources") or []}
    for dep in job["resources"]:
        ref = dep["kind"], dep["id"]
        if actual.get(ref) != dep:
            code = "RESOURCE_MISMATCH" if ref in actual else "RESOURCE_MISSING"
            blocked.append("/".join((code, *ref)))
    target = dict(
        host=host,
        profile=obs.get("profile"),
        mode=obs.get("mode"),
        binding=obs.get("binding"),
        devices=chosen,
    )
    if pinned and target != pinned:
        blocked.append("TARGET_CHANGED")
    preferred = job["preferred_hosts"]
    rank = preferred.index(host) if host in preferred else len(preferred)
    status = "BLOCKED" if blocked else "WAITING" if wait else "ELIGIBLE"
    return dict(
        host=host,
        status=status,
        blocked=blocked,
        waiting=wait,
        observed_at=at,
        fresh_until=until,
        observed=obs,
        target=target,
        available=remaining,
        reservations=[
            r["run_id"] for r in holds if r in local or set(chosen).intersection(r["devices"])
        ],
        rank=[rank, -margin, -(remaining["cpu"] or 0), -(remaining["memory_mib"] or 0), host],
    )


def evaluate(job: Record, nodes: dict[str, Record], now: str, holds: list[Record]) -> Record:
    conflicts = gpu_conflicts(job, nodes)
    rows = [
        candidate(job, h, nodes.get(h, {}), now, holds, conflict=h in conflicts)
        for h in job["hosts"]
    ]
    return ranked(job, rows)


def ranked(job: Record, rows: list[Record]) -> Record:
    """One ordering for the queue and for candidates subject to extra pilot limits."""
    priority = {"ELIGIBLE": 0, "WAITING": 1, "BLOCKED": 2}
    rows.sort(key=lambda row: (priority[row["status"]], row["rank"]))
    target = next(
        (
            row["target"]
            for row in rows
            if row["status"] != "BLOCKED" and len(row["target"]["devices"]) == job["gpu_count"]
        ),
        None,
    )
    return dict(
        candidates=rows,
        selected=target,
        selection_reason=(
            "NO_BOUND_CANDIDATE"
            if target is None
            else "HIGHEST_RANKED_ELIGIBLE"
            if rows[0]["status"] == "ELIGIBLE"
            else "WAIT_ON_BOUND_TARGET"
        ),
    )
