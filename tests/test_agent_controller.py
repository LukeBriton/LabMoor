"""Only the service boundary is replaced here. Process checks use a real installed service."""

import io
import json
import sys
from types import SimpleNamespace

import pytest

from labmoor.agent import contracts, controller, stdio
from labmoor.private import Problem, encode

GRANT = "a" * 32
PROJECT = "b" * 32
TASK = "c" * 32
PLAN = "d" * 32
REQUEST = "e" * 32
SOURCE = "f" * 64
AT = "2026-12-26T11:00:00+00:00"
EXPIRES = "2026-12-26T11:05:00+00:00"
HIDDEN = "sensitive-test-input"
DRAFT = dict(request=REQUEST, seeds=[18], rates=[20], epochs=3)
ENQUEUE = dict(request=REQUEST, plan=PLAN, digest=SOURCE)
META = {"_meta": {stdio.VERSION: stdio.MODERN, stdio.CAPS: {}}}


def frame(method, ident=1, **params):
    payload = dict(jsonrpc="2.0", method=method, params=params)
    if ident is not None:
        payload["id"] = ident
    return encode(payload) + b"\n"


def health(**updates):
    return (
        dict(
            api="controller/1",
            version="0.1.0.dev7",
            build=SOURCE,
            target="local-cpu",
            capacity=1,
            controller="0" * 32,
            instance="1" * 32,
            mode="RUNNING",
            role="execute",
            project=PROJECT,
            expires=EXPIRES,
            at=AT,
            private=HIDDEN,
            counts=dict(QUEUED=372),
        )
        | updates
    )


def task(**updates):
    return (
        dict(
            id=TASK,
            project=PROJECT,
            plan=PLAN,
            source=SOURCE,
            run="2" * 32,
            attempt="3" * 32,
            seed=18,
            rate=20,
            epochs=3,
            priority=5,
            after=None,
            created=AT,
            updated=AT,
            epoch=0,
            state="QUEUED",
            reason=None,
            metrics=None,
            actor=GRANT,
            extra=HIDDEN,
        )
        | updates
    )


@pytest.fixture
def endpoint(monkeypatch, tmp_path):
    state = SimpleNamespace(home=tmp_path / "独立 & 研究", calls=[], health=health(), values={})

    def call(home, action, args, *, grant):
        assert grant == GRANT and home == state.home
        state.calls.append((action, args))
        if action == "health":
            if isinstance(state.health, list):
                return state.health.pop(0)
            return state.health
        value = state.values[action]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setitem(sys.modules, "labmoor.controller.client", SimpleNamespace(call=call))
    return state


def invoke(endpoint, action, args=None, *, key=GRANT):
    result = controller.invoke(endpoint.home, key, controller.PREFIX + action, args or {}, True)
    for hidden in (HIDDEN, GRANT, "独立", str(endpoint.home)):
        assert hidden not in str(result)
    assert len(encode(result)) <= 60000
    if not result["isError"]:
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
        data = result["structuredContent"]
        assert data["untrusted"] and data["as_of"] == AT and data["expires"] == EXPIRES
        assert data["source"] == "LOCAL_RECORDS"
    return result


@pytest.mark.parametrize("role,count", [("read", 7), ("prepare", 8), ("execute", 9)])
def test_role_specific_closed_discovery_and_dispatch(endpoint, role, count):
    endpoint.health = health(role=role)
    items = controller.definitions(endpoint.home, GRANT, True)
    assert len(items) == count
    assert len(encode(items)) < 60000
    assert all(item["name"].startswith(controller.PREFIX) for item in items)
    assert all(not item["inputSchema"]["additionalProperties"] for item in items)
    assert all(not item["outputSchema"]["additionalProperties"] for item in items)
    assert sum(item["annotations"]["readOnlyHint"] for item in items) == 7
    assert HIDDEN not in str(items) and GRANT not in str(items) and PROJECT not in str(items)
    denied = ["approve", "grant", "revoke", "stop", "register", "pause", "cancel", "shell"]
    if role == "read":
        denied.append("draft")
    if role != "execute":
        denied.append("enqueue")
    for action in denied:
        result = invoke(endpoint, action, ENQUEUE if action == "enqueue" else DRAFT)
        assert result["isError"] and "NOT_SHARED" in str(result)
    assert {action for action, _ in endpoint.calls} == {"health"}


