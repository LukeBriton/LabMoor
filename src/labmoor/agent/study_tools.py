"""An isolated tool set for bounded study decisions, with no ambient live-share authority."""

from __future__ import annotations

from pathlib import Path

from ..execution import codec
from ..private import Problem, Record, encode, require
from ..research import access
from . import briefs, study, study_plot, study_results, tools, trial
from .contracts import FLAG, NUMBER, TIME, array, choices, fields, integer, matches, maybe, tool

INFO_NAME = "labmoor-study"
ERRORS = frozenset(
    (
        "STUDY_EXPIRED STUDY_CLOSED STUDY_NOT_READY STUDY_HISTORY "
        "STUDY_CHANGED STUDY_SCOPE INVALID_ARGUMENTS "
        "NOT_SHARED TRIAL_CONSUMED RECONCILE_FIRST METRIC_UNAVAILABLE "
        "METRIC_AXIS METRIC_SUMMARY_CONFLICT "
        "CONTROLLER_BUSY INSUFFICIENT_WINDOW OBSERVATION_EXPIRED RESULT_LIMIT"
    ).split()
)
SERIAL = {"labmoor_run_trial", "labmoor_supervise_trial", "labmoor_plot_study"}
ID = integer(1, study.MAX_TRIALS)
POINT = fields(step=integer(0, 10**12), value=NUMBER)
SERIES = fields(
    trial=ID,
    value=NUMBER,
    score=NUMBER,
    best=POINT,
    points=array(POINT, study_results.MAX_POINTS, 1),
    limited=FLAG,
    samples=maybe(integer(1, 10**9)),
    difference=maybe(NUMBER),
)
ITEM = fields(
    trial=ID,
    value=NUMBER,
    phase=choices(briefs.PHASES | {"UNUSED", "CHECK_REQUIRED"}),
    execution=choices(briefs.STATES),
    observation=choices(["NEVER_OBSERVED", "FRESH", "STALE", "UNREACHABLE"]),
    observed_at=maybe(TIME),
    checks_left=integer(0, study.STATUS_LIMIT),
    verified_files=integer(0, 3),
    next=choices(["CHOOSE", "CHECK", "FETCH", "ANALYZE", "MANUAL"]),
)
BASE = dict(metric=choices(briefs.FIELDS), goal=choices(["MAX", "MIN"]))
OVERVIEW: Record = dict(
    **BASE, axis=choices(study.OPTIONS), launch_before=TIME, items=array(ITEM, study.MAX_TRIALS, 1)
)
ANALYSIS = fields(
    **BASE,
    series=array(SERIES, study.MAX_TRIALS, 1),
    reported=ID,
    planned=ID,
    strongest=maybe(ID),
    comparison=choices(["SYNTHETIC_ONLY", "NO_DATASET_EVIDENCE"]),
    significance=choices(["NOT_TESTED"]),
)


def menu(count: int) -> list[Record]:
    selected = fields(trial=integer(1, count))
    items = [
        tool(
            "get_study",
            "Read local options and evidence. Design a subset and order. "
            "Check or fetch before selecting another. Never resubmit.",
            fields(),
            **OVERVIEW,
        ),
        tool(
            "run_trial",
            "Start exactly one unused preapproved real CPU variant once. "
            "No retries, no parallel launches. On any error read local status.",
            selected,
            write=True,
            **OVERVIEW,
        ),
        tool(
            "supervise_trial",
            "Check this original attempt once if pending, then retrieve "
            "only its approved terminal outputs. Stop on MANUAL. No submission.",
            selected,
            write=True,
            **OVERVIEW,
        ),
        tool(
            "analyze_study",
            "Read verified numeric series. Differences use the first reported "
            "option in review order. Do not infer significance or generalize.",
            fields(),
            **ANALYSIS["properties"],
        ),
        tool(
            "plot_study",
            "Write a static chart on the trusted controller. Return only "
            "a chart digest and counts.",
            fields(),
            write=True,
            **BASE,
            reported=ID,
            planned=ID,
            chart=dict(type="string", pattern="[a-f0-9]{64}"),
        ),
    ]
    for item in items[1:3]:
        item["annotations"]["openWorldHint"] = True
    return items


def definitions(home: Path, key: str, typed: bool) -> list[Record]:
    try:
        items = menu(len(study.load(home, key)["values"]))
    except Exception:
        return []
    if not typed:
        for row in items:
            row.pop("outputSchema")
    return items


def respond(home: Path, key: str, name: str, args: Record, typed: bool) -> Record:
    scope = study.load(home, key)
    item = next((t for t in menu(len(scope["values"])) if t["name"] == name), None)
    require(item is not None, "NOT_SHARED", 3)
    assert item
    require(matches(item["inputSchema"], args), "INVALID_ARGUMENTS", 3)
    axis = scope["settings"]["argv"][scope["axis"] - 1]
    metric = scope["metric"]
    if name == "labmoor_run_trial":
        trial.launch(home, key, scope, args["trial"])
    if name == "labmoor_supervise_trial":
        trial.supervise(home, key, scope, args["trial"])
    values: Record
    if name in ("labmoor_analyze_study", "labmoor_plot_study"):
        values = study_results.analyze(home, key, scope)
        require(matches(ANALYSIS, values), "METRIC_UNAVAILABLE", 3)
        if name == "labmoor_plot_study":
            chart = study_plot.publish(home, values, axis)
            values = {k: values[k] for k in ("metric", "goal", "reported", "planned")}
            values["chart"] = chart
    else:
        values = dict(
            axis=axis,
            launch_before=scope["launch_before"],
            metric=metric,
            goal="MAX" if metric in briefs.RATES else "MIN",
            items=trial.status(home, key, scope),
        )
    data = dict(
        as_of=codec.now(),
        expires=scope["expires"],
        source="LOCAL_RECORDS",
        untrusted=True,
        **values,
    )
    require(matches(item["outputSchema"], data), "LOCAL_UNAVAILABLE", 3)
    result: Record = dict(
        content=[dict(type="text", text=encode(data).decode("ascii"))], isError=False
    )
    if typed:
        result["structuredContent"] = data
    require(len(encode(result)) <= 60000, "RESULT_LIMIT", 3)
    study.load(home, key)
    return result


def invoke(home: Path, key: str, name: str, args: Record, typed: bool) -> Record:
    try:
        if name in SERIAL:
            with access.local_lock(home, "study"):
                return respond(home, key, name, args, typed)
        return respond(home, key, name, args, typed)
    except Problem as exc:
        return tools.failure(exc.code if exc.code in ERRORS else "LOCAL_UNAVAILABLE")
    except Exception:
        return tools.failure("LOCAL_UNAVAILABLE")
