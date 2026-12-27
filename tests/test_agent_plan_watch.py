"""Only one live measurement crosses the role boundary, including at response time."""

from __future__ import annotations

import copy

import pytest
from test_agent_controller import AT, EXPIRES, GRANT, HIDDEN, PROJECT, TASK, invoke
from test_agent_controller import endpoint as endpoint
from test_controller_lifecycle import command, wait_for, write
from test_controller_lifecycle import online as online

from labmoor.agent import contracts, controller
from labmoor.controller import SCHEMA, TEMPLATE_SCHEMA, client
from labmoor.execution import codec
from labmoor.private import Problem, digest, encode

STAMP = "4" * 64
TARGET = dict(plan_digest=STAMP, metric="accuracy", threshold=750)
POINT = dict(seed=27, rate=50)
ACTIONS = ("health", "watch_status", "watch_curve")


@pytest.fixture
def observer(endpoint):
    endpoint.health = dict(
        role="watch",
        schema=SCHEMA,
        api="controller/1",
        target="local-cpu",
        version="0.1.0.dev18",
        controller="1" * 32,
        instance="2" * 32,
        build="3" * 64,
        at=AT,
        expires=EXPIRES,
        **TARGET,
    )
    watch = dict(
        **TARGET,
        format="plan-watch-1",
        epochs=4,
        direction="maximize",
        total=1,
        finished=0,
        succeeded=0,
        held=0,
        completed_epochs=3,
        total_epochs=4,
        verdict="IN_PROGRESS",
        next_step="WAIT",
        trials=[dict(**POINT, state="RUNNING", epoch=3, held=False, value=0.75)],
        groups=[dict(rate=50, n=0, mean=None, stdev=None, reached=None)],
    )
    endpoint.values = {
        "watch-status": dict(watch=dict(watch, evidence=digest(watch))),
        "watch-curve": dict(
            curve=dict(
                plan_digest=STAMP,
                metric="accuracy",
                **POINT,
                points=[
                    dict(epoch=1, value=0.5),
                    dict(epoch=2, value=0.6),
                    dict(epoch=3, value=0.75),
                ],
                next=None,
            )
        ),
    }
    return endpoint


def test_closed_observer_menu_without_selectors_or_project_fallback(observer):
    tools = controller.definitions(observer.home, GRANT, True)
    assert [t["name"] for t in tools] == [controller.PREFIX + a for a in ACTIONS]
    assert tools == controller.menu("watch") and len(encode(tools)) < 60000
    for item, action, args in zip(tools, ACTIONS, [{}, {}, POINT], strict=True):
        assert item["annotations"]["readOnlyHint"]
        assert not item["inputSchema"]["additionalProperties"]
        assert not item["outputSchema"]["additionalProperties"]
        reply = invoke(observer, action, args)
        data = reply["structuredContent"]
        assert contracts.matches(item["outputSchema"], data)
        assert "project" not in data and "build" not in data and "instance" not in data
        text = controller.invoke(observer.home, GRANT, item["name"], args, False)
        assert "structuredContent" not in text and text["content"] == reply["content"]
    assert all("outputSchema" not in t for t in controller.definitions(observer.home, GRANT, False))
    with pytest.raises(Problem, match="INCOMPATIBLE"):
        controller.menu("watch", schema=TEMPLATE_SCHEMA)
    for role in ("read", "prepare", "execute", "report", "submit"):
        assert all("watch" not in item["name"] for item in controller.menu(role))
    observer.calls.clear()
    for other in (
        "projects",
        "plans",
        "tasks",
        "task",
        "events",
        "shared_summary",
        "compare",
        "enqueue",
        "draft",
        "request_review",
        "grants",
        "plan_watch",
        "revoke",
        "report",
        "series_list",
    ):
        assert "NOT_SHARED" in str(invoke(observer, other))
    assert {a for a, _ in observer.calls} == {"health"}


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("health", dict(project=PROJECT)),
        ("watch_status", dict(plan=TASK)),
        ("watch_status", dict(metric="uar")),
        ("watch_curve", dict(POINT, after=-1)),
        ("watch_curve", dict(POINT, seed=True)),
        ("watch_curve", dict(POINT, rate=1001)),
        ("watch_curve", dict(POINT, limit=51)),
        ("watch_curve", dict(POINT, limit=0)),
        ("watch_curve", dict(POINT, task=TASK)),
        ("watch_curve", dict(POINT, grant=GRANT)),
        ("watch_curve", dict(POINT, path=HIDDEN)),
        ("watch_curve", {}),
    ],
)
def test_invalid_selections_never_reach_read(observer, action, params):
    assert "INVALID_ARGUMENTS" in str(invoke(observer, action, params))
    assert observer.calls == [("health", {})]


@pytest.mark.parametrize(
    "edit",
    [
        dict(schema=TEMPLATE_SCHEMA),
        dict(role="read"),
        dict(expires=AT),
        dict(project=PROJECT),
        dict(report_sha256=STAMP),
        dict(threshold=1001),
        dict(threshold=False),
        dict(metric="loss"),
        dict(plan_digest=HIDDEN),
        dict(plan=TASK),
    ],
)
def test_malformed_grant_cannot_advertise_access(observer, edit):
    observer.health.update(edit)
    assert controller.definitions(observer.home, GRANT, True) == []
    assert "GRANT_DENIED" in str(invoke(observer, "watch_status"))