def test_legacy_and_modern_share_framing_and_projections(endpoint):
    for version in stdio.LEGACY:
        data = (
            frame(
                "initialize",
                protocolVersion=version,
                clientInfo={"name": "test", "version": "0"},
                capabilities={},
            )
            + frame("notifications/initialized", None)
            + frame("tools/list", 2)
            + frame("tools/call", 3, name="labmoor_controller_health")
        )
        output = io.BytesIO()
        assert controller.run(endpoint.home, GRANT, io.BytesIO(data), output) == 0
        hello, listing, response = [
            json.loads(line)["result"] for line in output.getvalue().splitlines()
        ]
        assert hello["serverInfo"]["name"] == "labmoor-controller"
        typed = version in stdio.LEGACY[:2]
        assert ("outputSchema" in listing["tools"][0]) == typed
        assert ("structuredContent" in response) == typed
        details = json.loads(response["content"][0]["text"])
        assert details["controller_tag"] == "0" * 16 and "counts" not in details
        assert details["instance_tag"] == "1" * 16 and "instance" not in details
    data = frame("server/discover", **META) + frame(
        "tools/call", name="labmoor_controller_health", **META
    )
    output = io.BytesIO()
    assert controller.run(endpoint.home, GRANT, io.BytesIO(data), output) == 0
    hello, response = [json.loads(line)["result"] for line in output.getvalue().splitlines()]
    assert hello["_meta"][stdio.SERVER]["name"] == "labmoor-controller"
    assert response["structuredContent"]["role"] == "execute"
    assert not endpoint.home.exists()


def test_explicit_initialized_only_mode_declines_discovery_and_per_request_calls(endpoint):
    data = (
        frame("server/discover", **META)
        + frame("tools/call", name="labmoor_controller_health", **META)
        + frame(
            "initialize",
            protocolVersion="2025-06-18",
            clientInfo={"name": "isolated", "version": "0"},
            capabilities={},
        )
        + frame("notifications/initialized", None)
        + frame("tools/list", _meta=dict(progressToken=3))
        + frame("tools/call", name="labmoor_controller_health", **META)
        + frame("tools/call", name="labmoor_controller_health")
    )
    output = io.BytesIO()
    assert controller.run(endpoint.home, GRANT, io.BytesIO(data), output, legacy=True) == 0
    discover, first, init, menu, later, health = [
        json.loads(line) for line in output.getvalue().splitlines()
    ]
    assert discover["error"]["code"] == -32601
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert len(menu["result"]["tools"]) == 9
    assert first == later and later["error"]["code"] == stdio.UNSUPPORTED
    assert later["error"]["data"]["supported"] == list(stdio.LEGACY)
    assert health["result"]["structuredContent"]["role"] == "execute"


@pytest.mark.parametrize(
    "loader,profile",
    [(stdio.briefs, {}), (stdio.grants, {"shared": True}), (stdio.study, {"study_mode": True})],
)
def test_original_profiles_must_opt_into_initialized_only(tmp_path, monkeypatch, loader, profile):
    monkeypatch.setattr(loader, "load", lambda home, key: {})
    for legacy in (False, True):
        output = io.BytesIO()
        data = io.BytesIO(frame("server/discover", **META))
        assert stdio.run(tmp_path, GRANT, data, output, legacy=legacy, **profile) == 0
        result = json.loads(output.getvalue())
        if legacy:
            assert result["error"]["code"] == -32601
        else:
            assert stdio.MODERN in result["result"]["supportedVersions"]


