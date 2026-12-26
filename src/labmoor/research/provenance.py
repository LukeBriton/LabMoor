"""Bind an optional baseline to a new plan. Archived source never grants permission to run."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, digest, require
from . import offline, project_scope, records, workspace
from . import protocol as wire


def reference(plan: Record, frozen: bool) -> Record:
    return dict(
        plan=plan["id"],
        confirm=records.plan_digest(plan),
        snapshot=plan["snapshot"],
        mode="frozen" if frozen else "current",
    )


def base(db: sqlite3.Connection, source: Record) -> Record:
    codec.fields(source, "plan confirm snapshot mode")
    codec.uuid(source["plan"])
    codec.sha(source["confirm"])
    codec.sha(source["snapshot"])
    require(source["mode"] in ("current", "frozen"), "INVALID_SOURCE", 3)
    plan = records.plan(db, source["plan"])
    require(reference(plan, source["mode"] == "frozen") == source, "SOURCE_MISMATCH", 3)
    return plan


def sealed(plan: Record, entry: Record) -> bool:
    return bool(
        entry["phase"] in records.DONE
        and entry["status"]
        and plan["contract"]
        and entry["status"]["phase"] == entry["phase"]
    )


def local(plan: Record) -> bool:
    return bool(
        plan.get("draft_version") == 1
        and not plan["ready"]
        and not plan["contract"]
        and plan["placement"] is None
        and plan.get("waiting_manifest")
    )


def frozen_inputs(db: sqlite3.Connection, previous: Record) -> Record:
    if local(previous):
        return dict(manifest=previous["waiting_manifest"])
    bound, entry = records.load(db, previous["run"])
    require(bound == previous and sealed(previous, entry), "SNAPSHOT_UNAVAILABLE", 3)
    return dict(previous["contract"]["inputs"])


def select(home: Path, settings: Record, source: Record | None) -> tuple[Record, bytes]:
    """Read current working files or the reviewed original file set, never a merged tree."""
    project = workspace.stored(home, "projects", settings["project"])
    files = settings["files"]
    if source is None:
        return workspace.select(home, project, files)
    wire.paths(files)
    with offline.view(home) as db:
        previous = base(db, source)
        require(previous["settings"]["project"] == settings["project"], "PROJECT_CHANGED", 3)
        if source["mode"] == "frozen":
            require(set(files) <= set(project["files"]), "FROZEN_FILE_SCOPE", 3)
        require(
            project_scope.associated(db, home, previous) == digest(project), "REVIEW_REQUIRED", 3
        )
        if source["mode"] == "frozen":
            inputs = frozen_inputs(db, previous)
    if source["mode"] == "current":
        info, raw = workspace.select(home, project, files)
    else:
        manifest = inputs["manifest"]
        require(
            sorted(files) == [f["path"] for f in manifest["files"]],
            "FROZEN_FILE_SCOPE",
            3,
        )
        require(wire.manifest(manifest) == previous["snapshot"], "SOURCE_MISMATCH", 3)
        try:
            raw = workspace.frozen(home, inputs)
        except (Problem, OSError) as exc:
            raise Problem("SNAPSHOT_UNAVAILABLE", 5) from exc
        info = dict(
            snapshot=previous["snapshot"],
            manifest=manifest,
            origin=previous["origin"],
            head=previous["git"],
        )
    contract = previous["contract"] or {}
    env = contract.get("env")
    prior = dict(
        source=source,
        project=digest(project),
        origin=previous["origin"],
        environment=env["fingerprint"] if env else None,
        inputs=previous["input_identity"],
        placement=previous["placement"],
        files=previous["settings"]["files"],
    )
    return dict(info, prior=prior), raw


def choice(plan: Record) -> Record | None:
    prior = plan.get("prior")
    return prior["source"] if prior else None
