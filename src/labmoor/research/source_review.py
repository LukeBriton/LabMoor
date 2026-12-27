"""Compare recorded v3 source manifests. No working tree, archive or transport access."""

from __future__ import annotations

from pathlib import Path

from ..execution import codec
from ..private import Record, require
from . import offline, project_scope, provenance, records, workspace
from . import protocol as wire
from .exposure import Catalog


def files(cat: Catalog, plan: Record) -> dict[str, Record] | None:
    """A historical blocked plan can have a snapshot digest without a file manifest."""
    contract = plan["contract"]
    manifest = contract["inputs"]["manifest"] if contract else plan.get("waiting_manifest")
    if manifest is None:
        require(not plan["ready"], "SOURCE_MISMATCH", 5)
        return None
    require(wire.manifest(manifest) == plan["snapshot"], "SOURCE_MISMATCH", 5)
    settings = plan["settings"]
    inputs = workspace.job(settings, manifest, archived=True)
    if contract:
        require(
            inputs == contract["inputs"] and contract["snapshot"] == plan["snapshot"],
            "SOURCE_MISMATCH",
            5,
        )
    require(all(cat.clean(name) for name in settings["files"]), "PRIVATE_INPUT", 3)
    return {
        item["path"]: dict(bytes=item["bytes"], sha256=item["sha256"]) for item in manifest["files"]
    }


def describe(plan: Record, items: dict[str, Record] | None) -> Record:
    codec.uuid(plan["id"])
    codec.sha(plan["snapshot"])
    return dict(
        plan=plan["id"],
        confirm=records.plan_digest(plan),
        snapshot=plan["snapshot"],
        count=len(items) if items is not None else None,
        bytes=sum(row["bytes"] for row in items.values()) if items is not None else None,
    )


def compare(cat: Catalog, current: Record, previous: Record | None) -> Record:
    after = files(cat, current)
    require(after is not None, "MANIFEST_UNAVAILABLE", 3)
    assert after is not None
    before = None
    if previous is not None:
        require(
            previous["settings"]["project"] == current["settings"]["project"],
            "PROJECT_CHANGED",
            3,
        )
        before = files(cat, previous)
    return dict(current=describe(current, after), **difference(after, previous, before))


def difference(
    after: dict[str, Record], previous: Record | None, before: dict[str, Record] | None
) -> Record:
    changes = dict(added=0, modified=0, removed=0, unchanged=0)
    rows = []
    for path in sorted(set(after).union(before or {})):
        old = before.get(path) if before else None
        new = after.get(path)
        kind = None
        if before is not None:
            if old is None:
                kind = "added"
            elif new is None:
                kind = "removed"
            elif old == new:
                kind = "unchanged"
            else:
                kind = "modified"
            changes[kind] += 1
        rows.append(dict(path=path, before=old, after=new, change=kind))
    return dict(
        baseline=describe(previous, before) if previous is not None else None,
        changes=changes if before is not None else None,
        files=rows,
    )


def inspect(home: Path, args: Record, *, confirm: str | None = None) -> Record:
    """Bind CLI and workbench queries to exactly one local plan or existing Run."""
    key = "plan" if "plan" in args else "run"
    codec.fields(args, key + (" against" if "against" in args else ""))
    codec.uuid(args[key])
    if "against" in args:
        codec.uuid(args["against"])
    cat = Catalog(home)
    with offline.view(home) as db:
        current = records.plan(db, args[key]) if key == "plan" else records.load(db, args[key])[0]
        if confirm is not None:
            require(records.plan_digest(current) == confirm, "APPROVAL_MISMATCH", 3)
        prior = provenance.choice(current)
        previous = None
        if "against" in args:
            previous = records.load(db, args["against"])[0]
        elif prior:
            previous = provenance.base(db, prior)
        if previous is not None:
            scope = project_scope.historical(db, cat, current)
            require(
                scope and scope == project_scope.historical(db, cat, previous), "PROJECT_CHANGED", 3
            )
        return compare(cat, current, previous)
