"""Validate the signed IPC projection at the MCP boundary, without opening a controller."""

from __future__ import annotations

import io
import json
import math
from itertools import product

import pytest
from test_agent_controller import (
    AT,
    EXPIRES,
    GRANT,
    HIDDEN,
    META,
    PLAN,
    PROJECT,
    SOURCE,
    TASK,
    frame,
    health,
    invoke,
)
from test_agent_controller import endpoint as endpoint

from labmoor.agent import contracts, controller, stdio
from labmoor.controller import OBSERVER_SCHEMA, RACE_SCHEMA, race_rules
from labmoor.private import Problem, digest, encode

FORMAT = "race-observer-1"
RACE = "6" * 32
REF = digest([FORMAT, RACE, SOURCE])
OTHER = digest([FORMAT, "7" * 32, SOURCE])
SELECTION = dict(index=2, seed=999999, rate=1000)
ACTIONS = ("health", "race_status", "race_curve")


def seal(search):
    search["evidence"] = digest({k: v for k, v in search.items() if k != "evidence"})
    return search


def projection(
    *,
    metric="accuracy",
    goal=None,
    rates=(1, 50, 1000),
    seeds=(0, 999999),
    epochs=(2, 4, 7),
    visible=2,
    state="ACTIVE",
    trial_states=(),
    measure=lambda seed, rate: rate / 2000 + (seed % 2) / 4,
):
    """Produce reference decisions using real grids before stripping private identifiers."""
    spec = dict(
        project=PROJECT,
        seeds=list(seeds),
        rates=list(rates),
        epochs=list(epochs),
        metric=metric,
        target=goal,
    )
    preview = race_rules.preview(spec, controller="1" * 32, source=SOURCE, runtime="2" * 64)
    current = list(rates)
    rounds = []
    for stage in preview["stages"][:visible]:
        index, limit = stage["index"], stage["epochs"]
        statuses = trial_states if index == visible else ()
        trials = []
        for i, (seed, rate) in enumerate(product(seeds, current)):
            status = statuses[i] if i < len(statuses) else "SUCCEEDED"
            epoch = limit if status == "SUCCEEDED" else limit - 1
            trials.append(
                dict(
                    id=f"{index * 16 + i:032x}",
                    seed=seed,
                    rate=rate,
                    state=status,
                    epoch=0 if status in ("QUEUED", "BLOCKED") else epoch,
                    value=measure(seed, rate) if status == "SUCCEEDED" else None,
                )
            )
        decision = race_rules.decide(preview, index, current, trials)
        for row in trials:
            del row["id"]
        rounds.append(
            dict(
                index=index,
                epochs=limit,
                total=len(trials),
                finished=sum(
                    r["state"] not in ("RUNNING", "QUEUED", "CANCEL_REQUESTED") for r in trials
                ),
                completed_epochs=sum(r["epoch"] for r in trials),
                trials=trials,
                decision=decision,
            )
        )
        current = decision["selected"]
    return seal(
        dict(
            format=FORMAT,
            search_ref=REF,
            metric=metric,
            goal=goal,
            state=state,
            direction=preview["direction"],
            max_trials=preview["max_trials"],
            max_work=preview["max_work"],
            used_trials=sum(r["total"] for r in rounds),
            used_work=sum(r["epochs"] * r["total"] for r in rounds),
            rounds=rounds,
        )
    )


@pytest.fixture
def observer(endpoint):
    endpoint.health = dict(
        role="race",
        schema=OBSERVER_SCHEMA,
        api="controller/1",
        target="local-cpu",
        version="0.1.0.dev23",
        controller="1" * 32,
        instance="2" * 32,
        build="3" * 64,
        at=AT,
        expires=EXPIRES,
        search_ref=REF,
        metric="accuracy",
        goal=None,
    )
    endpoint.values = {
        "race-status": dict(search=projection()),
        "race-curve": dict(
            curve=dict(
                search_ref=REF,
                metric="accuracy",
                **SELECTION,
                points=[dict(epoch=i, value=v) for i, v in enumerate([0.5, 0.7, 0.8, 0.75], 1)],
                next=None,
            )
        ),
    }
    return endpoint


