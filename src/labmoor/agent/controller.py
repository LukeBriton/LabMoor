"""Grant-bound stdio for a synthetic project, report, grid or search. No ledger access."""

from __future__ import annotations

from pathlib import Path
from typing import Any, BinaryIO

from ..controller import REVIEW_SCHEMA, SCHEMA, SHARE_SCHEMA
from ..private import Problem, Record, encode, local_file, require
from . import race_observer, stdio, tools, watch
from .contracts import FLAG, NUMBER, TIME, array, choices, fields, integer, matches, maybe, tool

INFO_NAME = "labmoor-controller"
ERRORS = frozenset(
    (
        "NOT_SHARED GRANT_DENIED GRANT_EXPIRED GRANT_REVOKED PERMISSION_DENIED "
        "INVALID_ARGUMENTS INVALID_REQUEST INVALID_GRID REQUEST_CONFLICT UNKNOWN_PLAN "
        "RUNTIME_CHANGED "
        "UNKNOWN_TASK APPROVAL_REQUIRED APPROVAL_EXPIRED ALREADY_CONSUMED INPUT_CHANGED "
        "QUEUE_FULL DRAINING INCOMPATIBLE SERVICE_UNAVAILABLE CONTROLLER_BUSY RESULT_LIMIT "
        "INVALID_COMPARISON INCOMPATIBLE_SOURCE DUPLICATE_TASK DUPLICATE_TRIAL "
        "DRAFT_LIMIT DEPENDENCY_MISMATCH SERVICE_STOPPING RATE_LIMIT METRICS_GAP "
        "METRICS_CHANGED CHECKPOINT_CHANGED REPORT_CHANGED "
        "PAIRED_GROUP_MISSING PAIRED_RUNTIME_MISMATCH REVIEW_CHANGED REVIEW_CLOSED "
        "REVIEW_CONFLICT REVIEW_REQUIRED REVIEW_DAMAGED WATCH_CHANGED WATCH_UNAVAILABLE "
        "RACE_DAMAGED"
    ).split()
)
PREFIX = "labmoor_controller_"
ID: Record = dict(type="string", pattern="^[a-f0-9]{32}$", maxLength=32)
SHA: Record = dict(type="string", pattern="^[a-f0-9]{64}$", maxLength=64)
TAG: Record = dict(type="string", pattern="^[a-f0-9]{16}$", maxLength=16)
SEED = integer(0, 999999)
RATE = integer(1, 1000)
EPOCHS = integer(1, 200)
PRIORITY = integer(0, 9)
LIMIT = integer(1, 20)
PAGE = fields(("before", "limit"), before=integer(1), limit=LIMIT)
GRID = dict(seeds=array(SEED, 8, 1), rates=array(RATE, 4, 1), epochs=EPOCHS, priority=PRIORITY)
AUTHORITY: Record = dict(
    api=choices(["controller/1"]),
    target=choices(["local-cpu"]),
    role=choices(["read", "prepare", "execute"]),
    project=ID,
    version=dict(type="string", pattern=r"^[0-9]+(\.[0-9]+){2}(\.dev[0-9]+)?$", maxLength=32),
    build=SHA,
    capacity=integer(1),
    mode=choices(["RUNNING", "PAUSED", "DRAINING", "STOPPING"]),
)
SCOPE = fields(**AUTHORITY, controller=ID, instance=ID, at=TIME, expires=TIME)
PERMIT = fields(plan=ID, digest=SHA, approved_until=TIME, approval=integer(1))
SUBMIT_AUTHORITY: Record = dict(AUTHORITY, role=choices(["submit"]), permit=PERMIT)
SUBMIT_SCOPE = fields(**SUBMIT_AUTHORITY, controller=ID, instance=ID, at=TIME, expires=TIME)
PROJECT = fields(id=ID, source=SHA, created=TIME)
PLAN_STATES = ["DRAFT", "APPROVED", "CONSUMED"]
PLAN = fields(
    id=ID,
    project=ID,
    digest=SHA,
    source=SHA,
    created=TIME,
    expires=maybe(TIME),
    state=choices(PLAN_STATES),
    after=maybe(ID),
    **GRID,
)
CLOSED = ["DECLINED", "WITHDRAWN"]
REVIEW_STATE = choices([*PLAN_STATES, *CLOSED, "REQUESTED", "EXPIRED"])
INTENT = choices(["BASELINE", "REPLICATION", "SWEEP", "FOLLOW_UP"])
REVIEW = fields(
    plan=ID,
    project=ID,
    digest=SHA,
    status=REVIEW_STATE,
    revision=integer(1),
    at=TIME,
    expires=maybe(TIME),
    requested_at=maybe(TIME),
    intent=maybe(INTENT),
    reason=maybe(choices(["PARAMETERS", "CAPACITY", "DUPLICATE", "SCOPE", "OTHER"])),
)
PLAN_FILTERS = fields(
    ("before", "limit", "plan", "review_state"),
    **PAGE["properties"],
    plan=ID,
    review_state=REVIEW_STATE,
)
REVIEW_PLAN = fields(
    **dict(PLAN["properties"], state=choices([*PLAN_STATES, *CLOSED]), review=REVIEW)
)
TASK_STATES = [
    "QUEUED",
    "RUNNING",
    "CANCEL_REQUESTED",
    "CANCELLED",
    "SUCCEEDED",
    "FAILED",
    "INTERRUPTED",
    "BLOCKED",
]
REASONS = choices(
    [
        "DEPENDENCY_FAILED",
        "SERVICE_INTERRUPTED",
        "INPUT_CHANGED",
        "TRAINING_FAILED",
        "CANCELLED_BY_OPERATOR",
        "TIME_LIMIT",
        "RUNTIME_CHANGED",
        "EXECUTOR_TIMEOUT",
        "EXECUTOR_INVALID",
        "EXECUTOR_EXIT",
        "RESTORED_REVIEW_REQUIRED",
        "UNKNOWN",
    ]
)
METRICS = ("loss", "val_loss", "accuracy", "f1", "uar")
POINT = fields(epoch=EPOCHS, lr=NUMBER, samples=integer(1), **dict.fromkeys(METRICS, NUMBER))
TASK = fields(
    id=ID,
    project=ID,
    plan=ID,
    source=SHA,
    run=ID,
    attempt=ID,
    seed=SEED,
    rate=RATE,
    epochs=EPOCHS,
    priority=PRIORITY,
    after=maybe(ID),
    created=TIME,
    updated=TIME,
    epoch=integer(0, 200),
    state=choices(TASK_STATES),
    reason=maybe(REASONS),
    metrics=maybe(POINT),
)
KIND = choices(
    "PROJECT DRAFT APPROVED CONSUMED TASK PROGRESS GRANT REVOKED SERVICE UNKNOWN".split()
)
EVENT_STATE = choices([*PLAN_STATES, *TASK_STATES, *AUTHORITY["mode"]["enum"], "UNKNOWN"])
EVENT = fields(
    seq=integer(1), at=TIME, kind=KIND, project=ID, task=maybe(ID), state=maybe(EVENT_STATE)
)
REVIEW_EVENT = fields(
    **dict(
        EVENT["properties"],
        kind=choices([*KIND["enum"], "REVIEW_REQUESTED", "REVIEW_DECLINED", "APPROVAL_WITHDRAWN"]),
        state=maybe(choices([*EVENT_STATE["enum"], "REQUESTED", *CLOSED])),
    )
)
STATS = fields(mean=maybe(NUMBER), stdev=maybe(NUMBER))
COUNT = integer(0, 16)
GROUP_WARNINGS = ["INCOMPLETE", "SINGLE_SEED", "DIFFERENT_EPOCHS", "UNPAIRED_SEEDS"]
GROUP = fields(
    rate=RATE,
    epochs=EPOCHS,
    seeds=array(SEED, 16, 1),
    used_seeds=array(SEED, 16),
    n=COUNT,
    missing=COUNT,
    metrics=fields(**dict.fromkeys(METRICS, STATS)),
)
REPORT = fields(
    format=choices(["local-comparison-1"]),
    project=ID,
    total=integer(1, 16),
    n=COUNT,
    missing=COUNT,
    groups=array(GROUP, 16, 1),
    warnings=array(choices(GROUP_WARNINGS), 4),
    source=SHA,
    evidence=SHA,
    training_samples=integer(1),
    validation_samples=integer(1),
)
SHARED_AUTHORITY: Record = dict(
    api=AUTHORITY["api"],
    target=AUTHORITY["target"],
    schema=integer(SHARE_SCHEMA, SCHEMA),
    version=AUTHORITY["version"],
    role=choices(["report"]),
    report_sha256=SHA,
)
SHARED_SCOPE = fields(
    **SHARED_AUTHORITY, controller=ID, instance=ID, build=SHA, at=TIME, expires=TIME
)
SAMPLE = integer(1, 16)
INCOMPLETE = ["CANCELLED", "BLOCKED", "INTERRUPTED", "FAILED"]
EXCLUSION = maybe(choices(["ABSENT", "CONTINUATION", "RUNTIME_UNVERIFIED", *INCOMPLETE]))


