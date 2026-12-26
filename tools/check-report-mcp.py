"""Exercise two report-only stdio clients in a disposable local CPU controller.

Use the chosen LabMoor Python with -I -B. Optional Codex uses the established disposable
client with an unavailable loopback provider. No model turn, user profile or existing root.
"""

from __future__ import annotations

import argparse
import json
import runpy
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import labmoor
from labmoor import capabilities
from labmoor.agent import controller
from labmoor.controller import client

COMMON = runpy.run_path(str(Path(__file__).with_name("check-controller-mcp.py")))
cli, operator, problem = (COMMON[name] for name in ("cli", "operator", "problem"))
PAIR = dict(epochs=3, baseline=40, candidate=80)
TOOLS = ("health", "shared_summary", "shared_series", "shared_paired")


def reports(home):
    operator(home, "pause")
    project = operator(home, "register", name=COMMON["NAMES"][0])["project"]
    plan = operator(
        home, "draft", project=project["id"], rates=[40, 80], seeds=[3, 7, 11], epochs=3
    )["plan"]
    review = dict(plan=plan["id"], digest=plan["digest"])
    operator(home, "approve", **review)
    rows = operator(home, "enqueue", **review)["tasks"]
    assert len(rows) == 6 and all(row["state"] == "QUEUED" for row in rows)
    cancelled = next(row for row in rows if row["seed"] == 11 and row["rate"] == 80)
    operator(home, "cancel", task=cancelled["id"])
    operator(home, "resume")
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        tasks = client.call(home, "tasks", {})["items"]
        if all(t["state"] in {"CANCELLED", "SUCCEEDED"} for t in tasks):
            break
        time.sleep(0.1)
    else:
        raise AssertionError("Local synthetic trials did not finish")
    assert sum(row["state"] == "SUCCEEDED" for row in tasks) == 5
    snapshots = [
        operator(home, "report-save", tasks=[t["id"] for t in group])["report"]
        for group in (tasks, [t for t in tasks if t["seed"] == 7])
    ]
    assert snapshots[0]["sha256"] != snapshots[1]["sha256"]
    private = [
        *COMMON["NAMES"],
        str(home),
        project["id"],
        project["source"],
        plan["id"],
        plan["digest"],
        *(t[k] for t in tasks for k in ("id", "run", "attempt")),
        *(r[k] for r in snapshots for k in ("id", "input_sha256", "csv_sha256")),
    ]
    return snapshots, private


def compare(home, peer, snapshot):
    report = snapshot["id"]
    stamp = snapshot["sha256"]
    evidence = client.call(home, "report", dict(report=report))
    summary = peer.call("shared_summary")
    assert summary["report_sha256"] == peer.call("health")["report_sha256"] == stamp
    assert summary["groups"] == evidence["comparison"]["groups"]
    for key in ("created", "total", "n", "missing", "warnings"):
        assert summary[key] == snapshot[key]
    fields = ("seed", "rate", "epochs", "state", "epoch", "metrics")
    for i, (sample, task) in enumerate(zip(summary["samples"], evidence["tasks"], strict=True), 1):
        assert sample == dict(sample=i, **{key: task[key] for key in fields})
        expected = client.call(home, "report-series", dict(report=report, task=task["id"]))
        page = peer.call("shared_series", sample=i, limit=2)
        assert page["report_sha256"] == stamp and page["sample"] == i
        if task["state"] == "CANCELLED":
            assert page["points"] == expected["points"] == [] and page["next"] is None
        else:
            assert page["next"] == 2
            end = peer.call("shared_series", sample=i, after=page["next"])
            assert end["next"] is None and end["report_sha256"] == stamp
            assert page["points"] + end["points"] == expected["points"]
            assert end["points"][-1] == task["metrics"]
    paired = peer.call("shared_paired", **PAIR)
    exact = client.call(home, "report-paired", dict(report=report, **PAIR))["paired"]
    for field in (
        *PAIR,
        "direction",
        "total",
        "n",
        "missing",
        "metrics",
        "warnings",
        "report_sha256",
    ):
        assert paired[field] == exact[field]
    assert paired["pairs"] == [dict(seed=row["seed"], delta=row["delta"]) for row in exact["pairs"]]
    assert paired["ignored"] == len(exact["ignored"]) == 0
    if snapshot["missing"]:
        assert paired["excluded"] == [dict(seed=11, baseline=None, candidate="CANCELLED")]
        assert paired["n"] == 2 and paired["metrics"]["loss"]["stdev"] is not None
    else:
        assert paired["excluded"] == [] and paired["n"] == 1
        assert paired["metrics"]["loss"]["stdev"] is None
    return summary


