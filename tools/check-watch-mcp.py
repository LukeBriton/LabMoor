"""Review one live grid from two clients against a disposable local CPU controller.

Use python -I -B tools/check-watch-mcp.py --source or --require-wheel. The optional
--codex path selects an existing app-server executable with a fresh temporary profile.
No model turn, remote transport, external training data or existing controller is used.
"""

from __future__ import annotations

import argparse
import json
import runpy
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPERS = runpy.run_path(str(HERE / "check-controller-series.py"))
ACTIONS = ("health", "watch_status", "watch_curve")
SAMPLE = dict(seed=11, rate=60)


def codex_profile(exe, home, grant, peer):
    from labmoor.agent import controller

    helper = runpy.run_path(str(HERE / "check-codex.py"))
    child, project = helper["client"](
        home.parent / "watch-client",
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
        assert set(server["tools"]) == {controller.PREFIX + action for action in ACTIONS}
        for i, (verb, args) in enumerate(zip(ACTIONS, [{}, {}, SAMPLE], strict=True), 4):
            message = dict(
                threadId=thread,
                server=server["name"],
                tool=controller.PREFIX + verb,
                arguments=args,
            )
            result = rpc("mcpServer/tool/call", message, i)
            assert not result["isError"] and not any(x in str(result) for x in peer.forbidden)
            data = result["structuredContent"]
            expected = peer.call(verb, **args)
            assert data.keys() == expected.keys()
            assert all(data[k] == expected[k] for k in data if k != "as_of")
    finally:
        helper["finish_client"](child)


def prepare(case):
    project = case.call("register", "--name", "合成目标观察")["project"]["id"]
    plan = case.call(
        "draft", "--project", project, "--epochs", 4, "--rates", 60, 90, "--seeds", 11, 13
    )["plan"]
    ref = ["--plan", plan["id"], "--digest", plan["digest"]]
    case.call("approve", *ref)
    before = [*ref, "--metric", "accuracy", "--threshold", 0]
    case.call("plan-watch", *before, error="WATCH_UNAVAILABLE")
    tasks = case.call("enqueue", *ref)["tasks"]
    assert len(tasks) == 4
    query = ["tasks", "--project", project, "--plan", plan["id"]]
    assert {t["id"] for t in case.call(*query)["items"]} == {t["id"] for t in tasks}
    held = tasks[0]["id"]
    case.call("schedule", "--task", held, "--revision", 0, "--priority", 7, "--hold")
    assert case.call(*query, "--held")["items"][0]["id"] == held
    other = [*ref, "--metric", "val_loss", "--threshold", 0]
    ids = []
    expected = []
    for params in (before, other):
        status = case.call("plan-watch", *params)["watch"]
        assert status["held"] == 1 and status["finished"] == 0
        assert status["next_step"] == "REVIEW_HOLDS"
        grant = case.call(
            "grant", "--role", "watch", "--project", project, "--seconds", 600, *params
        )["grant"]
        ids.append(grant["id"])
        expected.append(status)
    private = [
        str(case.home),
        project,
        plan["id"],
        *ids,
        "合成目标观察",
        *(task[key] for task in tasks for key in ("run", "attempt", "id")),
    ]
    return ids, private, expected, tasks, (before, other)


def exercise(case, entry, exe):
    import labmoor
    from labmoor.controller import client

    mcp = runpy.run_path(str(HERE / "check-controller-mcp.py"))
    problem = mcp["problem"]
    ids, private, expected, tasks, queries = prepare(case)
    with ExitStack() as stack:
        peers = []
        for key, review in zip(ids, expected, strict=True):
            peer = mcp["Session"](case.home, key, private, entry=entry)
            stack.callback(peer.close)
            peer.initialize("watch")
            assert peer.call("watch_status")["watch"] == review
            for action in (
                "plans",
                "tasks",
                "enqueue",
                "draft",
                "shared_summary",
                "events",
                "compare",
            ):
                problem(peer.invoke(action), "NOT_SHARED")
            problem(peer.invoke("watch_status", metric="uar"), "INVALID_ARGUMENTS")
            problem(peer.invoke("watch_curve", seed=42, rate=90), "INVALID_REQUEST")
            assert peer.call("watch_curve", **SAMPLE)["curve"]["points"] == []
            peers.append(peer)
        assert len({p.process.pid for p in peers}) == 2
        assert case.call("restart")["mode"] == "PAUSED"
        for peer, review in zip(peers, expected, strict=True):
            assert peer.call("watch_status")["watch"] == review
        case.call(
            "schedule", "--task", tasks[0]["id"], "--revision", 1, "--priority", 7, "--release"
        )
        assert peers[0].call("watch_status")["watch"]["next_step"] == "WAIT"
        case.call("resume")
        deadline = time.monotonic() + 60
        with ThreadPoolExecutor(max_workers=2) as pool:
            while True:
                current = list(pool.map(lambda p: p.call("watch_status")["watch"], peers))
                assert [row["metric"] for row in current] == ["accuracy", "val_loss"]
                if all(row["finished"] == 4 for row in current):
                    break
                assert time.monotonic() < deadline
                time.sleep(0.3)
        assert [row["verdict"] for row in current] == ["MET", "MISSED"]
        for peer, status, query in zip(peers, current, queries, strict=True):
            assert case.call("plan-watch", *query)["watch"] == status
            assert all(g["n"] == 2 and g["stdev"] is not None for g in status["groups"])
            for task in tasks:
                selectors = dict(rate=task["rate"], seed=task["seed"])
                first = peer.call("watch_curve", **selectors, limit=2)["curve"]
                end = peer.call("watch_curve", **selectors, after=first["next"])["curve"]
                assert first["next"] == 2 and end["next"] is None
                source = client.call(case.home, "task", dict(task=task["id"]))
                assert first["points"] + end["points"] == [
                    dict(epoch=p["epoch"], value=p[status["metric"]]) for p in source["points"]
                ]
        if exe:
            codex_profile(exe, case.home, ids[0], peers[0])
        case.call("revoke", "--grant", ids[0])
        problem(peers[0].invoke("watch_status"), "GRANT_REVOKED")
        assert not peers[0].rpc("tools/list")["tools"]
        assert peers[1].call("watch_status")["watch"] == current[1]
        case.call("revoke", "--grant", ids[1])
        problem(peers[1].invoke("watch_curve", **SAMPLE), "GRANT_REVOKED")
        assert case.call("diagnostics")["diagnostics"]["active_grants"]["watch"] == 0
    return dict(
        version=labmoor.__version__,
        peers=2,
        metrics=2,
        trials=4,
        verdicts=["MET", "MISSED"],
        points_checked=32,
        codex_tools=3 if exe else 0,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true")
    mode.add_argument("--require-wheel", action="store_true")
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args()
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("Use python -I -B without optimization")
    if args.codex and (not args.require_wheel or not args.codex.is_file()):
        parser.error("A local Codex executable and a wheel installation are required")
    case = None
    try:
        entry = HELPERS["app"](args.require_wheel)
        with HELPERS["disposable"]("lm-watch-") as folder:
            case = HELPERS["Check"](entry, folder)
            case.call("init")
            try:
                case.call("start")
                case.call("pause")
                result = exercise(case, entry, args.codex.absolute() if args.codex else None)
            finally:
                stage = case.stage
                if (case.home / "runtime.json").exists():
                    assert case.call("stop")["service"] == "STOPPED"
                case.stage = stage
    except Exception as error:
        import traceback

        lines = [
            frame.lineno
            for frame in traceback.extract_tb(error.__traceback__)
            if Path(frame.filename).name == Path(__file__).name
        ]
        stage = case.stage if case else "installation"
        raise SystemExit(f"Watch failed at {stage}, {type(error).__name__} {lines}") from None
    print(json.dumps(dict(result, edition="wheel" if args.require_wheel else "source")))


if __name__ == "__main__":
    main()
