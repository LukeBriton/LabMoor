"""Report-only MCP projection, selector checks and signed local grant expiry."""

import io
import json
from datetime import UTC, datetime, timedelta

import pytest
from test_agent_controller import AT, EXPIRES, GRANT, HIDDEN, META, TASK, frame, invoke
from test_agent_controller import endpoint as endpoint
from test_controller_lifecycle import online as online
from test_controller_lifecycle import queue, write

from labmoor.agent import contracts, controller, stdio
from labmoor.controller import SCHEMA, SHARE_SCHEMA
from labmoor.execution import codec
from labmoor.private import Problem, encode

STAMP = "5" * 64
BUILD = "6" * 64
CONTROL = "7" * 32
INSTANCE = "8" * 32
PAIR = dict(epochs=1, baseline=20, candidate=30)
ACTIONS = ("health", "shared_summary", "shared_series", "shared_paired")
POINT = dict(epoch=1, lr=0.02, samples=3072, loss=0.6, val_loss=0.5, accuracy=0.9, f1=0.8, uar=0.7)


def health(**changes):
    return (
        dict(
            api="controller/1",
            target="local-cpu",
            schema=SCHEMA,
            version="0.1.0.dev13",
            role="report",
            controller=CONTROL,
            instance=INSTANCE,
            build=BUILD,
            at=AT,
            expires=EXPIRES,
            report_sha256=STAMP,
        )
        | changes
    )


def stats(point=None):
    return {
        k: dict(mean=point[k] if point else None, stdev=None, runtime=HIDDEN)
        for k in controller.METRICS
    }


@pytest.fixture
def shared(endpoint):
    endpoint.health = health()
    point = dict(POINT, log=HIDDEN)
    sample = dict(sample=1, seed=4, rate=20, epochs=1, state="SUCCEEDED", epoch=1, metrics=point)
    group = dict(rate=20, epochs=1, seeds=[4], used_seeds=[4], n=1, missing=0, metrics=stats(POINT))
    base = dict(report_sha256=STAMP, report=HIDDEN, source=HIDDEN, task=TASK)
    endpoint.values = {
        "shared-summary": dict(
            **base,
            created=AT,
            total=2,
            n=1,
            missing=1,
            warnings=["INCOMPLETE", "SINGLE_SEED", "UNPAIRED_SEEDS", "LEGACY_EVIDENCE"],
            samples=[
                dict(sample, task=TASK, run=HIDDEN),
                dict(sample, sample=2, rate=30, state="CANCELLED", epoch=0, metrics=None),
            ],
            groups=[
                dict(group, actor=HIDDEN),
                dict(group, rate=30, used_seeds=[], n=0, missing=1, metrics=stats()),
            ],
        ),
        "shared-series": dict(**base, sample=1, points=[point], next=None),
        "shared-paired": dict(
            **base,
            **PAIR,
            direction="candidate_minus_baseline",
            total=1,
            n=0,
            missing=1,
            pairs=[],
            excluded=[dict(seed=4, baseline=None, candidate="CANCELLED", task=TASK)],
            ignored=0,
            metrics=stats(),
            warnings=["INCOMPLETE", "NO_PAIRS"],
        ),
    }
    return endpoint


def test_exact_four_closed_tools_and_no_project_fallback(shared):
    items = controller.definitions(shared.home, GRANT, True)
    assert items == controller.menu("report")
    assert [item["name"] for item in items] == [controller.PREFIX + a for a in ACTIONS]
    assert len(encode(items)) < 60000 and STAMP not in str(items)
    for item in items:
        assert item["annotations"] == dict(
            readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
        )
        assert not item["inputSchema"]["additionalProperties"]
        assert not item["outputSchema"]["additionalProperties"]
    for role in ("read", "prepare", "execute", "submit"):
        assert all("_shared_" not in item["name"] for item in controller.menu(role))
    for action in (
        "projects",
        "plans",
        "tasks",
        "task",
        "events",
        "compare",
        "draft",
        "enqueue",
        "grants",
        "report",
        "report_export",
        "series_list",
        "approve",
        "revoke",
    ):
        assert "NOT_SHARED" in str(invoke(shared, action))
    assert {name for name, _ in shared.calls} == {"health"}


