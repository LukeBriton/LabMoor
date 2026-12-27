"""Read-only projections for offline inspection, the CLI and authenticated workbench."""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta
from pathlib import Path

from .. import __version__, capabilities, state
from ..execution import codec
from ..private import Problem, Record, digest, require
from ..scheduling import spec, store
from . import (
    access,
    compatibility,
    connections,
    control,
    deployment,
    input_review,
    launch_view,
    limits,
    logbook,
    matrix_design,
    measurement,
    monitor,
    offline,
    organization,
    planning,
    progress,
    project_scope,
    provenance,
    readmission,
    records,
    registration,
    requalification,
    resource_book,
    results,
    route_recovery,
    storage,
    storage_budget,
    sync_tasks,
    telemetry,
    templates,
    usage,
    workspace,
)
from . import protocol as wire
from .exposure import Catalog, code, device, ref


def fresh(at: str | None, limit: int) -> bool:
    return bool(at and 0 <= (state.now() - spec.timestamp(at)).total_seconds() < limit)


def version(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,4}(?:\+cu\d+|\+cpu)?", value):
        return value
    return None


def environment(
    cat: Catalog, key: str, spec: Record, found: Record | None, runtime: Record | None
) -> Record:
    row = dict(
        name=cat.title(key),
        cooperative=spec["cooperative"],
        kind=None,
        error=storage.issue(found["error"]) if found and not found["ok"] else None,
        fingerprint=None,
        python=None,
        torch=None,
        packages=None,
        shared=None,
        runtime=None,
        drift=False,
    )
    if found and found["ok"]:
        result = found["result"]
        item = result["evidence"]
        conda = item["conda"]
        fingerprint = result["fingerprint"]
        codec.sha(fingerprint)
        torch = next(
            (
                v.split("-")[1]
                for v in item["core"]
                if re.fullmatch(r"torch-[0-9][0-9.+a-z]*\.dist-info", v)
            ),
            None,
        )
        row.update(
            kind="Conda" if conda else "Python",
            packages=conda["count"] if conda and type(conda["count"]) is int else None,
            shared=len(item["shared"]),
            python=version(item["version"].removeprefix("python")),
            torch=version(torch.removesuffix(".dist") if torch else None),
            fingerprint=fingerprint,
        )
        if runtime:
            row["drift"] = runtime["fingerprint"] != fingerprint
            if not row["drift"]:
                row["runtime"] = runtime
    return row


