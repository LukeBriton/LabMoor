"""Review local inputs with the same validation as a draft, without saving a plan."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..execution import codec, ledger
from ..private import Problem, Record, digest, require
from . import input_review, offline, provenance, workspace
from .exposure import Catalog, ref


def registration(
    db: sqlite3.Connection, cat: Catalog, settings: Record
) -> tuple[list[Record], str]:
    env = settings["environment"]
    resources = {r["name"] for r in settings["references"]}
    rows = []
    seals = []
    for host in settings["hosts"]:
        profile, at = input_review.audited(db, cat, host)
        target = profile["target"]
        missing = len(resources.difference(target["resources"]))
        matches = env is None or env in target["environments"]
        seals.append([host, digest(profile), at])
        rows.append(
            dict(
                node=ref("node", host),
                registered_at=at,
                environment=matches,
                missing=missing,
                matches=matches and not missing,
            )
        )
    return rows, digest(seals)


def signature(cat: Catalog, settings: Record, source: Record, hosts: str) -> str:
    project = workspace.stored(cat.home, "projects", settings["project"])
    return digest(["checked-input-v1", ledger.actor(), project, settings, source, hosts])


def guard(
    db: sqlite3.Connection, home: Path, settings: Record, source: Record, checked: str | None
) -> None:
    if checked is None:
        return
    codec.sha(checked)
    cat = Catalog(home)
    _, hosts = registration(db, cat, settings)
    require(signature(cat, settings, source, hosts) == checked, "CHECKED_INPUT_CHANGED", 3)


def problems(settings: Record, manifest: Record, code: str) -> list[Record]:
    # Isolate invalid fields using the production validator, including interacting
    # GPU and environment choices. Never send rejected values back to the page.
    files = [row["path"] for row in manifest["files"]]
    entry = next((name for name in files if name.endswith(".py")), "")
    if not entry:
        return [dict(field="entry", code="PYTHON_ENTRY")]
    neutral = workspace.defaults("trial", files, entry, ["node"])
    issues = []
    for group in (
        ("group",),
        *((k,) for k in workspace.CONTEXT if k in settings),
        ("entry",),
        ("argv",),
        ("outputs",),
        ("checkpoints",),
        ("environment", "libraries", "imports", "gpu_count", "gpu_uuid", "min_free_mib"),
        ("hosts", "preferred_host"),
        ("references",),
        ("cpu",),
        ("memory_mib",),
        ("seconds",),
        ("log_bytes",),
        ("artifact_bytes",),
    ):
        sample = dict(neutral, **{key: settings[key] for key in group})
        try:
            workspace.job(sample, manifest)
        except Problem as exc:
            issues.append(dict(field=group[0], code=exc.code))
    return issues or [dict(field="files", code=code)]


def inspect(home: Path, data: Record, baseline: Record | None = None) -> Record:
    cat = Catalog(home)
    result: Record = dict(
        valid=False,
        network=False,
        saved=False,
        checked=None,
        nodes=[],
        snapshot=None,
        files=None,
        bytes=None,
        issues=[],
    )
    stage = "settings"
    try:
        with offline.view(home) as db:
            settings = cat.private_settings(data, db)
            stage = "hosts"
            rows, seal = registration(db, cat, settings)
        result["nodes"] = rows
        if not any(row["matches"] for row in rows):
            result["issues"].append(dict(field="environment", code="NO_REGISTERED_INPUTS"))
        stage = "files"
        source, _ = provenance.select(home, settings, baseline)
        manifest = source["manifest"]
        result.update(
            snapshot=source["snapshot"], bytes=manifest["bytes"], files=len(manifest["files"])
        )
        try:
            workspace.job(settings, manifest, home=home)
        except Problem as exc:
            if exc.code.startswith("LIMIT_") or exc.code == "INVALID_RESOURCES":
                key = exc.code.removeprefix("LIMIT_").lower()
                field = {
                    "invalid_resources": "references",
                    "log_mib": "log_bytes",
                    "artifact_mib": "artifact_bytes",
                }.get(key, key)
                result["issues"].append(dict(field=field, code=exc.code))
            else:
                result["issues"].extend(problems(settings, manifest, exc.code))
        if not result["issues"]:
            result.update(valid=True, checked=signature(cat, settings, source, seal))
    except Problem as exc:
        if exc.code in {"LEDGER_UNAVAILABLE", "LEDGER_VERSION", "RESEARCH_LEDGER_MISSING"}:
            raise
        result["issues"].append(dict(field=stage, code=exc.code))
    except OSError:
        result["issues"].append(dict(field=stage, code="LOCAL_IO"))
    return result