def _shared_menu(schema: int) -> list[Record]:
    """No project menu entries or live task selectors in this separate role."""
    return [
        tool(
            "controller_health",
            "Check the local synthetic report digest and grant expiry with the operator.",
            fields(),
            **dict(SHARED_AUTHORITY, schema=integer(schema, schema)),
        ),
        tool(
            "controller_shared_summary",
            "Inspect one frozen local synthetic CPU report. Use sample numbers for series. "
            "Learning rate = rate / 1000. Groups use successful final epochs only. "
            "Statistics are mean and sample standard deviation. Missing values are excluded.",
            fields(),
            report_sha256=SHA,
            created=TIME,
            total=integer(1, 16),
            n=COUNT,
            missing=COUNT,
            warnings=array(choices([*GROUP_WARNINGS, "LEGACY_EVIDENCE"]), 5),
            samples=array(
                fields(
                    sample=SAMPLE,
                    seed=SEED,
                    rate=RATE,
                    epochs=EPOCHS,
                    state=choices(["SUCCEEDED", *INCOMPLETE]),
                    epoch=integer(0, 200),
                    metrics=maybe(POINT),
                ),
                16,
                1,
            ),
            groups=array(GROUP, 16, 1),
        ),
        tool(
            "controller_shared_series",
            "Read recorded epochs for one synthetic sample, including any inherited prefix. "
            "Use next as after. samples counts training examples including repeats. "
            "loss and val_loss are train and validation binary cross-entropy in nats. "
            "Validation accuracy (threshold 0.5), macro F1 and UAR are fractions.",
            fields(("after", "limit"), sample=SAMPLE, after=integer(0, 200), limit=LIMIT),
            report_sha256=SHA,
            sample=SAMPLE,
            points=array(POINT, 20),
            next=maybe(EPOCHS),
        ),
        tool(
            "controller_shared_paired",
            "Compare two distinct synthetic rates (thousandths) at equal epochs by seed. "
            "Deltas are candidate minus baseline for eligible direct runs. "
            "Missing pairs are excluded. No statistical significance claim.",
            fields(epochs=EPOCHS, baseline=RATE, candidate=RATE),
            report_sha256=SHA,
            epochs=EPOCHS,
            baseline=RATE,
            candidate=RATE,
            direction=choices(["candidate_minus_baseline"]),
            total=integer(1, 16),
            n=COUNT,
            missing=COUNT,
            pairs=array(fields(seed=SEED, delta=fields(**dict.fromkeys(METRICS, NUMBER))), 8),
            excluded=array(fields(seed=SEED, baseline=EXCLUSION, candidate=EXCLUSION), 16),
            ignored=integer(0, 14),
            metrics=fields(**dict.fromkeys(METRICS, STATS)),
            warnings=array(choices(["INCOMPLETE", "SINGLE_SEED", "NO_PAIRS"]), 2),
        ),
    ]


