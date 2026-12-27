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
from test_controller_decisions import project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_plan_watch import complete
from test_controller_race_observer import authorize
from test_controller_racing import launch

from labmoor.agent import contracts, controller, stdio
from labmoor.controller import OBSERVER_SCHEMA, RACE_SCHEMA, operations, race_rules, worker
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
        (Problem([HIDDEN]), "LOCAL_UNAVAILABLE"),
        (ValueError(HIDDEN), "LOCAL_UNAVAILABLE"),
    ],
)
def test_only_closed_error_codes_and_no_implicit_retry(observer, error, code):
    observer.values["race-curve"] = error
    reply = invoke(observer, "race_curve", SELECTION)
    assert reply == dict(content=[dict(type="text", text=code)], isError=True)
    assert observer.calls == [("health", {}), ("race-curve", SELECTION)]


@pytest.mark.parametrize("goal,wrong", [(None, "TIED"), (500, "TARGET_MET")])
def test_exact_threshold_and_selection_do_not_follow_display_rounding(observer, goal, wrong):
    # A mean below 0.5 can round to 0.5 in the reported value.
    def score(seed, rate):
        if goal is None:
            return math.nextafter(0.5, 0.0) if rate == 1 and seed == 0 else 0.5
        if rate == 1:
            return 0.25
        return math.nextafter(0.5, 0.0) if seed == 0 else 0.5

    observer.health["goal"] = goal
    search = projection(visible=1, rates=(1, 50), epochs=(1, 2), measure=score, goal=goal)
    decision = search["rounds"][0]["decision"]
    assert [g["mean"] for g in decision["groups"]] == [0.5 if goal is None else 0.25, 0.5]
    assert decision["selected"] == [50]
    observer.values["race-status"]["search"] = search
    assert invoke(observer, "race_status")["structuredContent"]["search"] == search
    decision.update(outcome=wrong, selected=[])
    seal(search)
    assert "RACE_DAMAGED" in str(invoke(observer, "race_status"))


@pytest.mark.parametrize(
    "options,expected",
    [
        (dict(visible=1), "PROMOTE"),
        (dict(state="INPUT_CHANGED"), "PROMOTE"),
        (dict(metric="uar", state="CLOSED", trial_states=("RUNNING",)), "WAIT"),
        (dict(metric="f1", state="EXPIRED", trial_states=("CANCEL_REQUESTED",)), "WAIT"),
        (dict(state="RETIRED", trial_states=("BLOCKED",)), "INCOMPLETE"),
        (dict(trial_states=("FAILED", "QUEUED")), "INCOMPLETE"),
        (dict(state="INCOMPLETE", trial_states=("INTERRUPTED", "CANCELLED")), "INCOMPLETE"),
        (dict(visible=1, state="TIED", measure=lambda *_: 0.5), "TIED"),
        (dict(visible=1, state="TARGET_MET", goal=625), "TARGET_MET"),
        (dict(visible=1, state="TARGET_MET", goal=1000000, metric="val_loss"), "TARGET_MET"),
        (dict(metric="val_loss", state="COMPLETE", goal=0, visible=3), "COMPLETE"),
        (dict(epochs=(1, 200), state="COMPLETE", rates=(1, 1000)), "COMPLETE"),
        (dict(epochs=(2, 5), state="COMPLETE", rates=(1, 2, 3, 4)), "COMPLETE"),
    ],
)
def test_round_progress_and_administrative_endings(observer, options, expected):
    search = projection(**options)
    observer.health.update(metric=search["metric"], goal=search["goal"])
    observer.values["race-status"]["search"] = search
    assert search["rounds"][-1]["decision"]["outcome"] == expected
    assert invoke(observer, "race_status")["structuredContent"]["search"] == search


@pytest.mark.parametrize("visible", [1, 2, 3])
def test_full_capacity_fits_the_same_stdio_frame_at_every_stage(observer, visible):
    search = projection(
        visible=visible, seeds=(0, 1, 2, 999999), rates=(1, 2, 3, 1000), epochs=(198, 199, 200)
    )
    assert search["max_trials"] == 28 and search["max_work"] == 5560
    observer.values["race-status"]["search"] = search
    assert invoke(observer, "race_status")["structuredContent"]["search"] == search


@pytest.mark.parametrize(
    "path,value",
    [
        ("format", HIDDEN),
        ("evidence", "f" * 64),
        ("search_ref", OTHER),
        ("metric", "uar"),
        ("goal", 0),
        ("project", PROJECT),
        ("state", "COMPLETE"),
        ("state", "INCOMPLETE"),
        ("direction", "minimize"),
        ("used_trials", 11),
        ("max_trials", 11),
        ("used_work", 27),
        ("max_work", 41),
        ("max_work", 36),
        ("max_work", 430),
        ("rounds.0.index", True),
        ("rounds.0.epochs", 0),
        ("rounds.0.plan", PLAN),
        ("rounds.1.index", 1),
        ("rounds.1.total", 5),
        ("rounds.1.finished", 3),
        ("rounds.1.completed_epochs", 15),
        ("rounds.0.trials.0.id", TASK),
        ("rounds.0.trials.0.seed", 999999),
        ("rounds.0.trials.0.epoch", 1),
        ("rounds.0.trials.0.state", "QUEUED"),
        ("rounds.1.trials.0.rate", 1),
        ("rounds.1.trials.0.value", None),
        ("rounds.1.trials.0.value", 1.001),
        ("rounds.1.trials.0.value", True),
        ("rounds.1.trials.0.value", 0.7),
        ("rounds.0.decision.groups.0.rank", 1),
        ("rounds.0.decision.groups.0.rate", 50),
        ("rounds.0.decision.groups.0.n", 1),
        ("rounds.0.decision.groups.0.stdev", 0.0),
        ("rounds.0.decision.groups.0.mean", 0.12),
        ("rounds.0.decision.selected", [1000, 50]),
        ("rounds.1.decision.direction", "minimize"),
        ("rounds.1.decision.note", HIDDEN),
        ("rounds.1.decision.outcome", "COMPLETE"),
    ],
)
def test_recomputing_the_digest_cannot_excuse_invalid_rounds(observer, path, value):
    search = observer.values["race-status"]["search"]
    *keys, field = path.split(".")
    row = search
    for k in keys:
        row = row[int(k) if k.isdecimal() else k]
    row[field] = value
    if field != "evidence":
        seal(search)
    result = invoke(observer, "race_status")
    assert result["isError"] and "structuredContent" not in result