def test_typed_text_and_nested_projection_preserve_missing(shared):
    results = {}
    for item, action, args in zip(
        controller.menu("report"), ACTIONS, [{}, {}, {"sample": 1}, PAIR], strict=True
    ):
        reply = invoke(shared, action, args)
        data = reply["structuredContent"]
        assert contracts.matches(item["outputSchema"], data)
        assert data["report_sha256"] == STAMP
        assert all(v not in str(reply) for v in (TASK, CONTROL[:16], INSTANCE[:16], BUILD[:16]))
        results[action] = data
    assert set(results["health"]) == {
        "api",
        "target",
        "version",
        "schema",
        "role",
        "report_sha256",
        "as_of",
        "expires",
        "source",
        "untrusted",
    }
    summary = results["shared_summary"]
    assert summary["samples"][0]["metrics"] == POINT
    assert summary["samples"][1]["metrics"] is None
    assert summary["groups"][1]["metrics"]["f1"] == {"mean": None, "stdev": None}
    assert results["shared_series"]["points"] == [POINT]
    paired = results["shared_paired"]
    assert paired["pairs"] == [] and paired["metrics"]["loss"]["mean"] is None
    assert paired["excluded"] == [dict(seed=4, baseline=None, candidate="CANCELLED")]
    assert [(a, x) for a, x in shared.calls if a != "health"] == [
        ("shared-summary", {}),
        ("shared-series", {"sample": 1}),
        ("shared-paired", PAIR),
    ]


@pytest.mark.parametrize(
    "action,args",
    [
        ("health", {"project": TASK}),
        ("shared_summary", {"report": TASK}),
        ("shared_summary", {"request": GRANT}),
        ("shared_series", {"task": TASK}),
        ("shared_series", {"sample": 0}),
        ("shared_series", {"sample": True}),
        ("shared_series", {"sample": 17}),
        ("shared_series", {"sample": 1, "limit": 21}),
        ("shared_series", {"sample": 1, "after": -1}),
        ("shared_series", {"sample": 1, "after": 201}),
        ("shared_series", {"sample": 1, "path": HIDDEN}),
        ("shared_paired", dict(PAIR, report=TASK)),
        ("shared_paired", dict(PAIR, epochs=False)),
        ("shared_paired", dict(PAIR, baseline=0)),
        ("shared_paired", dict(PAIR, candidate=20)),
        ("shared_paired", dict(PAIR, candidate=1001)),
    ],
)
def test_bad_input_is_rejected_before_forwarding(shared, action, args):
    assert "INVALID_ARGUMENTS" in str(invoke(shared, action, args))
    assert shared.calls == [("health", {})]


def test_largest_summary_and_last_full_page_fit_stdio(shared):
    summary = shared.values["shared-summary"]
    base_sample, base_group = summary["samples"][0], summary["groups"][0]
    samples, groups = [], []
    for i in range(1, 17):
        rate = 1000 - i
        point = dict(POINT, lr=rate / 1000, epoch=200, samples=614400)
        samples.append(dict(base_sample, sample=i, rate=rate, epochs=200, epoch=200, metrics=point))
        groups.append(dict(base_group, rate=rate, epochs=200))
    summary.update(
        total=16, n=16, missing=0, warnings=["SINGLE_SEED"], samples=samples, groups=groups[::-1]
    )
    assert len(invoke(shared, "shared_summary")["structuredContent"]["groups"]) == 16
    shared.values["shared-series"].update(
        sample=16, points=[dict(point, epoch=e, samples=3072 * e) for e in range(181, 201)]
    )
    result = invoke(shared, "shared_series", dict(sample=16, after=180))["structuredContent"]
    assert len(result["points"]) == 20 and result["points"][-1] == samples[-1]["metrics"]
    assert result["next"] is None


def test_legacy_report_scope_retains_only_four_tools(shared):
    shared.health = health(schema=SHARE_SCHEMA, version="0.1.0.dev14")
    tools = controller.definitions(shared.home, GRANT, True)
    assert tools == controller.menu("report", schema=SHARE_SCHEMA)
    assert [item["name"] for item in tools] == [controller.PREFIX + a for a in ACTIONS]
    data = invoke(shared, "health")["structuredContent"]
    assert data["schema"] == SHARE_SCHEMA and contracts.matches(tools[0]["outputSchema"], data)
    assert invoke(shared, "shared_summary")["structuredContent"]["report_sha256"] == STAMP
    assert "NOT_SHARED" in str(invoke(shared, "request_review"))


def test_wrong_authority_or_expiry_withholds_completed_read(shared):
    for changes in (
        {"schema": SHARE_SCHEMA - 1},
        {"schema": SCHEMA + 1},
        {"schema": True},
        {"expires": AT},
        {"project": TASK},
        {"report_sha256": "A" * 64},
        {"report_sha256": None},
        {"role": "read"},
        {"instance": "1" * 32},
        {"controller": "2" * 32},
        {"build": "3" * 64},
        {"version": "0.1.0.dev99"},
        {"report_sha256": "4" * 64},
        {"expires": "2026-12-26T11:05:01+00:00"},
    ):
        shared.health = [health(), health(**changes)]
        answer = invoke(shared, "shared_summary")
        assert answer["isError"] and STAMP not in str(answer)
        assert shared.health == []
    for changes in ({"schema": SHARE_SCHEMA - 1}, {"mode": "RUNNING"}, {"report_sha256": ""}):
        shared.health = health(**changes)
        assert not controller.definitions(shared.home, GRANT, True)
        assert controller.run(shared.home, GRANT, io.BytesIO(), io.BytesIO()) == 3