def menu(role: str, *, schema: int = SCHEMA) -> list[Record]:
    """Return this adapter's public static contract, independent of any installed grant."""
    require(matches(integer(SHARE_SCHEMA, SCHEMA), schema), "INCOMPATIBLE", 3)
    if role == "race":
        return race_observer.menu(schema)
    if role == "watch":
        return watch.menu(schema)
    if role == "report":
        return _shared_menu(schema)
    reviews = schema >= REVIEW_SCHEMA
    authority = SUBMIT_AUTHORITY if role == "submit" else AUTHORITY
    require(matches(authority["role"], role), "GRANT_DENIED", 3)
    items = [
        tool(
            "controller_health",
            "Read this synthetic CPU controller's version, capacity, role and grant expiry.",
            fields(),
            controller_tag=TAG,
            instance_tag=TAG,
            **authority,
        ),
        tool(
            "controller_projects",
            "Read the authorized synthetic project's identifier and built-in program digest.",
            fields(),
            projects=array(PROJECT, 1, 1),
        ),
        tool(
            "controller_plans",
            (
                "Read current grids with review status and revision. Filter by exact plan ID "
                "or review_state. Use next as before. Rates are thousandths."
                if reviews
                else "Read reviewed and pending parameter grids. Use next as before. "
                "Rates are thousandths."
            ),
            PLAN_FILTERS if reviews else PAGE,
            items=array(REVIEW_PLAN if reviews else PLAN, 20),
            next=maybe(integer(1)),
        ),
        tool(
            "controller_tasks",
            "Read task, Run and Attempt identities. Use next as before. Rates are thousandths.",
            PAGE,
            items=array(TASK, 20),
            next=maybe(integer(1)),
        ),
        tool(
            "controller_task",
            "Read one task and synthetic training points after an epoch. Use next as after.",
            fields(("after", "limit"), task=ID, after=integer(0, 200), limit=integer(1, 50)),
            task=TASK,
            points=array(POINT, 50),
            next=maybe(integer(0, 200)),
            checkpoint=maybe(SHA),
        ),
        tool(
            "controller_events",
            "Read project events. Use next as after. Gaps do not imply loss or failure.",
            fields(("after", "limit"), after=integer(), limit=integer(1, 50)),
            items=array(REVIEW_EVENT if reviews else EVENT, 50),
            next=integer(),
            more=FLAG,
        ),
        tool(
            "controller_compare",
            "Compare 1–16 local tasks by rate and epochs. Synthetic only, no significance claim.",
            fields(tasks=array(ID, 16, 1)),
            report=REPORT,
        ),
    ]
    if role in ("prepare", "execute"):
        items.append(
            tool(
                "controller_draft",
                "Create a draft for review. Distinct seeds and rates in thousandths, up to 16 "
                "pairs. Optional after is a task dependency. Reuse request only for this intent.",
                fields(("priority", "after"), request=ID, after=ID, **GRID),
                write=True,
                plan=PLAN,
            )
        )
        if reviews:
            items.append(
                tool(
                    "controller_request_review",
                    "Ask the operator to review your own DRAFT. Use its exact digest and "
                    "review.revision from plans. This grants no execution authority. Reuse "
                    "request only for this intent. Read plans again for current status.",
                    fields(request=ID, plan=ID, digest=SHA, revision=integer(1), intent=INTENT),
                    write=True,
                    review=REVIEW,
                )
            )
    if role in ("execute", "submit"):
        items.append(
            tool(
                "controller_enqueue",
                (
                    "Enqueue only the operator-approved plan and digest in health.permit. "
                    "Read the plan and tasks on uncertainty. Never resubmit a different request."
                    if role == "submit"
                    else "Consume one exact operator-approved grid and return local task IDs. "
                    "Never resubmit on uncertainty. Read the plan and tasks before any further "
                    "action."
                ),
                (
                    fields(("revision",), request=ID, plan=ID, digest=SHA, revision=integer(1))
                    if reviews
                    else fields(request=ID, plan=ID, digest=SHA)
                ),
                write=True,
                tasks=array(TASK, 16, 1),
            )
        )
    return items


