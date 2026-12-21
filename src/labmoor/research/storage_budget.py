"""Local, audited per-node storage limits. No remote observation or quota changes."""

from __future__ import annotations

import sqlite3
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


def history(db: sqlite3.Connection) -> dict[str, Record]:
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
    # A host may acquire its first verified boot identity after the policy was saved.
    # Include subsequent deployments so a shared boot cannot evade a lower limit.
    if current and offline.optional(db, "research_deployments", "research-install"):
        for key, name in db.execute("SELECT id,host FROM research_deployments"):
            rule = current.get(name.lower())
            if rule and rule["limit_gib"] is not None:
                item = deployment.load(db, key)
                if item["binding"] == rule["binding"]:
                    rule.setdefault("boots", set()).add(item["node"]["boot"])
    return current


def _matches(row: Record, name: str, group: str, boots: set[str]) -> bool:
    return (
        row["host"].lower() == name.lower()
        or row["group"] == group
        or row["boot"] in boots
        or not boots.isdisjoint(row.get("boots", ()))
    )


def revision(policies: dict[str, Record], name: str, group: str, boots: set[str]) -> str:
    """Bind plans to relevant changes, including a later reset to the same value."""
    stamps = [r["stamp"] for r in policies.values() if _matches(r, name, group, boots)]
    return digest([KIND, sorted(stamps)])


def resolve(
    policies: dict[str, Record], name: str, binding: str, group: str, boots: set[str]
) -> int:
    """A larger allowance belongs only to its reviewed endpoint. Aliases share restrictions."""
    own = policies.get(name.lower())
    limit = access.MAX_STORAGE
    if own and own["binding"] == binding and own["limit_gib"] is not None:
        limit = own["limit_gib"] * GIB
    for row in policies.values():
        if row["limit_gib"] is not None and _matches(row, name, group, boots):
            limit = min(limit, row["limit_gib"] * GIB)
    return limit


def effective(db: sqlite3.Connection, item: Record) -> int:
    return resolve(
        history(db), item["host"], item["binding"], item["capacity_group"], {item["node"]["boot"]}
    )


def _survey_boot(db: sqlite3.Connection, host: Host, binding: str) -> str | None:
    survey = access.latest(db, host.id, "survey")
    if survey and survey["binding"] == binding and not survey["error"]:
        boot = survey["body"]["report"]["node"]["boot"]
        codec.uuid(boot)
        return str(boot)
    return None


def grant_limit(db: sqlite3.Connection, host: Host, binding: str) -> int:
    policies = history(db)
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
    policies = history(db)
    previous = policies.get(name.lower(), {})
    boots = {boot} if boot else set()
    result: Record = dict(
        node=ref("node", name),
        default_bytes=access.MAX_STORAGE,
        configured_gib=previous.get("limit_gib"),
        limit_bytes=resolve(policies, name, binding, group, boots),
        saved=False,
    )
    if boot is not None and offline.optional(db, "research_deployments", "research-install"):
        from . import limits

        usage = limits.budget(
            name, group, boot, limits.allocations(db), limit=result["limit_bytes"]
        )
        result.update(
            charged_bytes=usage["storage"],
            declared_bytes=usage["declared"],
            pending_bytes=usage["pending_bytes"],
            measured_attempts=usage["measured_attempts"],
            remaining_bytes=usage["remaining"],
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
    result.update(
        requested_gib=limit_gib, next_limit_bytes=resolve(policies, name, binding, group, boots)
    )
    if "charged_bytes" in result:
        result["next_remaining_bytes"] = max(
            0, result["next_limit_bytes"] - result["charged_bytes"]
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
