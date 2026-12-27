"""Re-use the queue planner, binding actual v3 evidence to a single selected placement."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from functools import cached_property
from pathlib import Path
from types import EllipsisType

from .. import state
from ..execution import codec, controller, ledger
from ..private import Problem, Record, digest, encode, require
from ..scheduling import planner, spec, store
from . import access, bindings, deployment, limits, provenance, records, storage_budget, workspace
from . import protocol as wire

SYSTEM_AGE = 120
SURVEY_AGE = 3600


class _Storage:
    """Share policy and occupancy reads only within one ledger snapshot."""

    def __init__(self, home: Path, db: sqlite3.Connection) -> None:
        self.home = home
        self.db = db
        self.past: list[limits.Allocation] | None | EllipsisType = ...
        self.rooms: dict[str, Record | None] = {}
        self.expired: dict[str, tuple[Record, Record]] = {}

    @cached_property
    def policies(self) -> dict[str, Record]:
        return storage_budget.history(self.db, home=self.home)

    def matches(self, current: Record, budget: Record) -> bool:
        # An omitted snapshot can be loaded lazily. Explicit None means it already failed.
        if self.past is ...:
            try:
                self.past = limits.allocations(self.db, home=self.home)
            except (Problem, OSError, KeyError, TypeError, ValueError, AttributeError, IndexError):
                self.past = None
        if self.past is None:
            return False
        name = current["host"]
        if name not in self.rooms:
            try:
                self.rooms[name] = limits.budget(
                    name,
                    current["capacity_group"],
                    current["boot"],
                    self.past,
                    limit=current["storage_limit"],
                )
            except Problem:
                self.rooms[name] = None
        room = self.rooms[name]
        return room is not None and all(room[k] == budget.get(k) for k in ("storage", "remaining"))


def device_issues(
    card: Record, runner: str | None = None, *, shared: bool = False, threshold: int | None = None
) -> list[str]:
    """Only screen observations. A clean sample has not passed live admission."""
    issues = []
    if not card.get("driver"):
        issues.append("GPU_DRIVER_UNKNOWN")
    if not card.get("total_mib"):
        issues.append("GPU_CAPACITY_UNKNOWN")
    if card.get("free_mib") is None:
        issues.append("VRAM_UNKNOWN")
    elif (
        runner in deployment.BOUNDED
        and card.get("total_mib")
        and card["total_mib"] - card["free_mib"] > wire.LEGACY_USED_MIB
    ):
        issues.append("RUNNER_GPU_LIMIT")
    utilization = card.get("utilization")
    if type(utilization) is not int or not 0 <= utilization <= 100:
        issues.append("GPU_LOAD_UNKNOWN")
    elif utilization > (
        wire.utilization_limit(legacy=runner in deployment.BOUNDED, shared=shared)
        if threshold is None
        else threshold
    ):
        issue = "RUNNER_GPU_LIMIT" if runner in deployment.BOUNDED else "GPU_UTILIZATION"
        if issue not in issues:
            issues.append(issue)
    return issues


def shared_budget(card: Record, install: Record | None, holds: list[Record]) -> Record | None:
    """Never infer permission to share from a remote observation alone."""
    if (
        not install
        or install["version"] not in wire.BUDGET_RUNNERS
        or install["state"] != "VERIFIED"
    ):
        return None
    key = card["uuid"].lower()
    matching = [h for h in holds if any(uuid.lower() == key for uuid in h["devices"])]
    if not matching:
        return None
    target = digest(install["target"])
    reserved = 0
    capacity = card["total_mib"]
    for hold in matching:
        budget = hold.get("vram") or hold.get("vram_by_device", {}).get(key)
        if (
            not budget
            or budget["uuid"] != key
            or budget["deployment"] != target
            or budget["driver"] != card["driver"]
            or budget["total_mib"] != card["total_mib"]
        ):
            return None
        reserved += budget["requested_mib"]
        capacity = min(capacity, budget["capacity_mib"])
    return dict(reserved_mib=reserved, capacity_mib=capacity)


def screen(
    card: Record, install: Record | None, holds: list[Record], *, caps: dict[str, int] | None = None
) -> Record:
    budget = shared_budget(card, install, holds)
    version = install["version"] if install else None
    shared = budget is not None
    original = wire.utilization_limit(legacy=version in deployment.BOUNDED, shared=shared)
    threshold = (
        original if caps is None else caps["shared_utilization" if shared else "gpu_utilization"]
    )
    issues = device_issues(
        card, version, shared=shared, threshold=threshold if version == wire.VERSION else original
    )
    if version in deployment.FROZEN and threshold < original:
        issues.append("RUNNER_UTILIZATION_LIMIT")
    free = card["free_mib"]
    result = dict(card, reported_free_mib=free, issues=issues)
    result.pop("shared", None)
    result.pop("utilization_max", None)
    if version == wire.VERSION and threshold != original:
        result["utilization_max"] = threshold
    if budget:
        result["shared"] = budget
        if free is not None:
            # Live free memory may already reflect some or all of these allocations.
            free = min(free, max(0, budget["capacity_mib"] - budget["reserved_mib"]))
    result["free_mib"] = None if issues else free
    return result


def explain_devices(row: Record, request: Record, holds: list[Record]) -> None:
    if not request["gpu_count"]:
        return
    selected = row["target"]["devices"]
    held = {uuid.lower() for h in holds for uuid in h["devices"]}
    reasons = []
    for card in row["observed"].get("gpus") or []:
        key = card["uuid"].lower()
        issues = list(card["issues"])
        if key in held and "shared" not in card:
            issues.append("GPU_RESERVED")
        free = card["reported_free_mib"]
        if free is not None and free < request["min_free_mib"]:
            issues.append("VRAM_LOW")
        elif (
            "shared" in card
            and card["free_mib"] is not None
            and card["free_mib"] < request["min_free_mib"]
        ):
            issues.append("VRAM_RESERVED")
        card["issues"] = issues
        if key in selected:
            reasons.extend(issues)
    if reasons and "VRAM_UNKNOWN" in row["waiting"]:
        keep = [r for r in row["waiting"] if r != "VRAM_UNKNOWN"]
        row["waiting"] = list(dict.fromkeys([*keep, *reasons]))
    if "VRAM_RESERVED" in reasons:
        row["waiting"] = [
            "VRAM_RESERVED" if item == "VRAM_LOW" else item for item in row["waiting"]
        ]


def _bound(install: Record, name: str, profile: Record, report: Record) -> bool:
    return bool(
        install["state"] == "VERIFIED"
        and install["host"] == name
        and install["target"]["root"] == profile["target"]["root"]
        and install["binding"] == profile["binding"]
        and install["node"] == report["node"]
        and install["target"]["node"] == digest(report["node"])
        and install["target"]["storage"] == digest(report["storage"]["result"]["path"])
        and install["bootstrap"] == digest(deployment.command())
        and deployment.supported(install)
    )


def readiness(
    home: Path,
    db: sqlite3.Connection,
    name: str,
    settings: Record,
    now: str,
    *,
    snapshot: _Storage | None = None,
) -> tuple[Record, Record]:
    host = controller.target(home, name)
    profile = workspace.host_profile(home, name)
    bound = profile["binding"]
    system = access.latest(db, name, "system")
    survey = access.latest(db, name, "survey")
    row: Record = dict(
        host=name,
        profile=host.profile,
        mode=host.mode,
        capacity_group=spec.capacity_group(host.address),
        trusted=True,
        authorized=True,
        isolated=False,
        reachable=None,
        gpu_authorized=True,
    )
    detail: Record = dict(env=None, refs=[], install=None)
    if not system or system["binding"] != bound:
        return dict(row, issue="OBSERVATION_MISSING"), detail
    data = system["body"]
    row.update(
        reachable=not system["error"],
        observed_at=system["at"],
        cpu=data.get("cpu"),
        memory_mib=data.get("memory_mib"),
        gpus=data.get("gpus"),
        observation_id=system["id"],
    )
    if system["error"]:
        return dict(row, issue=system["error"]), detail
    if (
        not survey
        or survey["error"]
        or survey["binding"] != bound
        or survey["body"]["scope"] != digest(profile["target"])
    ):
        return dict(row, issue="SURVEY_REQUIRED"), detail
    age = (spec.timestamp(now) - spec.timestamp(survey["at"])).total_seconds()
    if age < 0 or age >= SURVEY_AGE:
        if age >= SURVEY_AGE and snapshot is not None and profile["install"]:
            snapshot.expired[name] = profile, survey
        return dict(row, issue="SURVEY_STALE"), detail
    report = survey["body"]["report"]
    row["survey_id"] = survey["id"]
    row["survey_until"] = (spec.timestamp(survey["at"]) + timedelta(seconds=SURVEY_AGE)).isoformat()
    if report["storage"]["ok"] is not True:
        return dict(row, issue="STORAGE_UNAVAILABLE"), detail
    storage = report["storage"]["result"]
    if not all(storage[k] is True for k in ("owner", "writable", "local")):
        return dict(row, issue="UNSAFE_STORAGE"), detail
    if storage["free_bytes"] < 1024**3 + 2 * settings["log_bytes"] + settings["artifact_bytes"]:
        return dict(row, issue="STORAGE_LOW"), detail
    env_key = settings["environment"]
    if env_key:
        found = report["environments"].get(env_key)
        if not found or not found["ok"]:
            return dict(row, issue="ENVIRONMENT_UNAVAILABLE"), detail
        observed = found["result"]
        bindings.environment(profile["target"], env_key, observed)
        prefix = observed["evidence"]
        if settings["gpu_count"] and not prefix["torch"]:
            return dict(row, issue="TORCH_UNAVAILABLE"), detail
        pinned = profile["target"]["environments"][env_key]
        aliases = [
            dict(source=key, target=value) for key, value in prefix["prefix"]["aliases"].items()
        ]
        detail["env"] = dict(
            pinned,
            aliases=aliases,
            fingerprint=observed["fingerprint"],
            libraries=settings["libraries"],
        )
    for ref in settings["references"]:
        resource = report["resources"].get(ref["name"])
        if not resource or not resource["ok"]:
            return dict(row, issue="RESOURCE_MISSING"), detail
        desc = bindings.resource(
            profile["target"], ref["name"], resource["result"]["path"], storage["path"]
        )
        detail["refs"].append(dict(ref, path=desc["physical"], identity=digest(desc)))
    if not profile["install"]:
        return dict(row, issue="RUNNER_MISSING"), detail
    install = deployment.load(db, profile["install"])
    if not _bound(install, name, profile, report):
        return dict(row, issue="RUNNER_CHANGED"), detail
    if settings["gpu_count"] and not report["node"]["pidfd"]:
        return dict(row, issue="GPU_CONTROL_UNAVAILABLE"), detail
    detail["install"] = install
    row["boot"] = install["node"]["boot"]
    policies = (snapshot or _Storage(home, db)).policies
    group, boots = row["capacity_group"], {row["boot"]}
    row["storage_limit"] = storage_budget.resolve(policies, name, bound, group, boots)
    row["storage_policy"] = storage_budget.revision(policies, name, group, boots)
    row["binding"] = digest([bound, profile, detail, system["id"], survey["id"]])
    return row, detail


def observed(
    home: Path,
    db: sqlite3.Connection,
    name: str,
    settings: Record,
    now: str,
    *,
    snapshot: _Storage | None = None,
) -> tuple[Record, Record]:
    """Keep one unavailable candidate independent of all the others."""
    try:
        return readiness(home, db, name, settings, now, snapshot=snapshot)
    except (Problem, OSError) as exc:
        return dict(host=name, issue=exc.code if isinstance(exc, Problem) else "UNAVAILABLE"), {}
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError):
        return dict(host=name, issue="INVALID_OBSERVATION"), {}


class Review:
    """Compare saved observations within one local transaction, without selecting a placement."""

    def __init__(
        self,
        home: Path,
        db: sqlite3.Connection,
        now: str,
        *,
        past: list[limits.Allocation] | None | EllipsisType = ...,
    ) -> None:
        self.home = home
        self.db = db
        self.now = now
        self.seen: dict[tuple[str, str], Record] = {}
        self.storage = _Storage(home, db)
        self.storage.past = past

    def issue(self, plan: Record) -> str | None:
        if not plan["ready"] or not plan["created"] <= self.now < review_until(plan):
            return None
        # These are the only settings needed to interpret already recorded observations.
        fields = (
            "gpu_count",
            "log_bytes",
            "artifact_bytes",
            "environment",
            "libraries",
            "references",
        )
        inputs = {k: plan["settings"][k] for k in fields}
        signature = digest(inputs)
        reason = None
        for candidate in plan["choice"]["candidates"]:
            if candidate.get("budget", {}).get("gpu_limit") is not None:
                return "RESOURCE_POLICY_CHANGED"
            name = candidate["host"]
            key = (name, signature)
            if key not in self.seen:
                self.seen[key] = observed(
                    self.home, self.db, name, inputs, self.now, snapshot=self.storage
                )[0]
            current = self.seen[key]
            prior = candidate["observed"]
            if "budget" in candidate and "storage_limit" in current:
                if (
                    candidate["budget"]["limit"] != current["storage_limit"]
                    or prior.get("storage_policy") != current["storage_policy"]
                ):
                    return "RESOURCE_POLICY_CHANGED"
                if not reason and not self.storage.matches(current, candidate["budget"]):
                    reason = "REVIEW_REQUIRED"
            # Device screening also depends on holds. Full admission is still repeated at launch.
            keys = ("profile", "issue", "binding", "observation_id", "survey_id", "observed_at")
            if any(prior.get(k) != current.get(k) for k in keys):
                if current.get("issue") == "IDENTITY_UNVERIFIED":
                    return "IDENTITY_UNVERIFIED"
                reason = "OBSERVATION_REPLACED"
        # A recorded attempt already owns its charge. Reopening that exact plan can
        # only return its existing state through control.reservation, never resubmit.
        if (
            reason == "REVIEW_REQUIRED"
            and self.db.execute(
                "SELECT 1 FROM research_runs WHERE id=? AND plan=? AND attempt=?",
                (plan["run"], plan["id"], plan["attempt"]),
            ).fetchone()
        ):
            return None
        return reason


def _stale_holds(
    snapshot: _Storage, row: Record, request: Record, now: str, holds: list[Record]
) -> None:
    """Use a matching historical boot only to account for holds on a blocked candidate."""
    name, node = row["host"], row["observed"]
    if (
        row["status"] != "BLOCKED"
        or node.get("issue") != "SURVEY_STALE"
        or name not in snapshot.expired
    ):
        return
    profile, survey = snapshot.expired[name]
    try:
        age = (spec.timestamp(now) - spec.timestamp(node["observed_at"])).total_seconds()
        if not 0 <= age < SYSTEM_AGE or not all(
            type(node[k]) is int and node[k] > 0 for k in ("cpu", "memory_mib")
        ):
            return
        report = survey["body"]["report"]
        storage = report["storage"]
        if storage["ok"] is not True or not all(
            storage["result"][k] is True for k in ("owner", "writable", "local")
        ):
            return
        install = deployment.load(snapshot.db, profile["install"])
        if not _bound(install, name, profile, report):
            return
        boot = install["node"]["boot"]
    except (
        Problem,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        OverflowError,
    ):
        return
    if not any(hold.get("boot") == boot for hold in holds):
        return
    accounted = planner.candidate(request, name, dict(node, boot=boot), now, holds)
    for field in ("available", "reservations", "waiting", "rank"):
        row[field] = accounted[field]


def evaluate(
    home: Path,
    db: sqlite3.Connection,
    settings: Record,
    inputs: Record,
    now: str,
    exclude: str | None = None,
    *,
    offline: bool = False,
) -> tuple[Record, dict[str, Record]]:
    holds: list[Record] = []
    from .. import operator_limits

    caps = operator_limits.current(home)
    past = [] if offline else limits.allocations(db, inputs, now, exclude, home=home, holds=holds)
    snapshot = _Storage(home, db)
    nodes = {}
    details = {}
    for name in settings["hosts"]:
        if offline:
            nodes[name] = dict(host=name, issue="LOCAL_DRAFT")
        else:
            nodes[name], details[name] = observed(home, db, name, settings, now, snapshot=snapshot)
    preferred = settings["preferred_host"]
    key = settings["gpu_uuid"]
    request = dict(
        hosts=settings["hosts"],
        preferred_hosts=[preferred] if preferred else [],
        gpu_count=settings["gpu_count"],
        gpu_uuids=key if isinstance(key, list) else ([key] if key else []),
        cpu=settings["cpu"],
        memory_mib=settings["memory_mib"],
        min_free_mib=settings["min_free_mib"],
        max_age_seconds=SYSTEM_AGE,
        environment=None,
        resources=[],
    )
    if not offline:
        # Preserve the original ordering of research reservations before queue holds.
        holds.extend(store.queue_holds(db, "p01-cache", exclude))
    conflicts = planner.gpu_conflicts(request, nodes)
    rows = []
    sharing = set()
    for name in request["hosts"]:
        install = details.get(name, {}).get("install")
        node = nodes[name]
        shareable: frozenset[str] = frozenset()
        if request["gpu_count"] and node.get("gpus"):
            cards = [screen(card, install, holds, caps=caps) for card in node["gpus"]]
            node["gpus"] = cards
            shareable = frozenset(c["uuid"].lower() for c in cards if "shared" in c)
        row = planner.candidate(
            request, name, node, now, holds, conflict=name in conflicts, shareable=shareable
        )
        if shareable.intersection(row["target"]["devices"]):
            sharing.add(name)
        if offline:
            row.update(blocked=["LOCAL_DRAFT"], waiting=[])
        if install:
            if request["gpu_count"] > deployment.GPU_LIMITS[install["version"]]:
                row["blocked"].append("RUNNER_GPU_COUNT")
            if install["version"] in deployment.FROZEN and len(settings["references"]) > 8:
                row["blocked"].append("RUNNER_REFERENCE_LIMIT")
            limits.apply(row, install, inputs, past, limit=node["storage_limit"])
        rows.append(row)
    # Verification compares every candidate byte in an actionable plan, even blocked
    # alternatives. Keep those reviews intact. Never attach a stale boot to a target.
    if holds and snapshot.expired and not any(row["status"] == "ELIGIBLE" for row in rows):
        for row in rows:
            _stale_holds(snapshot, row, request, now, holds)
    for row in rows:
        explain_devices(row, request, holds)
    if sharing:
        for row in rows:
            # Honor explicit host preference first, then prefer an unreserved viable card.
            row["rank"].insert(1, int(row["host"] in sharing))
    return planner.ranked(request, rows), details


def input_identity(settings: Record, inputs: Record) -> str:
    """Bind a validated job to its requested environment, references and device count."""
    return wire.h(
        "input",
        dict(
            inputs=inputs,
            environment=settings["environment"],
            references=settings["references"],
            gpu_count=settings["gpu_count"],
        ),
    )


def build(
    home: Path,
    db: sqlite3.Connection,
    settings: Record,
    source: Record,
    ids: Record,
    now: str,
    exclude: str | None = None,
) -> Record:
    inputs = workspace.job(settings, source["manifest"], home=home)
    if workspace.CONTEXT.keys() & settings.keys():
        from .exposure import Catalog

        cat = Catalog(home)
        require(all(cat.clean(settings.get(k, "")) for k in workspace.CONTEXT), "PRIVATE_INPUT", 3)
    offline = ids.get("draft_version") == 1
    choice, details = evaluate(home, db, settings, inputs, now, exclude, offline=offline)
    require(not offline or choice["selected"] is None, "LOCAL_DRAFT", 3)
    selected = choice["selected"]
    ready = bool(selected and choice["candidates"][0]["status"] == "ELIGIBLE")
    identity = input_identity(settings, inputs)
    body = dict(
        **ids,
        settings=settings,
        origin=source["origin"],
        git=source["head"],
        operator=ledger.actor(),
        input_identity=identity,
        choice=choice,
        snapshot=source["snapshot"],
        ready=ready,
        placement=selected,
        contract=None,
    )
    if "prior" in source:
        body["prior"] = source["prior"]
    if not ready:
        body["waiting_manifest"] = source["manifest"]
        return body
    host = selected["host"]
    detail = details[host]
    install = detail["install"]
    row = choice["candidates"][0]["observed"]
    selected_cards = []
    require(len(selected["devices"]) == settings["gpu_count"], "INVALID_DEVICE")
    for key in selected["devices"]:
        card = next(x for x in row["gpus"] if x["uuid"].lower() == key)
        gpu = dict(
            uuid=key,
            driver=card["driver"],
            total_mib=card["total_mib"],
            min_free_mib=settings["min_free_mib"],
        )
        if "shared" in card:
            gpu["shared"] = card["shared"]
        if "utilization_max" in card:
            gpu["utilization_max"] = card["utilization_max"]
        selected_cards.append(gpu)
    contract = dict(
        deployment=digest(install["target"]),
        node=digest(install["node"]),
        snapshot=source["snapshot"],
        inputs=inputs,
        env=detail["env"],
        references=detail["refs"],
        gpu=wire.devices(selected_cards),
        placement=wire.h("placement", selected),
    )
    if install["version"] in wire.BUDGET_RUNNERS:
        contract["runner"] = install["version"]
    wire.contract(contract)
    body.update(
        contract=contract,
        node=install["node"],
        deployment=install["target"]["folder"],
        capacity_group=row["capacity_group"],
        scratch_bytes=records.SCRATCH_BYTES,
    )
    return body


def identifiers() -> Record:
    start = state.now()
    return dict(
        id=codec.identifier(),
        run=codec.identifier(),
        attempt=codec.identifier(),
        created=start.isoformat(),
        expires=(start + timedelta(seconds=300)).isoformat(),
    )


def review_until(plan: Record) -> str:
    """Ageing of any fresh candidate can change the exact placement comparison."""
    deadlines = [plan["expires"]]
    for row in plan["choice"]["candidates"]:
        for limit in (row["fresh_until"], row["observed"].get("survey_until")):
            if limit and limit > plan["created"]:
                deadlines.append(limit)
    return str(min(deadlines))


def identity(plan: Record) -> Record:
    result = {k: plan[k] for k in ("id", "run", "attempt", "created", "expires")}
    for key in ("variant", "previous_plan", "retry_of"):
        if key in plan:
            result[key] = plan[key]
    return result


def prepare(
    home: Path, settings: Record, baseline: Record | None = None, *, checked: str | None = None
) -> Record:
    from . import composition

    source, _ = provenance.select(home, settings, baseline)
    with records.transaction(home) as db:
        composition.guard(db, home, settings, source, checked)
        plan = build(home, db, settings, source, identifiers(), codec.now())
        records.save_plan(db, plan)
    return plan


def verify(
    home: Path,
    db: sqlite3.Connection,
    plan: Record,
    confirm: str,
    source: Record,
    *,
    exclude: str | None = None,
) -> None:
    require(plan["ready"] and records.plan_digest(plan) == confirm, "APPROVAL_MISMATCH", 3)
    records.open_plan(db, plan["id"])
    require(plan["created"] <= codec.now() < plan["expires"], "APPROVAL_EXPIRED", 3)
    fresh = build(home, db, plan["settings"], source, identity(plan), codec.now(), exclude)
    require(encode(plan) == encode(fresh), "REVIEW_REQUIRED", 3)