@pytest.mark.parametrize("key", [None, False, "", "operator", "../untrusted", "A" * 32, "a" * 33])
def test_missing_or_malformed_key_never_uses_operator_channel(endpoint, key):
    assert controller.run(endpoint.home, key, io.BytesIO(), io.BytesIO()) == 3
    assert invoke(endpoint, "tasks", key=key)["isError"]
    assert not controller.definitions(endpoint.home, key, True)
    assert not endpoint.calls


@pytest.mark.parametrize(
    "override",
    [
        {"role": "operator"},
        {"expires": None},
        {"expires": AT},
        {"project": None},
        {"api": "controller/2"},
        {"target": "other"},
        {"version": HIDDEN},
        {"build": "../hidden"},
    ],
)
def test_malformed_or_incompatible_health_refuses_tool_access(endpoint, override):
    endpoint.health = health(**override)
    assert invoke(endpoint, "tasks")["isError"]
    assert not controller.definitions(endpoint.home, GRANT, True)
    assert controller.run(endpoint.home, GRANT, io.BytesIO(), io.BytesIO()) == 3
    assert {action for action, _ in endpoint.calls} == {"health"}


def test_client_cannot_select_project_actor_or_command(endpoint):
    for action, args in (
        ("plans", dict(before=0)),
        ("tasks", dict(limit=True)),
        ("events", dict(after=-1)),
        ("task", dict(task=TASK, limit=51)),
        ("compare", dict(tasks=[TASK] * 17)),
        ("draft", dict(DRAFT, project=PROJECT)),
        ("draft", dict(DRAFT, actor=GRANT)),
        ("draft", dict(DRAFT, seeds=[True])),
        ("draft", dict(DRAFT, rates=[1.0])),
        ("draft", dict(DRAFT, priority=10)),
        ("draft", dict(DRAFT, after="bad")),
        ("enqueue", dict(ENQUEUE, grant=GRANT)),
        ("enqueue", dict(ENQUEUE, digest=SOURCE + "\n")),
        ("enqueue", dict(ENQUEUE, command=HIDDEN)),
        ("enqueue", dict(ENQUEUE, path=HIDDEN)),
        ("enqueue", dict(ENQUEUE, confirm=True)),
    ):
        assert "INVALID_ARGUMENTS" in str(invoke(endpoint, action, args))
    assert {action for action, _ in endpoint.calls} == {"health"}


def test_approval_boundary_and_numeric_views_only(endpoint):
    plan = dict(
        id=PLAN,
        project=PROJECT,
        digest=SOURCE,
        source=SOURCE,
        created=AT,
        expires=None,
        state="DRAFT",
        priority=5,
        after=None,
        actor=GRANT,
        **DRAFT,
    )
    project = dict(id=PROJECT, name=HIDDEN, source=SOURCE, created=AT)
    point = dict(
        epoch=1,
        lr=0.02,
        samples=3072,
        loss=0.5,
        val_loss=0.6,
        accuracy=0.8,
        uar=0.8,
        f1=0.7,
        log=HIDDEN,
    )
    event = dict(
        seq=5,
        at=AT,
        kind=HIDDEN,
        project=PROJECT,
        state=HIDDEN,
        task=TASK,
        actor=GRANT,
    )
    endpoint.values = dict(
        projects=dict(projects=[project]),
        draft=dict(plan=plan),
        plans=dict(items=[plan], next=99),
        tasks=dict(items=[task(reason=HIDDEN)], next=10),
        enqueue=dict(tasks=[task()]),
        task=dict(
            task=task(state="RUNNING", epoch=1, metrics=point),
            points=[point],
            next=None,
            checkpoint=SOURCE,
        ),
        events=dict(items=[event], next=5, more=False),
    )
    assert invoke(endpoint, "projects")["structuredContent"]["projects"][0]["id"] == PROJECT
    draft = invoke(endpoint, "draft", DRAFT)["structuredContent"]["plan"]
    assert "request" not in draft and draft["state"] == "DRAFT"
    assert ("draft", dict(DRAFT, project=PROJECT)) in endpoint.calls
    assert invoke(endpoint, "plans")["structuredContent"]["next"] == 99
    assert ("plans", dict(project=PROJECT)) in endpoint.calls
    assert invoke(endpoint, "enqueue", ENQUEUE)["structuredContent"]["tasks"][0]["id"] == TASK
    assert ("enqueue", ENQUEUE) in endpoint.calls
    assert invoke(endpoint, "tasks")["structuredContent"]["items"][0]["reason"] == "UNKNOWN"
    model = invoke(endpoint, "task", dict(task=TASK))["structuredContent"]
    assert model["points"][0] == model["task"]["metrics"]
    assert model["points"][0]["uar"] == 0.8
    status = invoke(endpoint, "events")["structuredContent"]
    assert status["next"] == 5 and not status["more"]
    assert status["items"][0]["kind"] == status["items"][0]["state"] == "UNKNOWN"