def _call(home: Path, key: str, action: str, args: Record) -> Record:
    # A missing grant must never fall back to the operator client.
    require(matches(ID, key), "GRANT_DENIED", 3)
    from ..controller.client import call

    return call(home, action, args, grant=key)


def _scope(home: Path, key: str) -> Record:
    health = _call(home, key, "health", {})
    if health.get("role") == "race" or {"search_ref", "search", "goal"}.intersection(health):
        race_observer.validate_scope(health)
        return dict(health)
    if health.get("role") == "watch" or "plan_digest" in health:
        watch.validate_scope(health)
        return dict(health)
    if health.get("role") == "report" or "report_sha256" in health:
        require(
            matches(SHARED_SCOPE, health) and health["at"] < health["expires"], "GRANT_DENIED", 3
        )
        return dict(health)
    schema = SUBMIT_SCOPE if health.get("role") == "submit" else SCOPE
    scope = {name: health[name] for name in schema["properties"]}
    require(matches(schema, scope) and scope["at"] < scope["expires"], "GRANT_DENIED", 3)
    # Missing schema in a legacy view must never enable new write operations.
    scope["schema"] = health.get("schema", SHARE_SCHEMA)
    require(matches(integer(SHARE_SCHEMA, SCHEMA), scope["schema"]), "INCOMPATIBLE", 3)
    if "permit" in scope:
        require(scope["expires"] <= scope["permit"]["approved_until"], "GRANT_DENIED", 3)
    return scope


