"""In-process MCP client against a real loopback controller and disposable SQLite root."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from labmoor.agent import stdio
from labmoor.controller import client, identity, lifecycle, store
from labmoor.execution import codec
from labmoor.private import Problem, encode


@pytest.fixture
def service(tmp_path):
    home = tmp_path / "研究 & stdio"
    store.initialize(home)
    with ThreadPoolExecutor(max_workers=1) as executor:
        running = executor.submit(lifecycle.serve, home)
        try:
            deadline = time.monotonic() + 10
            while not running.done() and time.monotonic() < deadline:
                try:
                    client.call(home, "health", {})
                except Problem as exc:
                    if exc.code != "SERVICE_UNAVAILABLE":
                        raise
                    time.sleep(0.05)
                else:
                    yield home
                    return
            if running.done():
                running.result()
            pytest.fail("Isolated controller failed to start")
        finally:
            if not running.done():
                lifecycle.stop(home)
            running.result(timeout=10)


def operator(home, operation, **args):
    return client.call(home, operation, dict(request=identity.new_id(), **args))


def invoke(session, action, **args):
    frame = dict(
        jsonrpc="2.0",
        method="tools/call",
        id=1,
        params={
            "_meta": {stdio.VERSION: stdio.MODERN, stdio.CAPS: {}},
            "name": "labmoor_controller_" + action,
            "arguments": args,
        },
    )
    msg = session.receive(encode(frame))["result"]
    assert session.key not in str(msg)
    return msg


def test_grant_expiry_and_revocation_override_saved_results(service, monkeypatch):
    home = service
    project = operator(home, "register", name="private fixture")["project"]["id"]

    def session(seconds):
        result = operator(home, "grant", project=project, role="prepare", seconds=seconds)["grant"]
        return stdio.Session(home, result["id"], controller_mode=True)

    short = session(60)
    keep = session(1800)
    args = dict(request=identity.new_id(), seeds=[1, 22], rates=[70], epochs=3)
    created = invoke(short, "draft", **args)["structuredContent"]["plan"]
    assert invoke(short, "draft", **args)["structuredContent"]["plan"] == created
    assert len(invoke(keep, "plans")["structuredContent"]["items"]) == 1
    future = (datetime.now(UTC) + timedelta(seconds=120)).isoformat(timespec="seconds")
    with monkeypatch.context() as clock:
        # Simulate only the wall clock. Keep the signed transport and real ledger intact.
        clock.setattr(codec, "now", lambda: future)
        expired = invoke(short, "draft", **args)
        assert expired["isError"] and "GRANT_EXPIRED" in str(expired)
        assert created["id"] not in str(expired)
        assert not invoke(keep, "projects")["isError"]
    operator(home, "revoke", grant=short.key)
    closed = invoke(short, "draft", **args)
    assert closed["isError"] and "GRANT_REVOKED" in str(closed)
    assert created["id"] not in str(closed)
    assert invoke(keep, "plans")["structuredContent"]["items"] == [created]


def test_approved_grid_retains_project_visibility_and_attempts(service):
    home = service
    operator(home, "pause")
    a, b = [operator(home, "register", name=name)["project"]["id"] for name in ("A", "B")]

    def session(project):
        info = operator(home, "grant", project=project, role="execute", seconds=300)["grant"]
        return stdio.Session(home, info["id"], controller_mode=True)

    first, second = session(a), session(b)
    draft = invoke(first, "draft", seeds=[9], rates=[40], epochs=1, request=identity.new_id())
    plan = draft["structuredContent"]["plan"]
    assert "NOT_SHARED" in str(invoke(first, "approve", plan=plan["id"], digest=plan["digest"]))
    review = dict(plan=plan["id"], digest=plan["digest"])
    operator(home, "approve", **review)
    assert "UNKNOWN_PLAN" in str(invoke(second, "enqueue", request=identity.new_id(), **review))
    args = dict(request=identity.new_id(), **review)
    row = invoke(first, "enqueue", **args)["structuredContent"]["tasks"][0]
    assert row["state"] == "QUEUED" and row["project"] == a
    assert "UNKNOWN_TASK" in str(invoke(second, "task", task=row["id"]))
    assert invoke(second, "tasks")["structuredContent"]["items"] == []
    assert invoke(first, "enqueue", **args)["structuredContent"]["tasks"] == [row]
    operator(home, "resume")
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        details = invoke(first, "task", task=row["id"])["structuredContent"]
        if details["task"]["state"] == "SUCCEEDED":
            break
        time.sleep(0.1)
    else:
        pytest.fail("Synthetic CPU trial failed to finish")
    assert details["task"]["attempt"] == row["attempt"]
    assert details["task"]["metrics"] == details["points"][0] and details["checkpoint"]
    report = invoke(first, "compare", tasks=[row["id"]])["structuredContent"]["report"]
    assert report["warnings"] == ["SINGLE_SEED"] and report["n"] == 1
    assert report["groups"][0]["metrics"]["f1"]["stdev"] is None