def test_incomplete_comparison_preserves_uncertainty(endpoint):
    from labmoor.controller import analysis

    report = analysis.compare([task()])
    endpoint.values = dict(compare=dict(report=report))
    result = invoke(endpoint, "compare", dict(tasks=[TASK]))["structuredContent"]["report"]
    assert result["n"] == 0 and result["missing"] == 1 and result["total"] == 1
    assert result["warnings"] == ["INCOMPLETE"]
    assert result["groups"][0]["metrics"]["uar"] == dict(mean=None, stdev=None)
    assert result["evidence"] == report["evidence"]


def test_stale_or_other_project_result_is_not_disclosed(endpoint):
    endpoint.values = dict(tasks=dict(items=[task()], next=None))
    for field, value in (
        ("project", "1" * 32),
        ("controller", "2" * 32),
        ("instance", "3" * 32),
        ("build", "5" * 64),
        ("role", "read"),
        ("expires", AT),
    ):
        endpoint.health = [health(), health(**{field: value})]
        result = invoke(endpoint, "tasks")
        assert result["isError"] and TASK not in str(result)
    endpoint.health = health()
    endpoint.values["tasks"] = dict(items=[task(project="4" * 32)], next=None)
    assert "NOT_SHARED" in str(invoke(endpoint, "tasks"))
    endpoint.values["task"] = dict(task=task(id="5" * 32))
    assert "NOT_SHARED" in str(invoke(endpoint, "task", dict(task=TASK)))
    endpoint.values["enqueue"] = dict(tasks=[task(plan="6" * 32)])
    assert "NOT_SHARED" in str(invoke(endpoint, "enqueue", ENQUEUE))


def test_structured_limit_and_private_failures(endpoint):
    for error in (Problem(HIDDEN), OSError(HIDDEN), RuntimeError(HIDDEN)):
        endpoint.values["plans"] = error
        assert "LOCAL_UNAVAILABLE" in str(invoke(endpoint, "plans"))
    endpoint.values["plans"] = Problem("GRANT_REVOKED", 3)
    assert "GRANT_REVOKED" in str(invoke(endpoint, "plans"))
    endpoint.values["tasks"] = dict(items=[task()] * 21, next=None)
    assert "RESULT_LIMIT" in str(invoke(endpoint, "tasks"))
    endpoint.values["tasks"] = dict(items=[task(epoch=True)], next=None)
    assert "INCOMPATIBLE" in str(invoke(endpoint, "tasks"))
    endpoint.values["tasks"] = dict(items=[task()] * 20, next=12345)
    page = invoke(endpoint, "tasks", dict(limit=20))["structuredContent"]
    assert len(page["items"]) == 20
    schema = next(
        item["outputSchema"]
        for item in controller.menu("read")
        if item["name"] == "labmoor_controller_tasks"
    )
    assert contracts.matches(schema, page)