def definitions(home: Path, key: str, typed: bool) -> list[Record]:
    try:
        scope = _scope(home, key)
        items = menu(scope["role"], schema=scope["schema"])
    except Exception:
        return []
    if not typed:
        for item in items:
            item.pop("outputSchema")
    return items


def _project(schema: Record, value: Any, project: str | None) -> Any:
    """Copy only advertised fields, including inside nested training and report objects."""
    if "anyOf" in schema:
        return None if value is None else _project(schema["anyOf"][0], value, project)
    if schema["type"] == "object":
        if "project" in schema["properties"]:
            require(project is not None and value["project"] == project, "NOT_SHARED", 3)
        return {
            field: _project(spec, value[field], project)
            for field, spec in schema["properties"].items()
        }
    if schema["type"] == "array":
        require(type(value) is list and len(value) <= schema["maxItems"], "RESULT_LIMIT", 3)
        return [_project(schema["items"], row, project) for row in value]
    if type(value) is str and "UNKNOWN" in schema.get("enum", ()) and value not in schema["enum"]:
        return "UNKNOWN"
    return value


def _check_shared(action: str, args: Record, data: Record) -> None:
    """Check echoed selectors and pagination without inferring any missing observations."""
    if action == "shared_series":
        after, limit = args.get("after", 0), args.get("limit", 20)
        points, cursor = data["points"], data["next"]
        require(
            data["sample"] == args["sample"]
            and len(points) <= limit
            and all(point["epoch"] == after + i for i, point in enumerate(points, 1))
            and (cursor is None or (len(points) == limit and cursor == after + limit < 200)),
            "INCOMPATIBLE",
            3,
        )
        return
    require(data["total"] == data["n"] + data["missing"], "INCOMPATIBLE", 3)
    if action == "shared_summary":
        require(
            [row["sample"] for row in data["samples"]] == list(range(1, data["total"] + 1)),
            "INCOMPATIBLE",
            3,
        )
    else:
        require(
            all(data[key] == value for key, value in args.items())
            and len(data["pairs"]) == data["n"]
            and len(data["excluded"]) == data["missing"]
            and data["ignored"] + data["total"] + data["n"] <= 16,
            "INCOMPATIBLE",
            3,
        )


def _check_review(action: str, args: Record, data: Record) -> None:
    """Bind projected receipts and rows to the requested scope and plan."""
    if action == "request_review":
        row = data["review"]
        require(
            all(row[k] == args[k] for k in ("plan", "digest", "intent"))
            and row["revision"] > args["revision"]
            and row["status"] == "REQUESTED"
            and row["requested_at"] == row["at"]
            and row["reason"] is None
            and row["expires"] is None,
            "REVIEW_DAMAGED",
            3,
        )
        return
    for plan in data["items"]:
        review = plan["review"]
        status = review["status"]
        require(
            args.get("plan", plan["id"]) == plan["id"]
            and args.get("review_state", status) == status,
            "NOT_SHARED",
            3,
        )
        require(
            review["plan"] == plan["id"]
            and review["digest"] == plan["digest"]
            and review["expires"] == plan["expires"]
            and plan["state"] == {"REQUESTED": "DRAFT", "EXPIRED": "APPROVED"}.get(status, status)
            and (review["intent"] is None) == (review["requested_at"] is None)
            and (status != "REQUESTED" or review["intent"] is not None)
            and (review["expires"] is not None) == (status in ("APPROVED", "EXPIRED", "CONSUMED"))
            and (review["reason"] is not None) == (status in CLOSED),
            "REVIEW_DAMAGED",
            3,
        )