def test_only_three_read_only_tools_and_closed_outputs(observer):
    items = controller.definitions(observer.home, GRANT, True)
    assert items == controller.menu("race", schema=8011)
    assert [t["name"] for t in items] == [controller.PREFIX + name for name in ACTIONS]
    assert len(encode(items)) < 60000
    for tool, name, args in zip(items, ACTIONS, [{}, {}, SELECTION], strict=True):
        assert tool["annotations"]["readOnlyHint"] and not tool["annotations"]["openWorldHint"]
        assert not tool["inputSchema"]["additionalProperties"]
        assert not tool["outputSchema"]["additionalProperties"]
        observer.calls.clear()
        reply = invoke(observer, name, args)
        data = reply["structuredContent"]
        assert contracts.matches(tool["outputSchema"], data)
        assert observer.calls[0] == observer.calls[-1] == ("health", {})
        if name == "health":
            assert set(data) == {
                "api",
                "target",
                "schema",
                "version",
                "role",
                "search_ref",
                "metric",
                "goal",
                "as_of",
                "expires",
                "source",
                "untrusted",
            }
        else:
            assert observer.calls[1:-1] == [(name.replace("_", "-"), args)]
            key = "search" if name == "race_status" else "curve"
            assert set(data) == {key, "as_of", "expires", "source", "untrusted"}
        hidden = (PROJECT, RACE, PLAN, TASK, SOURCE, "1" * 32, "2" * 32, "3" * 64)
        assert all(v not in str(reply) for v in hidden)
        plain = controller.invoke(observer.home, GRANT, tool["name"], args, False)
        assert plain["content"] == reply["content"] and "structuredContent" not in plain


@pytest.mark.parametrize("version", [*stdio.LEGACY, stdio.MODERN])
def test_stdio_session_never_expands_a_search_grant(observer, version):
    modern = version == stdio.MODERN
    options = META if modern else {}
    request = (
        frame("server/discover", **META)
        if modern
        else frame(
            "initialize",
            protocolVersion=version,
            clientInfo=dict(name="test", version="0"),
            capabilities={},
        )
        + frame("notifications/initialized", None)
    )
    request += frame("tools/list", 2, **options)
    request += frame("tools/call", 3, name=controller.PREFIX + "race_status", **options)
    response = io.BytesIO()
    assert controller.run(observer.home, GRANT, io.BytesIO(request), response) == 0
    _, listing, result = [json.loads(line)["result"] for line in response.getvalue().splitlines()]
    typed = modern or version in stdio.LEGACY[:2]
    assert listing["tools"] == controller.definitions(observer.home, GRANT, typed)
    assert all(("outputSchema" in t) == typed for t in listing["tools"])
    assert ("structuredContent" in result) == typed
    assert json.loads(result["content"][0]["text"])["search"] == projection()
    assert not observer.home.exists()


@pytest.mark.parametrize("schema", range(8006, 8012))
def test_existing_roles_keep_their_contracts(schema):
    for role in ("read", "prepare", "execute", "submit", "report", "watch"):
        if role == "watch" and schema < 8009:
            with pytest.raises(Problem, match="INCOMPATIBLE"):
                controller.menu(role, schema=schema)
            continue
        items = controller.menu(role, schema=schema)
        assert all("race" not in item["name"] for item in items)
        assert "search_ref" not in str(items)
    if schema != OBSERVER_SCHEMA:
        with pytest.raises(Problem, match="INCOMPATIBLE"):
            controller.menu("race", schema=schema)


def test_observer_cannot_invoke_other_readers_or_writers(observer):
    for action in (
        "projects",
        "plans",
        "events",
        "tasks",
        "task",
        "compare",
        "watch_status",
        "watch_curve",
        "shared_summary",
        "races",
        "race",
        "race_start",
        "race_preview",
        "race_close",
        "grant",
        "revoke",
        "approve",
        "enqueue",
        "draft",
        "cancel",
        "stop",
    ):
        assert "NOT_SHARED" in str(invoke(observer, action))
    assert set(action for action, _ in observer.calls) == {"health"}


@pytest.mark.parametrize("kind", ["RACE_STARTED", "RACE_ROUND", "RACE_ENDED"])
def test_search_events_cannot_be_relabelled_as_unknown_project_events(endpoint, kind):
    endpoint.health = health(schema=OBSERVER_SCHEMA, role="read")
    event = dict(seq=1, kind=kind, at=AT, project=PROJECT, task=None, state="ACTIVE", subject=RACE)
    endpoint.values["events"] = dict(items=[event], next=1, more=False)
    assert "NOT_SHARED" in str(invoke(endpoint, "events"))


@pytest.mark.parametrize(
    "edit",
    [
        dict(schema=RACE_SCHEMA),
        dict(schema=8011.0),
        dict(schema=8012),
        dict(role="read"),
        dict(role="watch"),
        dict(expires=AT),
        dict(expires="2026-12-27T11:00:01+00:00"),
        dict(project=PROJECT),
        dict(permit={}),
        dict(report_sha256=SOURCE),
        dict(plan_digest=SOURCE),
        dict(search=dict(race=RACE, digest=SOURCE)),
        dict(search_ref="7" * 63),
        dict(metric="loss"),
        dict(goal=-1),
        dict(goal=True),
        dict(goal=1001),
        dict(metric="val_loss", goal=1000001),
        dict(goal=1.0),
        dict(version=HIDDEN),
    ],
)
def test_invalid_or_mixed_grants_cannot_open_the_menu(observer, edit):
    observer.health.update(edit)
    assert controller.definitions(observer.home, GRANT, True) == []
    assert "GRANT_DENIED" in str(invoke(observer, "race_status"))
    assert {a for a, _ in observer.calls} == {"health"}