def codex_profile(exe, home, grant, peer):
    helper = runpy.run_path(str(Path(__file__).with_name("check-codex.py")))
    child, project = helper["client"](
        home.parent / "disposable-client",
        exe,
        Path(sys.executable),
        home,
        controller_grant=grant,
        legacy=True,
    )
    try:
        rpc, thread, status = helper["initialize"](child, project)
        (server,) = status["data"]
        assert server["name"] == "labmoor_controller"
        assert set(server["tools"]) == {controller.PREFIX + name for name in TOOLS}

        def call(index, action, **args):
            name = controller.PREFIX + action
            message = dict(threadId=thread, server=server["name"], tool=name, arguments=args)
            result = rpc("mcpServer/tool/call", message, index)
            assert not any(value in str(result) for value in peer.forbidden)
            return result

        for i, (verb, args) in enumerate(zip(TOOLS, [{}, {}, {"sample": 1}, PAIR], strict=True), 4):
            data = call(i, verb, **args)["structuredContent"]
            expected = peer.call(verb, **args)
            assert data.keys() == expected.keys()
            assert all(data[k] == expected[k] for k in data if k != "as_of")
        operator(home, "revoke", grant=grant)
        assert call(8, "shared_summary")["isError"]
    finally:
        helper["finish_client"](child)


def check(home, codex):
    snapshots, private = reports(home)
    grants = [
        operator(
            home,
            "grant",
            role="report",
            seconds=600,
            project=r["project"],
            report=r["id"],
            digest=r["sha256"],
        )["grant"]
        for r in snapshots
    ]
    keys = [grant["id"] for grant in grants]
    prior = client.call(home, "health", {})
    private.extend([*keys, prior["build"], prior["controller"][:16], prior["instance"][:16]])
    with ExitStack() as stack:
        peers = []
        for i, key in enumerate(keys):
            peer = COMMON["Session"](home, key, [*private, snapshots[1 - i]["sha256"]])
            stack.callback(peer.close)
            peer.initialize("report")
            assert set(peer.call("health")) == {
                "api",
                "schema",
                "version",
                "target",
                "role",
                "report_sha256",
                "as_of",
                "expires",
                "source",
                "untrusted",
            }
            peers.append(peer)
        left, right = peers
        assert left.process.pid != right.process.pid
        for action in ("tasks", "projects", "report", "report_export", "series_list", "enqueue"):
            problem(left.invoke(action), "NOT_SHARED")
        problem(left.invoke("shared_summary", report=snapshots[1]["id"]), "INVALID_ARGUMENTS")
        problem(right.invoke("shared_series", sample=3), "INVALID_REQUEST")
        problem(
            left.invoke("shared_paired", epochs=3, baseline=40, candidate=90),
            "PAIRED_GROUP_MISSING",
        )
        before = [compare(home, p, r) for p, r in zip(peers, snapshots, strict=True)]
        cli(home, "stop")
        assert left.invoke("shared_summary")["isError"]
        cli(home, "start")
        after = client.call(home, "health", {})
        assert prior["instance"] != after["instance"] and prior["controller"] == after["controller"]
        for p, old in zip(peers, before, strict=True):
            p.forbidden.extend([after["instance"][:16], after["build"]])
            reread = p.call("shared_summary")
            assert reread == dict(old, as_of=reread["as_of"])
        operator(home, "revoke", grant=keys[0])
        assert not left.rpc("tools/list")["tools"]
        problem(left.invoke("shared_summary"), "GRANT_REVOKED")
        assert right.call("shared_summary")["total"] == 2
        if codex:
            codex_profile(codex, home, keys[1], right)
        else:
            operator(home, "revoke", grant=keys[1])
        problem(right.invoke("shared_series", sample=1), "GRANT_REVOKED")
    return dict(
        stdio_processes=2,
        reports=2,
        succeeded=5,
        cancelled=1,
        codex_tools=len(TOOLS) if codex else 0,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", type=Path, help="Optional trusted local Codex executable")
    parser.add_argument("--require-wheel", action="store_true", help="Reject a development tree")
    args = parser.parse_args()
    if not __debug__ or not sys.flags.isolated:
        parser.error("Use an isolated Python (-I), without optimization")
    if args.codex and not args.codex.is_file():
        parser.error("No local Codex executable")
    if args.require_wheel and (
        capabilities.edition() != "candidate"
        or not Path(labmoor.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    ):
        parser.error("Expected a wheel in the selected environment")
    with tempfile.TemporaryDirectory(prefix="lm-frozen-") as temp:
        home = Path(temp).resolve() / "报告 & CPU"
        cli(home, "init")
        cli(home, "start")
        try:
            summary = check(home, args.codex.absolute() if args.codex else None)
        finally:
            cli(home, "stop")
    print(json.dumps(dict(version=labmoor.__version__, edition=capabilities.edition(), **summary)))


if __name__ == "__main__":
    main()
