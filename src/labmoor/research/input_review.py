"""Compare local declarations to one immutable launch. Never grant execution or SSH access."""

from __future__ import annotations

import sqlite3

from .. import state
from ..execution import codec, ledger
from ..private import Problem, Record, digest, require
from ..scheduling import spec
from . import access, bindings, deployment, planning, survey, workspace
from .exposure import Catalog

_UNAVAILABLE = (Problem, OSError, KeyError, ValueError, TypeError, AttributeError, IndexError)


def audited(db: sqlite3.Connection, cat: Catalog, host: str) -> tuple[Record, str]:
    """A registration is local evidence independent of live SSH trust."""
    profile = workspace.stored(cat.home, "hosts", host)
    codec.fields(profile, "target binding install")
    survey.validate(profile["target"], extended=True)
    row = db.execute(
        "SELECT at,actor,outcome FROM audit WHERE subject=? AND operation='research-hosts' "
        "ORDER BY rowid DESC LIMIT 1",
        (host,),
    ).fetchone()
    require(
        row
        and row[1] == ledger.actor()
        and row[2] == digest(profile)
        and spec.timestamp(row[0]) <= state.now(),
        "ASSOCIATION_CHANGED",
        3,
    )
    return profile, row[0]


def registration(db: sqlite3.Connection, cat: Catalog, host: str) -> Record | None:
    try:
        profile, at = audited(db, cat, host)
        target = profile["target"]
        return dict(
            at=at,
            environments=[
                dict(name=name, python=item["python"], cooperative=item["cooperative"])
                for name, item in target["environments"].items()
                if cat.clean(name)
            ],
            resources=[name for name in target["resources"] if cat.clean(name)],
            aliases=len(target["aliases"]),
            catalog=len(target["catalog"]),
        )
    except _UNAVAILABLE:
        return None


def matches(target: Record, name: str, kind: str, original: Record) -> str:
    """Resource contracts contain the physical directory, not the configured alias spelling."""
    aliases = target["aliases"]
    root = target["root"]
    if kind == "environment":
        pin = target["environments"].get(name)
        if not pin:
            return "MISSING"
        path = pin["prefix"]
        _, links = bindings.resolve(path, aliases, root if bindings.within(path, root) else None)
        same = all(original[k] == v for k, v in pin.items()) and links == {
            row["source"]: row["target"] for row in original["aliases"]
        }
    else:
        path = target["resources"].get(name)
        if not path:
            return "MISSING"
        physical, _ = bindings.resolve(path, aliases, root)
        same = original["path"] == physical
    return "SAME" if same else "CHANGED"


def recent(
    db: sqlite3.Connection, plan: Record, installed: Record, target: Record
) -> tuple[Record, str]:
    sample = access.latest(db, installed["host"], "survey")
    old = plan["choice"]["candidates"][0]["observed"]
    if not sample:
        raise Problem("SURVEY_REQUIRED", 3)
    # Stored timestamps have second precision. Audit order distinguishes same-second refreshes.
    newer = db.execute(
        "SELECT 1 FROM audit s JOIN audit p ON s.rowid>p.rowid AND s.actor=p.actor "
        "WHERE s.subject=? AND s.operation='research-survey' AND s.outcome='VERIFIED' "
        "AND p.subject=? AND p.operation='research-plan' AND p.actor=? LIMIT 1",
        (sample["id"], plan["id"], ledger.actor()),
    ).fetchone()
    require(
        newer
        and not sample["error"]
        and sample["binding"] == installed["binding"]
        and sample["body"]["scope"] == digest(target)
        and sample["id"] != old["survey_id"]
        and spec.timestamp(sample["at"]) >= spec.timestamp(plan["created"])
        and 0 <= (state.now() - spec.timestamp(sample["at"])).total_seconds() < planning.SURVEY_AGE,
        "SURVEY_REQUIRED",
        3,
    )
    report = sample["body"]["report"]
    storage = report["storage"]
    require(storage["ok"] is True and report["node"] == installed["node"], "NODE_CHANGED", 3)
    bindings.storage(target, target["root"], storage["result"])
    require(
        installed["target"]["storage"] == digest(storage["result"]["path"]),
        "STORAGE_CHANGED",
        3,
    )
    return report, sample["at"]


def compare(target: Record, report: Record, name: str, kind: str, original: Record) -> str:
    try:
        env = kind == "environment"
        item = report["environments" if env else "resources"].get(name)
        if not item or item["ok"] is not True:
            return "UNKNOWN"
        found = item["result"]
        if env:
            bindings.environment(target, name, found)
            same = original["fingerprint"] == found["fingerprint"]
        else:
            root = report["storage"]["result"]["path"]
            actual = bindings.resource(target, name, found["path"], root)
            same = original["identity"] == digest(actual)
        return "SAME" if same else "CHANGED"
    except _UNAVAILABLE:
        return "UNKNOWN"


def review(db: sqlite3.Connection, cat: Catalog, plan: Record, *, trusted: bool) -> Record | None:
    contract = plan["contract"]
    entries: list[tuple[str, str, Record]] = []
    if contract["env"]:
        entries.append((plan["settings"]["environment"], "environment", contract["env"]))
    entries.extend((r["name"], r["kind"], r) for r in contract["references"])
    if not entries:
        return None
    rows = [
        dict(name=cat.title(name), kind=kind, declared="UNKNOWN", observed="UNKNOWN")
        for name, kind, _ in entries
    ]
    result: Record = dict(registered_at=None, surveyed_at=None, items=rows)
    try:
        installed = deployment.load(db, plan["deployment"])
        deployment.association(plan, installed)
        profile, at = audited(db, cat, installed["host"])
        target = profile["target"]
        require(
            installed["state"] == "VERIFIED"
            and profile["binding"] == installed["binding"]
            and profile["install"] == plan["deployment"]
            and installed["target"]["root"] == target["root"],
            "DEPLOYMENT_CHANGED",
            3,
        )
        result["registered_at"] = at
        for row, entry in zip(rows, entries, strict=True):
            row["declared"] = matches(target, *entry)
        if trusted:
            report, result["surveyed_at"] = recent(db, plan, installed, target)
            for row, entry in zip(rows, entries, strict=True):
                if row["declared"] == "SAME":
                    row["observed"] = compare(target, report, *entry)
    except _UNAVAILABLE:
        pass
    return result
