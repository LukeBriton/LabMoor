"""One local read transaction, restricted to explicitly shared record ordinals."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .. import state
from ..private import Record, digest, require
from ..research import (
    access,
    comparison,
    connections,
    input_review,
    launch_view,
    limits,
    logbook,
    offline,
    project_scope,
    records,
    requalification,
    sync_tasks,
    views,
    workspace,
)
from ..research.exposure import Catalog
from . import briefs, grants, menus, sharing
from .contracts import matches, slice_page


def item(scope: Record, kind: str, index: int) -> Record:
    require(type(index) is int and 1 <= index <= len(scope[kind]), "NOT_SHARED", 3)
    return dict(scope[kind][index - 1])


def ordinal(scope: Record, kind: str, value: str) -> int | None:
    return next((i for i, row in enumerate(scope[kind], 1) if row["value"] == value), None)


def experiment(db: sqlite3.Connection, scope: Record, index: int) -> tuple[Record, Record]:
    chosen = item(scope, "runs", index)
    plan, entry = records.load(db, chosen["value"])
    require(
        chosen["binding"] == digest([records.plan_digest(plan), entry["submission_digest"]]),
        "SHARE_CHANGED",
        3,
    )
    return plan, entry


def pick(row: Record, *keys: str) -> Record:
    return {k: row[k] for k in keys}


def byte_count(value: int | None) -> int | str | None:
    require(value is None or type(value) is int, "LOCAL_UNAVAILABLE", 3)
    return str(value) if value is not None and value >= 2**53 else value


def projects(db: sqlite3.Connection, cat: Catalog, scope: Record, args: Record) -> Record:
    rows = []
    for i, row in enumerate(scope["projects"], 1):
        require(
            grants.binding(db, cat, "projects", row["value"]) == row["binding"], "SHARE_CHANGED", 3
        )
        data = workspace.stored(cat.home, "projects", row["value"])
        require(digest(data) == row["binding"], "SHARE_CHANGED", 3)
        files = data["files"]
        rows.append(
            dict(project=i, files=len(files), python_files=sum(p.endswith(".py") for p in files))
        )
    return slice_page(rows, args)


def nodes(db: sqlite3.Connection, cat: Catalog, scope: Record, name: str, args: Record) -> Record:
    indexes = range(1, len(scope["hosts"]) + 1) if name == "list_hosts" else [args["host"]]
    rows = []
    for index in indexes:
        chosen = item(scope, "hosts", index)
        key = chosen["value"]
        require(grants.binding(db, cat, "hosts", key) == chosen["binding"], "SHARE_CHANGED", 3)
        number = next(i for i, h in enumerate(cat.nodes, 1) if h.id == key)
        if name == "get_connectivity":
            history = connections.history(db, key)
            return dict(
                host=index,
                mode=cat.nodes[number - 1].mode,
                history=history["state"],
                current="UNKNOWN",
                **pick(history, "last_ok", "last_failed", "failures", "limited"),
            )
        node = views.node(db, cat, number, key, {}, None, [])
        registration = input_review.registration(db, cat, key)
        require(
            registration and grants.binding(db, cat, "hosts", key) == chosen["binding"],
            "SHARE_CHANGED",
            3,
        )
        assert registration is not None
        environments = registration["environments"]
        if name == "list_environments":
            observed = (
                {row["name"]: row for row in node["environments"]} if not node["error"] else {}
            )
            for i, decl in enumerate(environments, 1):
                env = observed.get(decl["name"], {})
                state = (
                    "ERROR"
                    if env.get("error")
                    else "DECLARED"
                    if not env.get("fingerprint")
                    else "FRESH"
                    if node["survey_fresh"]
                    else "STALE"
                )
                rows.append(
                    dict(
                        host=index,
                        environment=i,
                        status=state,
                        cooperative=decl["cooperative"],
                        python=env.get("python")
                        if matches(menus.VERSION, env.get("python"))
                        else None,
                        torch=env.get("torch")
                        if matches(menus.VERSION, env.get("torch"))
                        else None,
                        observed_at=node["survey_at"] if state != "DECLARED" else None,
                    )
                )
            return slice_page(rows, args)
        observation = access.latest(db, key, "system") if node["observed_at"] else None
        gpus = observation["body"].get("gpus") if observation else None
        rows.append(
            dict(
                host=index,
                binding_current=node["configured"],
                transport_after_failure=requalification.newer_success(
                    node, connections.history(db, key)
                ),
                identity_changes=node["identity_changes"],
                **pick(node, "state", "observed_at", "failed_at", "cpu", "memory_mib"),
                previous_success_at=node["last_success_at"],
                gpu_count=len(node["cards"])
                if type(gpus) is list and not node["gpu_error"]
                else None,
                environment_count=len(environments),
                resource_count=len(registration["resources"]),
            )
        )
    if name == "get_host":
        return dict(item=rows[0])
    return slice_page(rows, args)


def status(
    db: sqlite3.Connection, home: Path, scope: Record, index: int, plan: Record, entry: Record
) -> Record:
    row = records.describe(plan, entry)
    project = ordinal(scope, "projects", row["project"])
    if project is not None and (
        item(scope, "projects", project)["binding"] != project_scope.associated(db, home, plan)
    ):
        project = None
    return dict(
        run=index,
        host=ordinal(scope, "hosts", row["placement"]["host"]),
        project=project,
        **pick(row, "phase", "execution", "created_at", "observed_at", "observation", "held"),
        reconcile=limits.uncertain(entry, state.now().isoformat()),
    )


def results(db: sqlite3.Connection, scope: Record, indexes: list[int], *, single: bool) -> Record:
    require(scope["metrics"] and len(set(indexes)) == len(indexes), "INVALID_ARGUMENTS", 3)
    details = []
    items = []
    for i in indexes:
        plan, entry = experiment(db, scope, i)
        decision, report = sharing.report(db, entry, True)
        values = report.get("values", {})
        samples = values.get("samples")
        valid_count = type(samples) is int and 0 < samples <= 2**53 - 1
        items.append(
            dict(
                run=i,
                status=decision,
                scores=report.get("scores", {}),
                split=values.get("split"),
                samples=samples if valid_count else None,
            )
        )
        contract = plan["contract"]
        aligned = {k: values[k] for k in ("task", "split", "samples") if k in values}
        aligned.update(report.get("scores", {}))
        summary = (
            dict(
                source=report["source"],
                values=aligned,
                origin="summary",
                format="json",
                warnings=[],
            )
            if report
            else None
        )
        details.append(
            dict(
                run=i,
                execution=entry["phase"],
                project=plan["settings"]["project"],
                project_scope=project_scope.original(db, plan),
                settings=plan["settings"],
                references=contract["references"],
                snapshot=plan["snapshot"],
                environment_sha256=(contract["env"] or {}).get("fingerprint"),
                metrics=summary,
                logs=dict(stdout=dict(samples=[])),
            )
        )
    if single:
        return dict(item=items[0])
    info = comparison.summary(details)
    # The shared schema discloses neither registration evidence nor its availability.
    warnings = [
        "DIFFERENT_PROJECT" if w in ("DIFFERENT_REGISTRATION", "REGISTRATION_UNKNOWN") else w
        for w in info["warnings"]
    ]
    if any(row["status"] != "REPORTED" for row in items):
        warnings.append("SCORES_UNAVAILABLE")
    if not all(any(ref["kind"] == "dataset" for ref in row["references"]) for row in details):
        warnings.append("NO_DATASET_EVIDENCE")
    rows = [
        dict(**pick(row, "field", "values", "rate"), deltas=None if warnings else row["deltas"])
        for row in info["rows"]
        if row["field"] in briefs.FIELDS
    ]
    return dict(
        items=items,
        warnings=warnings,
        rows=rows,
        **pick(info, "snapshots_match", "environments_match"),
    )


def logs(db: sqlite3.Connection, cat: Catalog, entry: Record, args: Record) -> Record:
    stream = args["stream"]
    page = logbook.page(db, entry, stream, cat.blocked)
    cursor = entry["copies"].get(stream, {})
    files = (entry["status"] or {}).get("files", [])
    limited = args.get("limit", 8)
    samples = []
    for raw in page["samples"]:
        safe = {k: v for k, v in raw.items() if k in menus.LOG_FIELDS and briefs.number(k, v)}
        if safe:
            samples.append(safe)
    return dict(
        run=args["run"],
        stream=stream,
        offset=cursor.get("offset", 0),
        verified=bool(cursor.get("verified")),
        synced_at=cursor.get("synced_at"),
        pending=page["pending"],
        limited=page["limited"] or len(samples) > limited,
        truncated=next((f["truncated"] for f in files if f["name"] == stream), None),
        samples=samples[-limited:],
    )


def query(home: Path, scope: Record, name: str, args: Record) -> Record:
    if name == "scope":
        return pick(grants.summary(scope), "metrics", "logs", "prepare", "request") | {
            k: len(scope[k]) for k in ("runs", "hosts", "projects")
        }
    if name == "get_logs":
        require(args["run"] in scope["logs"], "NOT_SHARED", 3)
    cat = Catalog(home)
    with offline.view(home) if scope["runs"] else offline.calls(home) as db:
        if name == "list_projects":
            return projects(db, cat, scope, args)
        if name in ("list_hosts", "get_host", "list_environments", "get_connectivity"):
            return nodes(db, cat, scope, name, args)
        if name == "get_comparison":
            return results(db, scope, args["runs"], single=False)
        if name == "get_metrics":
            return results(db, scope, [args["run"]], single=True)
        if name in ("list_experiments", "list_sync_tasks"):
            start = args.get("offset", 0)
            end = start + args.get("limit", 4)
            rows = []
            tasks = sync_tasks.inventory(db) if name == "list_sync_tasks" else None
            for index in range(start + 1, min(end, len(scope["runs"])) + 1):
                plan, entry = experiment(db, scope, index)
                if name == "list_sync_tasks":
                    require(tasks is not None, "LOCAL_UNAVAILABLE", 3)
                    progress = sync_tasks.progress(sync_tasks.objects(cat, entry, tasks))
                    progress["pending_bytes"] = byte_count(progress["pending_bytes"])
                    rows.append(dict(run=index, progress=progress))
                else:
                    rows.append(status(db, home, scope, index, plan, entry))
            return dict(items=rows, next_offset=end if end < len(scope["runs"]) else None)
        index = args["run"]
        plan, entry = experiment(db, scope, index)
        if name == "get_logs":
            return logs(db, cat, entry, args)
        if name == "list_artifacts":
            tasks = sync_tasks.inventory(db)
            require(tasks is not None, "LOCAL_UNAVAILABLE", 3)
            outputs = sync_tasks.objects(cat, entry, tasks)
            return slice_page(
                [
                    dict(
                        object=i,
                        bytes=byte_count(f["bytes"]),
                        **pick(
                            f,
                            "kind",
                            "state",
                            "offset",
                            "saved",
                            "verified",
                            "truncated",
                            "synced_at",
                        ),
                    )
                    for i, f in enumerate(outputs, 1)
                ],
                args,
            )
        if name == "get_attempt":
            row = records.describe(plan, entry)
            events = (entry["status"] or {}).get("events", [])
            timing = launch_view.milestones(events)
            return dict(
                item=dict(
                    run=index,
                    original_only=True,
                    exit_code=row["code"],
                    **pick(row, "observed_at", "observation"),
                    cancellation_requested=bool(entry["cancel"]),
                    **pick(timing, "started_at", "process_seconds", "clock_reversed"),
                    finished_at=events[-1]["at"]
                    if events and row["phase"] in records.DONE
                    else None,
                )
            )
        require(name == "get_experiment", "UNKNOWN_TOOL", 3)
        manifest = plan["contract"]["inputs"]["manifest"]
        return dict(
            item=status(db, home, scope, index, plan, entry),
            **pick(plan["settings"], "cpu", "memory_mib", "seconds"),
            gpu_count=len(plan["placement"]["devices"]),
            files=len(manifest["files"]),
            source_bytes=manifest["bytes"],
        )
