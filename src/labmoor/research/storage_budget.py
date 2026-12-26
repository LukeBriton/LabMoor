"""Local, audited per-node storage limits. No remote observation or quota changes."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from pathlib import Path

from ..execution import codec, controller, ledger
from ..inventory import Host, token
from ..private import Record, decode, digest, encode, require
from ..scheduling import spec
from . import access, compatibility, deployment, offline, workspace
from .exposure import ref

GIB = 1024**3
MAX_GIB = (2**53 - 1) // GIB
KIND = "storage-budget-v1"
ACTION = "research-" + KIND
HISTORY = "STORAGE_BUDGET_HISTORY"

Location = tuple[str, str | None, str]
Tag = tuple[str, str]
Endpoint = tuple[str, str]


def _tags(name: str, group: str | None, boot: str | None) -> set[Tag]:
    tags = {("host", name.lower())}
    if group:
        tags.add(("group", group))
    if boot:
        tags.add(("boot", boot))
    return tags


class Locations:
    """Only recorded deployments link aliases across boots. Never reuse these links for SSH."""

    def __init__(self, deployments: Iterable[Location]) -> None:
        self.links: dict[Tag, set[Tag]] = {}
        for location in deployments:
            tags = _tags(*location)
            for tag in tags:
                self.links.setdefault(tag, set()).update(tags)

    def related(self, name: str, group: str, boots: set[str]) -> set[Tag]:
        pending = _tags(name, group, None) | {("boot", boot) for boot in boots if boot}
        seen: set[Tag] = set()
        while pending:
            tag = pending.pop()
            seen.add(tag)
            pending.update(self.links.get(tag, set()) - seen)
        return seen


def matches(related: set[Tag], name: str, group: str | None, boot: str) -> bool:
    return not related.isdisjoint(_tags(name, group, boot))


def sites(db: sqlite3.Connection, home: Path | None) -> Iterator[tuple[str, Record, str]]:
    """Recover a missing 3.1 group without rewriting the approved deployment."""
    items = deployment.installations(db)
    known: dict[Endpoint, str] = {}
    missing = set()
    for item in items.values():
        identity = item["host"], item["binding"]
        if "capacity_group" in item:
            group = item["capacity_group"]
            require(known.setdefault(identity, group) == group, "DEPLOYMENT_CHANGED", 5)
        else:
            missing.add(identity)
    if missing and offline.optional(db, "research_plans", "research-plan"):
        affected = {k: v for k, v in items.items() if (v["host"], v["binding"]) in missing}
        _legacy_groups(db, affected, known)
    for key, item in items.items():
        identity = item["host"], item["binding"]
        if identity not in known:
            require(home is not None, "DEPLOYMENT_CHANGED", 3)
            assert home is not None
            known[identity] = deployment.bound_group(home, item)
        yield key, item, known[identity]


def _legacy_groups(
    db: sqlite3.Connection, affected: dict[str, Record], known: dict[Endpoint, str]
) -> None:
    """Collect every applicable placement before falling back to the original endpoint."""
    from . import records

    # Scan once for all missing groups. Only the audited reread can supply a group.
    for ident, raw in db.execute("SELECT id,body FROM research_plans ORDER BY rowid"):
        require(type(raw) is bytes, "PLAN_CORRUPT", 5)
        key = decode(raw, "PLAN_CORRUPT").get("deployment")
        if not isinstance(key, str) or key not in affected:
            continue
        plan = records.plan(db, ident)
        if "capacity_group" not in plan:
            continue
        item = affected[key]
        deployment.association(plan, item)
        group = plan["capacity_group"]
        codec.sha(group)
        identity = item["host"], item["binding"]
        require(known.setdefault(identity, group) == group, "DEPLOYMENT_CHANGED", 5)


def policies(db: sqlite3.Connection) -> dict[str, Record]:
    """Validate both sides of the append-only history, including resets."""
    actor = ledger.actor()
    audits = db.execute(
        "SELECT subject,actor,outcome FROM audit WHERE operation=? ORDER BY rowid", (ACTION,)
    )
    current: dict[str, Record] = {}
    for name, key, at, binding, stamp, raw, error in db.execute(
        "SELECT host,id,at,binding,digest,body,error FROM research_observations "
        "WHERE kind=? ORDER BY rowid",
        (KIND,),
    ):
        row = decode(raw, HISTORY)
        codec.fields(row, "host binding group boot limit_gib previous")
        codec.uuid(key)
        codec.timestamp(at)
        codec.sha(binding)
        codec.sha(row["group"])
        if row["boot"] is not None:
            codec.uuid(row["boot"])
        if row["limit_gib"] is not None:
            codec.integer(row["limit_gib"], 1, MAX_GIB)
        ident = token(name).lower()
        require(
            row["host"] == name
            and row["binding"] == binding
            and error is None
            and row["previous"] == current.get(ident, {}).get("stamp")
            and digest(row) == stamp
            and audits.fetchone() == (key, actor, digest([key, at, stamp])),
            HISTORY,
            5,
        )
        current[ident] = dict(row, stamp=stamp)
    require(audits.fetchone() is None, HISTORY, 5)
    return current


def history(db: sqlite3.Connection, *, home: Path | None = None) -> dict[str, Record]:
    current = policies(db)
    # Include resets in revision checks even when the effective amount stays the same.
    if current and offline.optional(db, "research_deployments", "research-install"):
        links = Locations(
            (item["host"], group, item["node"]["boot"]) for _, item, group in sites(db, home)
        )
        for rule in current.values():
            boots = {rule["boot"]} if rule["boot"] else set()
            rule["related"] = links.related(rule["host"], rule["group"], boots)
    return current


def _matches(row: Record, name: str, group: str, boots: set[str]) -> bool:
    related = row.get("related") or _tags(row["host"], row["group"], row["boot"])
    return matches(related, name, group, "") or any(("boot", boot) in related for boot in boots)


def revision(policies: dict[str, Record], name: str, group: str, boots: set[str]) -> str:
    """Bind plans to relevant changes, including a later reset to the same value."""
    stamps = [r["stamp"] for r in policies.values() if _matches(r, name, group, boots)]
    return digest([KIND, sorted(stamps)])


def setting(
    policies: dict[str, Record], name: str, binding: str, group: str, boots: set[str]
) -> tuple[int, str]:
    """A larger allowance belongs only to its reviewed endpoint. Aliases share restrictions."""
    own = policies.get(name.lower())
    limit, source = access.MAX_STORAGE, "default"
    if own and own["binding"] == binding and own["limit_gib"] is not None:
        limit, source = own["limit_gib"] * GIB, "configured"
    for row in policies.values():
        if (
            row["limit_gib"] is not None
            and row["limit_gib"] * GIB < limit
            and _matches(row, name, group, boots)
        ):
            limit, source = row["limit_gib"] * GIB, "related"
    return limit, source


def resolve(
    policies: dict[str, Record], name: str, binding: str, group: str, boots: set[str]
) -> int:
    return setting(policies, name, binding, group, boots)[0]


def effective(db: sqlite3.Connection, item: Record, *, home: Path | None = None) -> int:
    return resolve(
        history(db, home=home),
        item["host"],
        item["binding"],
        item["capacity_group"],
        {item["node"]["boot"]},
    )


def _survey_boot(db: sqlite3.Connection, host: Host, binding: str) -> str | None:
    survey = access.latest(db, host.id, "survey")
    if survey and survey["binding"] == binding and not survey["error"]:
        boot = survey["body"]["report"]["node"]["boot"]
        codec.uuid(boot)
        return str(boot)
    return None


def grant_limit(
    db: sqlite3.Connection, host: Host, binding: str, *, home: Path | None = None
) -> int:
    policies = history(db, home=home)
    if not policies:
        return access.MAX_STORAGE
    boot = _survey_boot(db, host, binding)
    return resolve(
        policies, host.id, binding, spec.capacity_group(host.address), {boot} if boot else set()
    )


def configure(
    home: Path, name: str, limit_gib: int | None, reset: bool, confirm: str | None
) -> Record:
    """Show, preview or append one revision. A preview never creates a controller."""
    change = limit_gib is not None or reset
    require(
        not (limit_gib is not None and reset) and (change or confirm is None), "INVALID_REQUEST"
    )
    if limit_gib is not None:
        require(type(limit_gib) is int and 1 <= limit_gib <= MAX_GIB, "INVALID_STORAGE_LIMIT")
    with offline.calls(home) as db:
        preview = _review(db, home, name, limit_gib, change, None)
    if confirm is None:
        return preview
    require(preview["confirm"] == confirm, "REVIEW_REQUIRED", 3)
    with access.writer(home), access.transaction(home) as db:
        return _review(db, home, name, limit_gib, change, confirm)


def _review(
    db: sqlite3.Connection,
    home: Path,
    name: str,
    limit_gib: int | None,
    change: bool,
    confirm: str | None,
) -> Record:
    from . import limits, requalification, usage

    host = controller.target(home, token(name))
    profile = workspace.host_profile(home, name)
    binding = profile["binding"]
    group = spec.capacity_group(host.address)
    if profile["install"]:
        item = deployment.load(db, profile["install"])
        require(
            item["host"] == name and item["binding"] == binding and item["state"] == "VERIFIED",
            "DEPLOYMENT_CHANGED",
            3,
        )
        boot = item["node"]["boot"]
    else:
        boot = _survey_boot(db, host, binding)
    policies = history(db, home=home)
    previous = policies.get(name.lower(), {})
    boots = {boot} if boot else set()
    limit, source = setting(policies, name, binding, group, boots)
    result: Record = dict(
        node=ref("node", name),
        default_bytes=access.MAX_STORAGE,
        configured_gib=previous.get("limit_gib"),
        limit_bytes=limit,
        limit_source=source,
        measurement=None,
        saved=False,
    )
    if offline.optional(db, "research_deployments", "research-install"):
        past = limits.allocations(db, home=home)
        if profile["install"]:
            drift = bool(requalification.conflicts(db, item))
            result["measurement"] = usage.scope(item, profile, name, drift, past)
        room = limits.budget(name, group, boot or "", past, limit=limit)
        result.update(
            charged_bytes=room["storage"],
            declared_bytes=room["declared"],
            pending_bytes=room["pending_bytes"],
            measured_attempts=room["measured_attempts"],
            remaining_bytes=room["remaining"],
            breakdown=room["breakdown"],
            over_limit_bytes=room["over_limit_bytes"],
            minimum_job_bytes=room["minimum_job_bytes"],
            base_shortfall_bytes=room["base_shortfall_bytes"],
        )
    if not change:
        return result
    row = dict(
        host=name,
        binding=binding,
        group=group,
        boot=boot,
        limit_gib=limit_gib,
        previous=previous.get("stamp"),
    )
    prior = revision(policies, name, group, boots)
    policies[name.lower()] = row
    next_limit, next_source = setting(policies, name, binding, group, boots)
    result.update(
        requested_gib=limit_gib, next_limit_bytes=next_limit, next_limit_source=next_source
    )
    if "charged_bytes" in result:
        next_room = limits.headroom(result["charged_bytes"], next_limit)
        result.update(
            next_remaining_bytes=next_room["remaining"],
            next_over_limit_bytes=next_room["over_limit_bytes"],
            next_base_shortfall_bytes=next_room["base_shortfall_bytes"],
        )
    stamp = digest([KIND, compatibility.identity(home), profile, prior, row, result])
    if confirm is None:
        return dict(result, confirm=stamp)
    require(confirm == stamp, "REVIEW_REQUIRED", 3)
    key, at = codec.identifier(), codec.now()
    db.execute(
        "INSERT INTO research_observations VALUES(?,?,?,?,?,?,?,NULL)",
        (name, KIND, key, at, binding, digest(row), encode(row)),
    )
    ledger.audit(db, key, ACTION, digest([key, at, digest(row)]))
    return dict(result, saved=True)