@pytest.mark.parametrize(
    "edit",
    [
        dict(instance="0" * 32),
        dict(metric="uar"),
        dict(plan_digest="8" * 64),
        dict(threshold=749),
        dict(expires=AT),
    ],
)
def test_expiry_rebinding_or_service_switch_drops_ready_reply(observer, edit):
    observer.health = [observer.health, dict(observer.health, **edit)]
    reply = invoke(observer, "watch_curve", POINT)
    assert "GRANT_DENIED" in str(reply)
    assert reply["isError"] and "structuredContent" not in reply
    assert observer.calls == [("health", {}), ("watch-curve", POINT), ("health", {})]


@pytest.mark.parametrize(
    "edit",
    [
        dict(rate=100),
        dict(seed=43),
        dict(next=3),
        dict(points=[dict(epoch=2, value=0.4)]),
        dict(points=[dict(epoch=1, value=0.4, task=HIDDEN)]),
        dict(metric="uar"),
        dict(plan_digest="5" * 64),
        dict(project=PROJECT),
    ],
)
def test_wrong_curve_or_extra_fields_never_leave_client(observer, edit):
    observer.values["watch-curve"]["curve"].update(edit)
    assert invoke(observer, "watch_curve", POINT)["isError"]


def test_bound_evidence_and_complete_paging(observer):
    result = observer.values["watch-status"]["watch"]
    for edit in [
        dict(metric="uar"),
        dict(threshold=700),
        dict(total=2),
        dict(evidence="0" * 64),
        dict(trials=[]),
        dict(task=HIDDEN),
    ]:
        observer.values["watch-status"]["watch"] = dict(result, **edit)
        assert invoke(observer, "watch_status")["isError"]
    original = copy.deepcopy(observer.values["watch-curve"]["curve"]["points"])
    curve = observer.values["watch-curve"]["curve"]
    curve.update(points=original[:2], next=2)
    assert (
        invoke(observer, "watch_curve", dict(POINT, limit=2))["structuredContent"]["curve"] == curve
    )
    curve.update(points=original[2:], next=None)
    assert (
        invoke(observer, "watch_curve", dict(POINT, after=2))["structuredContent"]["curve"] == curve
    )


def test_real_operator_cli_and_two_independently_revoked_peers(online):
    home = online.home
    write(home, "pause")
    project = write(home, "register", name="本机合成 独立进度")["project"]["id"]
    plan = write(home, "draft", project=project, seeds=[27, 31], rates=[50, 90], epochs=3)["plan"]
    ref = dict(plan=plan["id"], digest=plan["digest"])
    write(home, "approve", **ref)
    tasks = write(home, "enqueue", **ref)["tasks"]
    args = [
        "--plan",
        ref["plan"],
        "--digest",
        ref["digest"],
        "--metric",
        "accuracy",
        "--threshold",
        "0",
    ]
    initial = command(home, "plan-watch", *args)["watch"]
    assert initial["verdict"] == "IN_PROGRESS" and initial["total"] == 4
    grants = [
        command(home, "grant", "--project", project, "--role", "watch", "--seconds", "600", *args)[
            "grant"
        ]
        for _ in range(2)
    ]
    first, second = (g["id"] for g in grants)

    def read(key, action="watch_status", params=None):
        return controller.invoke(home, key, controller.PREFIX + action, params or {}, True)

    denied = [
        "projects",
        "plans",
        "tasks",
        "task",
        "events",
        "compare",
        "grants",
        "grant",
        "report-save",
        "plan-watch",
        "series-list",
        "cancel",
        "enqueue",
        "register",
        "draft",
        "schedule",
        "open",
        "shared-summary",
        "templates",
        "pause",
        "stop",
    ]
    for action in denied:
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            client.call(home, action, {}, grant=first)
    for role in ("read", "prepare", "execute"):
        other = write(home, "grant", role=role, project=project, seconds=600)["grant"]
        for action in ("watch-status", "watch-curve", "plan-watch"):
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                client.call(home, action, {}, grant=other["id"])
    assert read(first)["structuredContent"]["watch"] == initial
    assert read(second)["structuredContent"]["watch"] == initial
    assert "INVALID_REQUEST" in str(read(first, "watch_curve", dict(POINT, seed=100)))
    write(home, "revoke", grant=first)
    assert controller.definitions(home, first, True) == []
    assert "GRANT_REVOKED" in str(read(first))
    write(home, "resume")

    def finished():
        result = read(second)["structuredContent"]
        return result if result["watch"]["finished"] == 4 else None

    result = wait_for(finished, seconds=30)
    assert result["watch"]["verdict"] == "MET"
    assert result["watch"] == command(home, "plan-watch", *args)["watch"]
    one = read(second, "watch_curve", dict(POINT, limit=2))["structuredContent"]["curve"]
    two = read(second, "watch_curve", dict(POINT, after=one["next"]))["structuredContent"]["curve"]
    assert one["next"] == 2 and two["next"] is None
    assert [p["epoch"] for p in one["points"] + two["points"]] == [1, 2, 3]
    for secret in [project, ref["plan"], first, second, online.id, *(t["id"] for t in tasks)]:
        assert secret.encode() not in encode([result, one, two])
    codec.timestamp(result["expires"])
    codec.timestamp(result["as_of"])
    assert result["expires"] > result["as_of"]
    write(home, "revoke", grant=second)
    assert "GRANT_REVOKED" in str(read(second))