def test_future_work_requires_feasible_epochs_and_promotion_cannot_skip_a_seed(observer):
    # Six tasks at epoch 2 have used 12 epochs. The remaining 4+2 tasks require
    # distinct, increasing budgets of at least 3 and 4 epochs, i.e. 20 more epochs.
    for budget in (18, 30, 33, 1212):
        search = projection(visible=1)
        search["max_work"] = budget
        observer.values["race-status"]["search"] = seal(search)
        assert "RACE_DAMAGED" in str(invoke(observer, "race_status"))
    for change in (dict(seeds=(2, 999999)), dict(rates=(1, 20, 1000))):
        search = projection()
        # Both rounds are independently valid. Their grids must also agree across rounds.
        search["rounds"][1] = projection(**change)["rounds"][1]
        observer.values["race-status"]["search"] = seal(search)
        assert "RACE_DAMAGED" in str(invoke(observer, "race_status"))


@pytest.mark.parametrize(
    "edit",
    [
        dict(search_ref=OTHER),
        dict(metric="f1"),
        dict(index=1),
        dict(rate=900),
        dict(seed=1),
        dict(next=4),
        dict(plan_digest=SOURCE),
        dict(points=[dict(epoch=1, value=0.1, task=TASK)]),
        dict(points=[dict(epoch=1, value=0.8), dict(epoch=1, value=0.8)]),
        dict(points=[dict(epoch=2, value=0.2)]),
        dict(points=[dict(epoch=1, value=1.1)]),
        dict(points=[dict(epoch=1, value=math.inf)]),
        dict(points=[dict(epoch=1, value=math.nan)]),
    ],
)
def test_bad_curve_page_never_leaves_the_client(observer, edit):
    observer.values["race-curve"]["curve"].update(edit)
    assert invoke(observer, "race_curve", SELECTION)["isError"]


def test_curve_cursors_and_boundaries(observer):
    page = observer.values["race-curve"]["curve"]
    points = page["points"]
    assert invoke(observer, "race_curve", dict(SELECTION, limit=2))["isError"]
    page.update(points=points[:2], next=2)
    first = invoke(observer, "race_curve", dict(SELECTION, limit=2))["structuredContent"]
    page.update(points=points[2:], next=None)
    second = invoke(observer, "race_curve", dict(SELECTION, after=first["curve"]["next"]))
    assert first["curve"]["points"] + second["structuredContent"]["curve"]["points"] == points
    page.update(points=[dict(epoch=n, value=0.2) for n in range(151, 201)], next=200)
    args = dict(SELECTION, after=150, limit=50)
    assert invoke(observer, "race_curve", args)["isError"]
    page["next"] = None
    assert invoke(observer, "race_curve", args)["structuredContent"]["curve"] == page
    page.update(points=[])
    assert not invoke(observer, "race_curve", dict(SELECTION, after=200))["isError"]


def test_sqlite_projection_during_promotion_and_revocation(service, monkeypatch):
    """Use the real grant and CPU ledger. Only the local IPC transport is replaced."""
    key = project(service)
    receipt = launch(service, key, epochs=[1, 3])
    token = authorize(service, receipt)
    home = service.root.home
    revoke = False

    def local_call(path, grant, action, args):
        assert path == home and grant == token
        before = service.db.total_changes
        result = operations.handle(service, action, args, grant)
        assert before == service.db.total_changes
        if revoke and action == "race-status":
            write(service, "revoke", grant=grant)
        return result

    monkeypatch.setattr(controller, "_call", local_call)

    def read(action, **kwargs):
        out = controller.invoke(home, token, controller.PREFIX + action, kwargs, True)
        for secret in (key, token, receipt["id"], receipt["digest"], *receipt["plans"]):
            assert secret not in str(out)
        return out

    assert len(controller.definitions(home, token, True)) == 3
    data = read("race_status")["structuredContent"]["search"]
    assert data["search_ref"] == digest([FORMAT, receipt["id"], receipt["digest"]])
    assert data["rounds"][0]["decision"]["outcome"] == "WAIT"
    assert "INVALID_REQUEST" in str(read("race_curve", index=2, seed=2, rate=80))
    while item := worker.claim(service):
        complete(service, item)
    table = read("race_status")["structuredContent"]["search"]
    assert table["state"] == "COMPLETE" and table["search_ref"] == data["search_ref"]
    final = table["rounds"][1]["trials"][0]
    selector = dict(index=2, seed=final["seed"], rate=final["rate"])
    page = read("race_curve", **selector, limit=2)["structuredContent"]["curve"]
    assert page["next"] == 2
    end = read("race_curve", **selector, after=page["next"])["structuredContent"]["curve"]
    assert end["points"] == [dict(epoch=3, value=final["value"])] and end["next"] is None
    revoke = True
    withheld = read("race_status")
    assert "GRANT_REVOKED" in str(withheld) and "structuredContent" not in withheld
    assert not controller.definitions(home, token, True)