def test_refuse_mismatched_payloads_and_sanitize_failures(shared):
    for action, args, changes in (
        ("shared_summary", {}, {"report_sha256": "9" * 64}),
        ("shared_summary", {}, {"warnings": [HIDDEN]}),
        ("shared_summary", {}, {"n": True}),
        ("shared_summary", {}, {"samples": shared.values["shared-summary"]["samples"][::-1]}),
        ("shared_series", {"sample": 1}, {"sample": 2}),
        ("shared_series", {"sample": 1}, {"points": [POINT] * 21}),
        ("shared_series", {"sample": 1}, {"points": [dict(POINT, uar=float("nan"))]}),
        ("shared_series", {"sample": 1}, {"next": 1}),
        ("shared_series", {"sample": 1, "after": 1}, {}),
        ("shared_paired", PAIR, {"candidate": 21}),
        ("shared_paired", PAIR, {"direction": HIDDEN}),
        ("shared_paired", PAIR, {"excluded": [dict(seed=4, baseline=None, candidate=HIDDEN)]}),
    ):
        name = action.replace("_", "-")
        original = shared.values[name]
        shared.values[name] = original | changes
        answer = invoke(shared, action, args)
        assert answer["isError"] and STAMP not in str(answer)
        shared.values[name] = original
    for code in ("GRANT_REVOKED", "PAIRED_GROUP_MISSING", "PAIRED_RUNTIME_MISMATCH", HIDDEN):
        shared.values["shared-paired"] = Problem(code)
        answer = invoke(shared, "shared_paired", PAIR)
        assert answer["isError"]
        assert answer["content"][0]["text"] == ("LOCAL_UNAVAILABLE" if code == HIDDEN else code)


@pytest.mark.parametrize("version", [*stdio.LEGACY, stdio.MODERN])
def test_stdio_typed_or_text_only_never_expands_a_report_grant(shared, version):
    modern = version == stdio.MODERN
    data = (
        b""
        if modern
        else (
            frame(
                "initialize",
                protocolVersion=version,
                clientInfo=dict(name="test", version="1"),
                capabilities={},
            )
            + frame("notifications/initialized", None)
        )
    )
    extra = META if modern else {}
    data += frame("tools/list", 2, **extra)
    data += frame("tools/call", 3, name=controller.PREFIX + "shared_summary", **extra)
    out = io.BytesIO()
    assert controller.run(shared.home, GRANT, io.BytesIO(data), out) == 0
    assert HIDDEN.encode() not in out.getvalue() and TASK.encode() not in out.getvalue()
    listing, reply = [json.loads(line)["result"] for line in out.getvalue().splitlines()[-2:]]
    typed = version != "2025-03-26"
    assert len(listing["tools"]) == 4
    assert all(("outputSchema" in item) == typed for item in listing["tools"])
    assert ("structuredContent" in reply) == typed
    assert json.loads(reply["content"][0]["text"])["report_sha256"] == STAMP


def test_signed_expiry_and_revocation_do_not_restore_project_access(online, monkeypatch):
    home = online.home
    write(home, "pause")
    project = write(home, "register", name="离线报告")["project"]["id"]
    task = queue(home, project, [8], 2)[0]["id"]
    write(home, "cancel", task=task)
    report = write(home, "report-save", tasks=[task])["report"]

    def grant(seconds):
        return write(
            home,
            "grant",
            project=project,
            role="report",
            seconds=seconds,
            report=report["id"],
            digest=report["sha256"],
        )["grant"]["id"]

    short, long = grant(60), grant(600)
    name = controller.PREFIX + "shared_summary"
    first = controller.invoke(home, short, name, {}, True)["structuredContent"]
    assert first["n"] == 0 and first["samples"][0]["state"] == "CANCELLED"
    assert all(value not in str(first) for value in (project, task, report["id"], short, long))
    future = (datetime.now(UTC) + timedelta(seconds=120)).isoformat(timespec="seconds")
    with monkeypatch.context() as clock:
        clock.setattr(codec, "now", lambda: future)
        assert controller.definitions(home, short, True) == []
        assert "GRANT_EXPIRED" in str(controller.invoke(home, short, name, {}, True))
        assert not controller.invoke(home, long, name, {}, True)["isError"]
    write(home, "revoke", grant=short)
    assert "GRANT_REVOKED" in str(controller.invoke(home, short, name, {}, True))
    assert "NOT_SHARED" in str(controller.invoke(home, long, controller.PREFIX + "tasks", {}, True))