@pytest.mark.parametrize("field", ["search_ref", "metric", "goal", "schema", "expires"])
def test_missing_binding_never_degrades_to_project_reader(observer, field):
    del observer.health[field]
    assert not controller.definitions(observer.home, GRANT, True)
    observer.health = health(role="read", schema=8011, search_ref=REF)
    assert not controller.definitions(observer.home, GRANT, True)
    assert "GRANT_DENIED" in str(invoke(observer, "projects"))


@pytest.mark.parametrize(
    "edit",
    [
        dict(controller="4" * 32),
        dict(instance="5" * 32),
        dict(build="8" * 64),
        dict(version="0.1.0.dev24"),
        dict(search_ref=OTHER),
        dict(metric="uar"),
        dict(goal=0),
        dict(expires="2026-12-26T11:01:00+00:00"),
        dict(at=EXPIRES),
    ],
)
def test_recheck_withholds_a_ready_curve_on_rebinding_or_expiry(observer, edit):
    observer.health = [observer.health, dict(observer.health, **edit)]
    result = invoke(observer, "race_curve", SELECTION)
    assert "GRANT_DENIED" in str(result)
    assert "structuredContent" not in result and REF not in str(result)
    assert observer.calls == [("health", {}), ("race-curve", SELECTION), ("health", {})]


@pytest.mark.parametrize(
    "action, args",
    [
        ("health", dict(race=RACE)),
        ("race_status", dict(metric="f1")),
        ("race_status", dict(search_ref=REF)),
        ("race_status", dict(project=PROJECT)),
        ("race_curve", {}),
        ("race_curve", dict(seed=5, rate=100)),
        ("race_curve", dict(SELECTION, index=0)),
        ("race_curve", dict(SELECTION, index=4)),
        ("race_curve", dict(SELECTION, index=True)),
        ("race_curve", dict(SELECTION, seed=-1)),
        ("race_curve", dict(SELECTION, seed=1000000)),
        ("race_curve", dict(SELECTION, rate=0)),
        ("race_curve", dict(SELECTION, rate=1001)),
        ("race_curve", dict(SELECTION, after=201)),
        ("race_curve", dict(SELECTION, after=-1)),
        ("race_curve", dict(SELECTION, limit=0)),
        ("race_curve", dict(SELECTION, limit=51)),
        ("race_curve", dict(SELECTION, grant=GRANT)),
        ("race_curve", dict(SELECTION, path=HIDDEN)),
    ],
)
def test_invalid_input_does_not_reach_the_observation_action(observer, action, args):
    assert "INVALID_ARGUMENTS" in str(invoke(observer, action, args))
    assert observer.calls == [("health", {})]


@pytest.mark.parametrize(
    "error, code",
    [
        (Problem("INVALID_REQUEST"), "INVALID_REQUEST"),
        (Problem("GRANT_REVOKED"), "GRANT_REVOKED"),
        (Problem("GRANT_EXPIRED"), "GRANT_EXPIRED"),
        (Problem("RACE_DAMAGED"), "RACE_DAMAGED"),
        (Problem("UNKNOWN_RACE"), "LOCAL_UNAVAILABLE"),
        (Problem(HIDDEN), "LOCAL_UNAVAILABLE"),
        (ValueError(HIDDEN), "LOCAL_UNAVAILABLE"),
    ],
)
def test_only_closed_error_codes_and_no_implicit_retry(observer, error, code):
    observer.values["race-curve"] = error
    reply = invoke(observer, "race_curve", SELECTION)
    assert reply == dict(content=[dict(type="text", text=code)], isError=True)
    assert observer.calls == [("health", {}), ("race-curve", SELECTION)]


def test_exact_threshold_and_selection_do_not_follow_display_rounding(observer):
    # One mean is strictly below 0.5 even though the displayed binary means coincide.
    def score(seed, rate):
        return math.nextafter(0.5, 0.0) if rate == 1 and seed == 0 else 0.5

    search = projection(visible=1, rates=(1, 50), epochs=(1, 2), measure=score)
    decision = search["rounds"][0]["decision"]
    assert [g["mean"] for g in decision["groups"]] == [0.5, 0.5]
    assert decision["selected"] == [50]
    observer.values["race-status"]["search"] = search
    assert invoke(observer, "race_status")["structuredContent"]["search"] == search
    decision.update(outcome="TIED", selected=[])
    seal(search)
    assert "RACE_DAMAGED" in str(invoke(observer, "race_status"))