def node(
    db: sqlite3.Connection,
    cat: Catalog,
    idx: int,
    name: str,
    previous: dict[tuple[str, str], Record],
    past: list[limits.Allocation] | None,
    holds: list[Record],
    *,
    assessment: planning.Review | None = None,
    operator_check: tuple[Record, Record] | None = None,
    receipts: dict[str, Record] | None = None,
) -> Record:
    row: Record = dict(
        inspection=None,
        last_receipt=None,
        identity_changes=[],
        readmission=None,
        transport_after_failure=False,
        key=ref("node", name),
        number=idx,
        configured=False,
        state="UNKNOWN",
        error=None,
        history=[],
        registration=None,
        last_success_at=None,
        previous=None,
        past_run=None,
        failed_at=None,
        observed_at=None,
        gpu_error=None,
        cpu=None,
        memory_mib=None,
        cards=[],
        driver_cuda=None,
        runner=None,
        retention=None,
        measurement=None,
        storage=None,
        budget=None,
        environments=[],
        resources=[],
        survey_at=None,
        survey_fresh=False,
        survey_error=None,
    )
    try:
        profile = workspace.host_profile(cat.home, name)
        target = profile["target"]
        row["configured"] = True
        install = None
        if profile["install"]:
            install = deployment.load(db, profile["install"])
            require(install["binding"] == profile["binding"], "DEPLOYMENT_CHANGED", 3)
            row["runner"] = dict(
                version=install["version"],
                max_cpu=deployment.CPU_LIMITS.get(install["version"]),
                max_gpu=deployment.GPU_LIMITS.get(install["version"]),
                max_memory_mib=deployment.MEMORY_LIMITS.get(install["version"]),
                max_seconds=deployment.TIME_LIMITS.get(install["version"]),
                state=install["state"],
                verified_at=install["installed_at"],
                sha256=install["target"]["runner"],
                cooperative=install["target"]["cooperative"],
            )
            row["inspection"] = requalification.inspection(
                cat.home, cat.nodes[idx - 1], install, operator_check
            )
            row["last_receipt"] = (receipts or {}).get(profile["install"])
            row["identity_changes"] = requalification.conflicts(db, install)
            if past is not None:
                group = spec.capacity_group(cat.nodes[idx - 1].address)
                boot = install["node"]["boot"]
                policies = (
                    assessment.storage.policies
                    if assessment is not None
                    else storage_budget.history(db, home=cat.home)
                )
                limit, source = storage_budget.setting(
                    policies, name, profile["binding"], group, {boot}
                )
                row["budget"] = limits.overview(name, group, boot, past, holds, limit=limit)
                row["budget"]["limit_source"] = source
                row["measurement"] = usage.scope(
                    install, profile, name, bool(row["identity_changes"]), past
                )
            stored = access.latest(db, name, "retained")
            if stored:
                row["retention"] = usage.display(stored, install, past)
        system = access.latest(db, name, "system")
        if system and system["binding"] == profile["binding"]:
            info = system["body"]
            tools = info.get("tools") or []
            category = code(tools[0]["category"]) if tools else None
            if system["error"]:
                prior = monitor.history(db, cat, name, profile["binding"])
                row.update(
                    state="UNREACHABLE",
                    error=code(system["error"]),
                    failed_at=system["at"],
                    previous=prior,
                    last_success_at=prior["at"] if prior else None,
                )
            else:
                current = fresh(system["at"], planning.SYSTEM_AGE)
                cards = monitor.screen(
                    cat,
                    info,
                    holds if past is not None else None,
                    current,
                    install,
                )
                for card, raw in zip(cards, info.get("gpus") or [], strict=True):
                    card["driver"] = version(raw["driver"])
                row.update(
                    state="FRESH" if current else "STALE",
                    last_success_at=system["at"],
                    observed_at=system["at"],
                    cpu=info.get("cpu"),
                    memory_mib=info.get("memory_mib"),
                    driver_cuda=version(info.get("driver_cuda")),
                    gpu_error=category if category != "OK" else None,
                    cards=cards,
                )
        survey = access.latest(db, name, "survey")
        report: Record = {}
        if survey and survey["binding"] == profile["binding"]:
            row.update(survey_at=survey["at"], survey_error=code(survey["error"]))
            if not survey["error"] and survey["body"]["scope"] == digest(target):
                report = survey["body"]["report"]
                row["survey_fresh"] = fresh(survey["at"], planning.SURVEY_AGE)
                row["storage"] = storage.summary(target, report)
                if install is not None:
                    current_changes = requalification.changes(install, report)
                    row["identity_changes"] = list(
                        dict.fromkeys(current_changes + row["identity_changes"])
                    )
        if row["identity_changes"]:
            row["runner"]["state"] = "DRIFT"
            row["readmission"] = readmission.diagnose(db, cat.home, name, profile)
            for card in row["cards"]:
                card["available_mib"] = None
                card["issues"].append("DEPLOYMENT_DRIFT")
        for k, env in target["environments"].items():
            if cat.clean(k):
                row["environments"].append(
                    environment(
                        cat, k, env, report.get("environments", {}).get(k), previous.get((name, k))
                    )
                )
        for k in target["resources"]:
            if cat.clean(k):
                item = report.get("resources", {}).get(k)
                row["resources"].append(
                    dict(
                        name=k,
                        observed=bool(item and item["ok"]),
                        error=storage.issue(item["error"]) if item and not item["ok"] else None,
                    )
                )
    except (Problem, OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        row.update(
            state="UNKNOWN", error=code(exc.code) if isinstance(exc, Problem) else "UNAVAILABLE"
        )
    return row


def runtime(ready: Record) -> Record:
    cards = wire.cards(ready["gpu"])
    gpu = cards[0] if cards else None
    result = dict(
        python=".".join(str(v) for v in ready["python"]),
        torch=version(gpu["torch"])
        if gpu
        else next((version(p["version"]) for p in ready["packages"] if p["name"] == "torch"), None),
        cuda=version(gpu["cuda"]) if gpu else None,
        driver_api=gpu["driver_api"] if gpu else None,
        device_mib=gpu["total_mib"] if gpu else None,
        checked=device(gpu["uuid"]) if gpu else None,
        result=gpu["integer_result"] if gpu else None,
    )
    if len(cards) > 1:
        result["devices"] = [
            dict(**device(c["uuid"]), total_mib=c["total_mib"], result=c["integer_result"])
            for c in cards
        ]
    return result


def recovery_error(
    db: sqlite3.Connection, home: Path, plan: Record, checked: dict[str, str | None]
) -> str | None:
    """A hint scoped to one dashboard read. Operations always check again."""
    try:
        item = deployment.load(db, plan["deployment"])
        deployment.association(plan, item)
        key = digest(item)
        if key not in checked:
            try:
                deployment.recovery_target(home, db, item)
                checked[key] = None
            except Problem as exc:
                checked[key] = code(exc.code)
        return checked[key]
    except Problem as exc:
        return code(exc.code)
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return "UNAVAILABLE"


def summary(
    db: sqlite3.Connection,
    cat: Catalog,
    plan: Record,
    entry: Record,
    checked: dict[str, str | None],
) -> Record:
    row = records.describe(plan, entry)
    row["error"] = code(row["error"])
    row["placement"] = cat.placement(row["placement"])
    row["group"] = cat.title(row["group"])
    row["project"] = cat.title(row["project"])
    row["project_scope"] = project_scope.historical(db, cat, plan)
    settings = plan["settings"]
    status = entry["status"] or {}
    events = status.get("events", [])
    submitted = records.addressable(entry)
    if "refusal" in entry:
        row["reconciled"] = True
    problem = recovery_error(db, cat.home, plan, checked) if submitted else None
    row.update(
        context=progress.context(cat, plan),
        observed_seconds=progress.duration(row),
        cpu=settings["cpu"],
        memory_mib=settings["memory_mib"],
        seconds=settings["seconds"],
        environment=cat.title(settings["environment"]) if settings["environment"] else None,
        accepted_at=next((e["at"] for e in events if e["kind"] == "accepted"), None),
        attempt_stage=status.get("phase") or entry["phase"],
        automatic_retries=0,
        can_retry=entry["phase"] in ("FAILED", "CANCELLED", "REJECTED")
        and provenance.sealed(plan, entry)
        and cat.settings(settings) is not None,
        retry_of=plan.get("retry_of"),
        **launch_view.milestones(events),
        finished_at=events[-1]["at"] if events and row["phase"] in records.DONE else None,
        recovery_error=problem,
        needs_check=row["held"] and (problem is not None or limits.uncertain(entry, codec.now())),
        can_recover=submitted and not problem,
        can_cancel=False,
        verified=sum(int(v["verified"]) for v in entry["copies"].values()),
    )
    try:
        control.cancellable(plan, entry)
        row["can_cancel"] = row["can_recover"]
    except Problem:
        pass
    return row


def preview(
    cat: Catalog, plan: Record, *, at: str | None = None, review_error: str | None = None
) -> Record:
    at = at or codec.now()
    choices = []
    for row in plan["choice"]["candidates"]:
        obs = row["observed"]
        room = row.get("budget")
        # An actionable plan retains the original blocked alternatives for exact
        # approval replay. Without a surveyed boot, their holds may miss aliases.
        available = row["available"]
        if plan["ready"] and row["status"] == "BLOCKED" and "SURVEY_STALE" in row["blocked"]:
            available = dict(cpu=None, memory_mib=None)
        choices.append(
            dict(
                host=ref("node", row["host"]),
                status=row["status"],
                blocked=[code(k) for k in row["blocked"]],
                waiting=[code(k) for k in row["waiting"]],
                available=available,
                observed_at=row["observed_at"],
                fresh_until=row["fresh_until"],
                held=len(row["reservations"]),
                budget=dict(
                    storage=room["storage"],
                    remaining=room["remaining"],
                    limit=room["limit"],
                    requested=room["requested"],
                    shortfall=max(0, room["storage"] + room["requested"] - room["limit"]),
                    gpu_held=room["gpu_held"],
                    gpu_total=room["gpu_total"],
                    gpu_limit=room["gpu_limit"],
                    extended=room["extended"],
                    short_seconds=room["short_seconds"],
                )
                if room
                else None,
                target=cat.placement(row["target"]),
                devices=[
                    dict(
                        **device(g["uuid"]),
                        free_mib=g.get("reported_free_mib", g["free_mib"]),
                        reserved_mib=g.get("shared", {}).get("reserved_mib"),
                        available_mib=g["free_mib"]
                        if not g.get("issues") or "shared" in g
                        else None,
                        total_mib=g["total_mib"],
                        utilization=g.get("utilization"),
                        issues=[code(v) for v in g.get("issues", [])],
                        selected=g["uuid"].lower() in row["target"]["devices"],
                    )
                    for g in obs.get("gpus") or []
                ],
            )
        )
    contract = plan["contract"] or {}
    env = contract.get("env")
    manifest = contract.get("inputs", {}).get("manifest") or plan.get("waiting_manifest")
    prior = plan.get("prior")
    deadline = planning.review_until(plan)
    baseline = None
    if prior:
        baseline = dict(
            source=prior["source"],
            changed=prior["source"]["snapshot"] != plan["snapshot"],
            different_inputs=prior["inputs"] != plan["input_identity"],
            different_environment=prior["environment"] != (env["fingerprint"] if env else None)
            if plan["ready"]
            else None,
            placement=cat.placement(prior["placement"]),
        )
    return dict(
        id=plan["id"],
        organization=organization.initial(),
        retry_of=plan.get("retry_of"),
        confirm=records.plan_digest(plan),
        run=plan["run"],
        attempt=plan["attempt"],
        settings=cat.settings(plan["settings"]),
        baseline=baseline,
        variant=plan.get("variant"),
        **({"matrix": matrix_design.link(plan)} if "matrix" in plan else {}),
        previous_plan=plan.get("previous_plan"),
        local_source=provenance.reference(plan, True) if provenance.local(plan) else None,
        expired=not provenance.local(plan) and plan["expires"] <= at,
        created=plan["created"],
        expires=plan["expires"],
        ready=plan["ready"],
        review_until=deadline,
        review_error=review_error,
        can_launch=bool(plan["ready"] and not review_error and plan["created"] <= at < deadline),
        snapshot=plan["snapshot"],
        input=plan["input_identity"],
        placement=cat.placement(plan["placement"]),
        choices=choices,
        reason=plan["choice"]["selection_reason"],
        bytes=manifest["bytes"] if manifest else None,
        environment=env["fingerprint"] if env else None,
        cooperative=bool(env and env["cooperative"]),
        cost=records.cost(plan) if plan["ready"] else None,
        references=[
            dict(name=cat.title(r["name"]), kind=r["kind"], identity=r["identity"])
            for r in contract.get("references", [])
        ],
    )


def next_change(
    at: str, nodes: list[Record], runs: list[Record], plans: list[Record], imports: list[Record]
) -> str | None:
    """Next time-based change in local projections. Never requests a remote update."""
    limits = [p[k] for p in plans if not p["local_source"] for k in ("expires", "review_until")]
    limits.extend(p["expires"] for p in imports)

    def add(stamp: str, age: int) -> None:
        limits.append((spec.timestamp(stamp) + timedelta(seconds=age)).isoformat())

    for host in nodes:
        if host["state"] == "FRESH":
            add(host["observed_at"], planning.SYSTEM_AGE)
        if host["survey_fresh"]:
            add(host["survey_at"], planning.SURVEY_AGE)
        if (host.get("readmission") or {}).get("eligible"):
            limits.append(host["readmission"]["expires"])
    for row in runs:
        if row["held"] and row["observation"] == "FRESH":
            add(row["observed_at"], records.STATUS_AGE)
    return min((str(t) for t in limits if t > at), default=None)


QUEUE_SCOPES = ("active", "local", "ready", "waiting", "recheck", "blocked", "expired")
QUEUE_SIZE = 25


def plan_counts(
    db: sqlite3.Connection,
    cat: Catalog,
    at: str,
    query: Record | None,
    focus: str | None,
    notes: organization.Index | None,
    review: planning.Review,
) -> Record:
    if focus is not None:
        codec.uuid(focus)
    if query is None:
        query = dict(scope="active", page=0, project=None, priority=None)
    codec.fields(query, "scope page project priority")
    codec.integer(query["page"], 0, 1000000)
    if query["priority"] is not None:
        codec.integer(query["priority"], -1, 1)
    project = query["project"]
    if project is not None:
        require(
            isinstance(project, str) and 1 <= len(project) <= 48 and cat.clean(project),
            "INVALID_PROJECT",
            3,
        )
    scope = query["scope"]
    require(scope in QUEUE_SCOPES, "INVALID_QUEUE_SCOPE", 3)
    counts = dict.fromkeys(QUEUE_SCOPES, 0)
    # open_plans is newest first. Sort compact references, not full plan bodies.
    ranked: list[tuple[int, str, str | None]] = []
    pinned = None
    next_at = None
    for plan in records.open_plans(db):
        issue = None
        recheck = False
        if provenance.local(plan):
            state_name = "local"
        elif plan["expires"] <= at:
            state_name = "expired"
        else:
            deadline = planning.review_until(plan)
            for limit in (plan["created"], deadline, plan["expires"]):
                if limit > at and (next_at is None or limit < next_at):
                    next_at = limit
            issue = review.issue(plan)
            if issue or (plan["ready"] and not plan["created"] <= at < deadline):
                state_name = "waiting"
                recheck = True
                counts["recheck"] += 1
            else:
                status = plan["choice"]["candidates"][0]["status"]
                state_name = {"ELIGIBLE": "ready", "WAITING": "waiting", "BLOCKED": "blocked"}[
                    status
                ]
        key = plan["id"]
        counts[state_name] += 1
        if state_name != "expired":
            counts["active"] += 1
            if key == focus:
                pinned = (key, issue)
        if not (
            scope == state_name
            or (scope == "active" and state_name != "expired")
            or (scope == "recheck" and recheck)
        ):
            continue
        priority = organization.lookup(notes, "plan", key)["priority"]
        if query["priority"] is not None and priority != query["priority"]:
            continue
        if project is not None and (
            plan["settings"]["project"] != project or cat.settings(plan["settings"]) is None
        ):
            continue
        ranked.append((priority, key, issue))
    ranked.sort(key=lambda row: -row[0])
    last = max(0, (len(ranked) - 1) // QUEUE_SIZE)
    page = min(query["page"], last)
    start = page * QUEUE_SIZE

    def show(key: str, problem: str | None) -> Record:
        return dict(
            preview(cat, records.plan(db, key), at=at, review_error=problem),
            organization=organization.lookup(notes, "plan", key),
        )

    plans = [show(key, problem) for _, key, problem in ranked[start : start + QUEUE_SIZE]]
    focused = show(*pinned) if pinned and all(p["id"] != focus for p in plans) else None
    return dict(
        plans=plans,
        counts=counts,
        next_at=next_at,
        focused=focused,
        page=dict(
            page=page,
            count=len(ranked),
            last=last,
            scope=scope,
            priority=query["priority"],
            project=project,
        ),
    )


def sync_totals(rows: list[Record]) -> Record:
    return {
        key: sum(row["sync"][key] for row in rows)
        for key in (
            "total",
            "verified",
            "indexed",
            "unavailable",
            "partial",
            "pending",
            "saved",
            "verified_bytes",
            "pending_bytes",
            "unknown_sizes",
        )
    }


def project_groups(projects: list[Record], rows: list[Record]) -> list[Record]:
    """Current registrations first, then previously used sources, newest Run first."""
    active = {p["project_scope"]: p["name"] for p in projects if p["project_scope"]}
    grouped: dict[str, list[Record]] = {key: [] for key in active}
    for row in rows:
        if key := row["project_scope"]:
            grouped.setdefault(key, []).append(row)
    return [
        dict(
            project_scope=key,
            name=active[key] if key in active else runs[0]["project"],
            current=key in active,
            latest=runs[0]["run"] if runs else None,
            runs=len(runs),
            held=sum(r["held"] for r in runs),
            needs_check=sum(r["needs_check"] for r in runs),
            sync=sync_totals(runs),
        )
        for key, runs in grouped.items()
    ]


def index(home: Path, *, queue: Record | None = None, focus: str | None = None) -> Record:
    cat = Catalog(home)
    checked: dict[str, str | None] = {}
    rows = []
    previous: dict[tuple[str, str], Record] = {}
    history: dict[str, dict[tuple[str, str | None, bool], Record]] = {}
    past_runs: dict[str, Record] = {}
    uses: resource_book.Uses = {}
    receipts: dict[str, Record] = {}
    at = codec.now()
    with records.browse(home) as db:
        past: list[limits.Allocation] | None
        try:
            past = limits.installed(db, home=home)
            holds = store.queue_holds(db, "p01-cache")
        except (Problem, OSError, ValueError, KeyError, TypeError, AttributeError):
            # Never substitute zero historical usage when part of the ledger cannot be checked.
            past = None
            holds = []
        notes = organization.read(db, cat)
        tasks = sync_tasks.inventory(db)
        for run in records.keys(db):
            plan, entry = records.load(db, run)
            if past is not None and entry["phase"] != "NOT_SENT":
                past.append(limits.charge(plan, entry))
                if entry["phase"] in records.HELD:
                    holds.append(records.reservation(plan, entry))
            rows.append(summary(db, cat, plan, entry, checked))
            rows[-1]["heartbeat"] = progress.heartbeat(db, cat, entry)
            resource_book.remember(uses, plan, rows[-1])
            observed = rows[-1]["observed_at"]
            if observed and observed > receipts.get(plan["deployment"], {}).get("at", ""):
                receipts[plan["deployment"]] = dict(at=observed, run=run)
            rows[-1]["organization"] = organization.lookup(notes, "run", run)
            rows[-1]["sync"] = sync_tasks.progress(sync_tasks.objects(cat, entry, tasks))
            env = plan["contract"]["env"]
            ready = (entry["status"] or {}).get("ready")
            if not ready:
                continue
            node_key = rows[-1]["placement"]["host"]
            if node_key not in past_runs and (admitted := monitor.admitted(cat, plan)):
                past_runs[node_key] = admitted
            observed = runtime(ready)
            launch_view.remember(history, rows[-1], plan["contract"], observed)
            if env:
                key = plan["placement"]["host"], plan["settings"]["environment"]
                previous.setdefault(
                    key,
                    dict(
                        **observed,
                        fingerprint=env["fingerprint"],
                        at=rows[-1]["ready_at"],
                        run=run,
                        released=rows[-1]["started_at"] is not None,
                    ),
                )
        checks = requalification.recent(db, home)
        assessment = planning.Review(cat.home, db, at, past=past)
        nodes = [
            node(
                db,
                cat,
                i,
                h.id,
                previous,
                past,
                holds,
                assessment=assessment,
                operator_check=checks.get(h.id),
                receipts=receipts,
            )
            for i, h in enumerate(cat.nodes, 1)
        ]
        paths = connections.summary(db, cat.nodes)
        for path, item in zip(paths["nodes"], nodes, strict=True):
            item["connection"] = path
            item["transport_after_failure"] = requalification.newer_success(item, path)
            if item["error"] == "IDENTITY_UNVERIFIED":
                item["past_run"] = past_runs.get(item["key"])
                item["history"] = list(history.get(item["key"], {}).values())
                item["failed_at"] = path["last_failed"]
                item["registration"] = input_review.registration(db, cat, cat.host(item["key"]))
        resources = resource_book.listing(db, cat, uses)
        saved_templates = templates.listing(db, cat)
        imports = registration.listing(db, cat, at)
        projects = project_scope.visible(db, cat)
        window = plan_counts(db, cat, at, queue, focus, notes, assessment)
        plans, totals, next_draft = window["plans"], window["counts"], window["next_at"]
    counts = dict(
        running=0,
        starting=0,
        waiting=0,
        completed=0,
        failed=0,
        uncertain=0,
        cancelled=0,
        blocked=0,
        ready=0,
    )
    for name in ("ready", "waiting", "blocked"):
        counts[name] = totals[name]
    for item in rows:
        status = item["execution"]
        if item["needs_check"]:
            counts["uncertain"] += 1
        else:
            counts[
                {
                    "RUNNING": "running",
                    "STARTING": "starting",
                    "SUCCEEDED": "completed",
                    "FAILED": "failed",
                    "CANCELLED": "cancelled",
                    "REJECTED": "failed",
                    "NOT_SENT": "blocked",
                }.get(status, "uncertain")
            ] += 1
    change = next_change(at, nodes, rows, plans, imports)
    if next_draft is not None and (change is None or next_draft < change):
        change = next_draft
    return dict(
        at=at,
        controller_version=__version__,
        controller_tag=compatibility.identity(home)[:16],
        compatibility=capabilities.local(home),
        organization_available=notes is not None,
        fleet=monitor.totals(nodes),
        sync_available=tasks is not None,
        sync=sync_totals(rows),
        next_change=change,
        queue=totals,
        queue_page=window["page"],
        focused_plan=window["focused"],
        connections=paths,
        imports=imports,
        resources=resources,
        nodes=nodes,
        runs=rows,
        projects=projects,
        project_groups=project_groups(projects, rows),
        templates=saved_templates,
        counts=counts,
        plans=plans,
        defaults=workspace.defaults("", [], "", []),
    )


def review(cat: Catalog, decision: Record) -> Record:
    req = decision["request"]
    detail = req["details"]
    shown = dict(
        operation=req["operation"],
        host=ref("node", req["host"]),
        expires=decision["expires"],
        actions=req["actions"],
        attempt=req["recovery"],
        run=detail.get("run"),
        names=[cat.title(r["name"]) for r in detail.get("reads", [])],
        scope=req["scope"],
        plan=preview(cat, detail["plan"]) if "plan" in detail else None,
    )
    if req["operation"] == "launch":
        contract = detail["plan"]["contract"]
        shown["runtime_limit_seconds"] = contract["inputs"]["seconds"] or None
        if contract["gpu"] and contract.get("runner") in wire.BUDGET_RUNNERS:
            cards = wire.cards(contract["gpu"])
            policies = [
                dict(
                    max_utilization=wire.card_limit(card),
                    shared=card.get("shared"),
                )
                for card in cards
            ]
            if len(cards) == 1:
                shown["gpu_admission"] = policies[0]
            else:
                shown["gpu_admissions"] = [
                    dict(**device(card["uuid"]), **policy)
                    for card, policy in zip(cards, policies, strict=True)
                ]
    if "via" in detail:
        via = detail["via"]
        shown.update(
            route={
                k: via[k]
                for k in ("key", "network", "priority", "primary", "alternate", "deployment")
            }
        )
    if "target" in detail:
        target = detail["target"]
        shown.update(
            resources=[cat.title(k) for k in target["resources"]],
            environments=[cat.title(k) for k in target["environments"]],
            listings=len(target["catalog"]),
        )
    if req["operation"] == "inspect-absence":
        shown.update(
            submit_expires=detail["submit_expires"],
            launch_revoked=detail["launch_revoked"],
            status_checked=detail["status_checked"],
            runner=detail["runner"],
            evidence=detail["evidence"],
            access="one-expired-attempt-read-only",
            releases=False,
        )
    if req["operation"] == "measure":
        shown.update(attempts=len(detail["attempts"]), runner=detail["install"]["target"]["runner"])
        shown["accounting"] = detail["accounting"]
    if req["operation"] == "download":
        item = detail["item"]
        shown["names"] = [cat.title(item["name"])]
        shown["download"] = dict(
            key=detail["key"],
            kind=item["kind"],
            size=item["bytes"],
            offset=detail["offset"],
            sha256=item["sha256"],
            identity=item["identity"],
            pinned=detail["source"] is not None,
            protocol=detail["version"],
            command=detail["command"],
            proof=detail["proof"],
        )
    if "window" in detail:
        shown["window"] = detail["window"]
    return shown


def outputs(cat: Catalog, entry: Record) -> list[Record]:
    return sync_tasks.objects(cat, entry, None)


def reports(
    db: sqlite3.Connection,
    cat: Catalog,
    entry: Record,
    selected: str | None,
    traces: list[Record] | None = None,
) -> tuple[list[Record], Record | None]:
    """Keep sources independent. Never splice log rows into a verified result."""
    names = entry["submission"]["contract"]["inputs"]["outputs"]
    selected_report = None
    choices: list[Record] = []
    for name in names:
        cursor = entry["copies"].get(name, {})
        if (
            not cursor.get("verified")
            or not name.endswith((".json", ".csv"))
            or not cat.clean(name)
        ):
            continue
        report = None
        large = cursor["offset"] > measurement.LIMIT
        if not large:
            raw = results.content(db, entry, name)
            report = telemetry.metric(raw, csv=name.endswith(".csv"))
            if traces is not None and (trace := progress.artifact(entry, name, raw, cat.blocked)):
                traces.append(trace)
        choices.append(
            dict(
                source=name,
                sha256=cursor["sha256"],
                rows=len(report["history"]) if report else 0,
                error="METRIC_LIMIT" if large else None if report else "METRIC_FORMAT",
            )
        )
        if report and (selected == name or (selected is None and selected_report is None)):
            selected_report = dict(**report, source=name, sha256=cursor["sha256"])
    require(selected is None or selected_report is not None, "METRIC_UNAVAILABLE", 3)
    return choices, selected_report


def detail(home: Path, run: str, *, metric: str | None = None) -> Record:
    codec.uuid(run)
    require(metric is None or type(metric) is str, "INVALID_REQUEST")
    cat = Catalog(home)
    with offline.view(home) as db:
        return detail_at(db, cat, run, metric=metric)


def detail_at(db: sqlite3.Connection, cat: Catalog, run: str, *, metric: str | None) -> Record:
    """Use the caller's read snapshot for run, source and registration evidence."""
    plan, entry = records.load(db, run)
    status = entry["status"] or {}
    ready = status.get("ready")
    view = summary(db, cat, plan, entry, {})
    view["organization"] = organization.lookup(organization.read(db, cat), "run", run)
    files = sync_tasks.objects(cat, entry, sync_tasks.inventory(db))
    view["sync"] = sync_tasks.progress(files)
    if not view["can_recover"]:
        for item in files:
            item.update(can_read=False, can_collect=False, can_download=False)
    logs = {}
    traces: list[Record] = []
    for name in wire.LOGS:
        logs[name] = logbook.page(db, entry, name, cat.blocked, diagnose=True, monitor=True)
        traces.append(logs[name].pop("training"))
    sources, metrics = reports(db, cat, entry, metric, traces)
    diagnosis = logs["stderr"].pop("diagnosis", None)
    stages = []
    if metrics:
        stages = measurement.stages([*metrics["history"], metrics["values"]], metrics["source"])
    if not stages:
        stages = measurement.stages(logs["stdout"]["samples"], "stdout")
    events = [
        dict(at=e["at"], kind=e["kind"], digest=e["digest"]) for e in status.get("events", [])
    ]
    env = plan["contract"]["env"]
    preview_data = preview(cat, plan)
    return dict(
        **view,
        source=provenance.reference(plan, provenance.sealed(plan, entry)),
        routes=route_recovery.projection(cat.home, db, plan) if records.addressable(entry) else [],
        baseline=preview_data["baseline"],
        variant=preview_data["variant"],
        can_follow=view["can_recover"]
        and results.followable(entry)
        and view["observation"] == "FRESH",
        files=files,
        logs=logs,
        training=traces,
        diagnosis=diagnosis,
        events=events,
        metrics=metrics,
        metric_sources=sources,
        progress=stages[-1] if stages else None,
        stages=stages,
        settings=preview_data["settings"],
        references=preview_data["references"],
        choices=preview_data["choices"],
        runtime=runtime(ready) if ready else None,
        packages=[
            dict(name=cat.title(p["name"]), version=version(p["version"]))
            for p in ready["packages"]
        ]
        if ready
        else [],
        environment_sha256=env["fingerprint"] if env else None,
        input_review=input_review.review(db, cat, plan, trusted=view["can_recover"]),
        cooperative=bool(env and env["cooperative"]),
        reason=status.get("reason"),
        signal=status.get("signal"),
        pending=status.get("pending", False),
        approval=entry["submission"]["approval"],
        preflight=bool(entry["preflight"]),
        checks=launch_view.checks(plan["contract"], entry),
        source_bytes=preview_data["bytes"],
        runner=plan["contract"]["deployment"],
        input=plan["input_identity"],
        release_at=entry.get("release_at"),
        origin=plan["origin"],
        git=plan["git"],
    )