def _execute(home: Path, key: str, item: Record, args: Record, scope: Record) -> Record:
    action = item["name"].removeprefix(PREFIX)
    project = scope.get("project")
    if scope["role"] in ("watch", "race"):
        raw = scope if action == "health" else _call(home, key, action.replace("_", "-"), args)
        if action != "health":
            validate = race_observer.validate if scope["role"] == "race" else watch.validate
            validate(action, args, raw, scope)
    elif scope["role"] == "report":
        if action == "shared_paired":
            require(args["baseline"] != args["candidate"], "INVALID_ARGUMENTS", 3)
        raw = scope if action == "health" else _call(home, key, action.replace("_", "-"), args)
        require(raw.get("report_sha256") == scope["report_sha256"], "NOT_SHARED", 3)
    elif action == "health":
        raw = dict(
            **scope,
            controller_tag=scope["controller"][:16],
            instance_tag=scope["instance"][:16],
        )
    else:
        params = dict(args)
        if action in ("plans", "tasks", "events", "draft"):
            params["project"] = project
        raw = _call(home, key, "review-request" if action == "request_review" else action, params)
        if action == "projects":
            require([row["id"] for row in raw["projects"]] == [project], "NOT_SHARED", 3)
        elif action == "task":
            require(raw["task"]["id"] == args["task"], "NOT_SHARED", 3)
        elif action == "enqueue":
            require(all(row["plan"] == args["plan"] for row in raw["tasks"]), "NOT_SHARED", 3)
        elif action == "compare":
            require(raw["report"]["total"] == len(args["tasks"]), "INCOMPATIBLE", 3)
    values = {
        **raw,
        "as_of": scope["at"],
        "expires": scope["expires"],
        "source": "LOCAL_RECORDS",
        "untrusted": True,
    }
    data: Record = _project(item["outputSchema"], values, project)
    require(matches(item["outputSchema"], data), "INCOMPATIBLE", 3)
    if action == "events":
        # Never turn private template or search activity into a visible UNKNOWN event.
        require(
            all(
                row["kind"] != "TEMPLATE_SAVED" and not row["kind"].startswith("RACE_")
                for row in raw["items"]
            ),
            "NOT_SHARED",
            3,
        )
    if scope["role"] == "report" and action != "health":
        _check_shared(action, args, data)
    if scope["schema"] >= REVIEW_SCHEMA and action in ("request_review", "plans"):
        _check_review(action, args, data)
    return data


def invoke(home: Path, key: str, name: str, args: Record, typed: bool) -> Record:
    try:
        scope = _scope(home, key)
        available = menu(scope["role"], schema=scope["schema"])
        item = next((row for row in available if row["name"] == name), None)
        if item is None:
            return tools.failure("NOT_SHARED")
        require(matches(item["inputSchema"], args), "INVALID_ARGUMENTS", 3)
        data = _execute(home, key, item, args, scope)
        result: Record = dict(
            content=[dict(type="text", text=encode(data).decode("ascii"))], isError=False
        )
        if typed:
            result["structuredContent"] = data
        require(len(encode(result)) <= 60000, "RESULT_LIMIT", 3)
        # If a grant closes or the serving instance changes mid-request, withhold the reply.
        current = _scope(home, key)
        binding = {
            "report": ("report_sha256",),
            "watch": ("plan_digest", "metric", "threshold"),
            "race": ("search_ref", "metric", "goal"),
        }.get(scope["role"], ("project",))
        for field in (
            "role",
            "expires",
            "controller",
            "instance",
            "build",
            "schema",
            "version",
            *binding,
        ):
            require(current[field] == scope[field], "GRANT_DENIED", 3)
        return result
    except Problem as exc:
        code = exc.code
        return tools.failure(code if type(code) is str and code in ERRORS else "LOCAL_UNAVAILABLE")
    except Exception:
        return tools.failure("LOCAL_UNAVAILABLE")


def run(home: Path, key: str, reader: BinaryIO, writer: BinaryIO, *, legacy: bool = False) -> int:
    try:
        home = local_file(home).absolute()
        _scope(home, key)
    except Exception:
        return 3
    session = stdio.Session(home, key, controller_mode=True, legacy_only=legacy)
    return stdio.serve(session, reader, writer)
