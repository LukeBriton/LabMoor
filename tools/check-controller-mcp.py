"""Run real isolated controller/1 stdio sessions with the selected Python (-I -B).

No MCP clients or controller roots supplied by the user are opened. The optional Codex
app-server uses a disposable profile and the existing no-model test RPC path.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import runpy
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path

from labmoor import __version__, capabilities
from labmoor.agent import controller, stdio
from labmoor.controller import client, identity

PREFIX = "labmoor_controller_"
NAMES = ("合成研究一", "合成研究二")


def argv(home, *args, entry=("-m", "labmoor")):
    return [sys.executable, "-I", "-B", *entry, "controller", "--home", str(home), *args]


def environment(root):
    # Keep the synthetic processes isolated from user profiles and provider credentials.
    env = {
        k: os.environ[k]
        for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "PROCESSOR_ARCHITECTURE")
        if k in os.environ
    }
    env.update(
        HOME=str(root),
        USERPROFILE=str(root),
        APPDATA=str(root),
        LOCALAPPDATA=str(root),
        TMP=str(root),
        TEMP=str(root),
        TMPDIR=str(root),
        PATH=os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
    )
    return env


def cli(home, action):
    proc = subprocess.run(
        argv(home, action, "--json"),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        cwd=home.parent,
        timeout=35,
        env=environment(home.parent),
    )
    if proc.returncode:
        raise RuntimeError(f"Controller {action} returned {proc.returncode}")
    assert json.loads(proc.stdout)["ok"]


def operator(home, action, **args):
    return client.call(home, action, dict(request=identity.new_id(), **args))


class Session:
    """Independent stdio process using only the public JSON-RPC frames."""

    def __init__(self, home, key, forbidden, *, entry=("-m", "labmoor")):
        self.forbidden = forbidden
        self.sequence = 0
        self.output = queue.Queue()
        self.process = subprocess.Popen(
            argv(home, "mcp", "--grant", key, entry=entry),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=environment(home.parent),
            cwd=home.parent,
        )
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        try:
            for line in self.process.stdout:
                self.output.put(line)
        finally:
            self.output.put(None)

    def rpc(self, method, notify=False, **params):
        body = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            self.sequence += 1
            body["id"] = self.sequence
        self.process.stdin.write(json.dumps(body).encode("ascii") + b"\n")
        self.process.stdin.flush()
        if notify:
            return
        raw = self.output.get(timeout=20)
        assert raw and len(raw) <= 65536, "Expected a bounded MCP response"
        result = json.loads(raw)
        assert result["id"] == self.sequence and "error" not in result, "RPC rejected"
        assert not any(value in str(result) for value in self.forbidden), "Private data exposed"
        return result["result"]

    def initialize(self, role, *, schema=None):
        answer = self.rpc(
            "initialize",
            protocolVersion=stdio.LEGACY[0],
            clientInfo={"name": "isolated-controller", "version": "1"},
            capabilities={},
        )
        assert answer["serverInfo"] == {"name": controller.INFO_NAME, "version": __version__}
        self.rpc("notifications/initialized", notify=True)
        expected = controller.menu(role) if schema is None else controller.menu(role, schema=schema)
        assert self.rpc("tools/list")["tools"] == expected
        assert self.call("health")["role"] == role

    def invoke(self, action, **args):
        return self.rpc("tools/call", name=PREFIX + action, arguments=args)

    def call(self, action, **args):
        result = self.invoke(action, **args)
        if result["isError"]:
            raise RuntimeError(f"{action} unavailable")
        data = result["structuredContent"]
        assert data["untrusted"] and data == json.loads(result["content"][0]["text"])
        return data

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=15)
        self.process.stdout.close()
        assert self.process.returncode == 0


def problem(reply, expected):
    assert reply["isError"] and "structuredContent" not in reply
    assert reply["content"] == [dict(type="text", text=expected)]


@contextmanager
def sessions(home, keys, roles):
    with ExitStack() as stack:
        peers = []
        for key, role in zip(keys, roles, strict=True):
            peer = Session(home, key, [*keys, *NAMES, str(home)])
            stack.callback(peer.close)
            peer.initialize(role)
            peers.append(peer)
        assert len({p.process.pid for p in peers}) == len(roles)
        yield peers


def compete(executors, approval):
    """Two valid, distinct grants request consumption of the same approved grid."""
    gate = threading.Barrier(2)
    requests = [identity.new_id(), identity.new_id()]

    def consume(index):
        gate.wait(timeout=10)
        return executors[index].invoke("enqueue", request=requests[index], **approval)

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(consume, [0, 1]))
    winners = [index for index, result in enumerate(answers) if not result["isError"]]
    assert len(winners) == 1
    index = winners[0]
    problem(answers[1 - index], "ALREADY_CONSUMED")
    tasks = answers[index]["structuredContent"]["tasks"]
    replay = executors[index].call("enqueue", request=requests[index], **approval)
    assert tasks == replay["tasks"]
    return index, tasks, requests[index]


def event_stream(peer, project):
    after, seen = 0, []
    for _ in range(100):
        page = peer.call("events", after=after, limit=3)
        for item in page["items"]:
            assert item["project"] == project and item["seq"] > after
            after = item["seq"]
            seen.append(item)
        assert after == page["next"]
        if not page["more"]:
            assert sum(row["kind"] == "CONSUMED" for row in seen) == 1
            return len(seen)
    raise AssertionError("Unbounded event history")


def completed(peer, task_ids):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        page = peer.call("tasks")
        assert {task["id"] for task in page["items"]} == set(task_ids)
        if all(task["state"] == "SUCCEEDED" for task in page["items"]):
            break
        time.sleep(0.15)
    else:
        raise AssertionError("Local synthetic trials did not finish")
    for key in task_ids:
        first = peer.call("task", task=key, limit=2)
        assert first["next"] == 2 and first["checkpoint"]
        final = peer.call("task", task=key, after=first["next"])
        assert final["next"] is None and final["task"]["metrics"] == final["points"][-1]
        assert [p["epoch"] for p in first["points"] + final["points"]] == [1, 2, 3]
    report = peer.call("compare", tasks=task_ids)["report"]
    assert report["n"] == 4 and report["missing"] == 0 and not report["warnings"]
    assert len(report["groups"]) == 2 and report["groups"][0]["n"] == 2
    return report


def codex_profile(exe, home, key, tasks, approval, report, permit=None):
    """Use the established isolated app-server protocol. No model turn or real endpoint."""
    helper = runpy.run_path(str(Path(__file__).with_name("check-codex.py")))
    role = "submit" if permit else "execute"
    process, project = helper["client"](
        home.parent / ("isolated-codex-" + role),
        exe,
        Path(sys.executable),
        home,
        controller_grant=key,
        legacy=True,
    )
    try:
        rpc, thread, status = helper["initialize"](process, project)
        assert len(status["data"]) == 1
        server = status["data"][0]
        assert server["name"] == "labmoor_controller"
        left = {item["name"] for item in controller.menu(role)}
        assert set(server["tools"]) == left
        index = 3

        def action(verb, **args):
            nonlocal index
            name = PREFIX + verb
            index += 1
            left.discard(name)
            out = rpc(
                "mcpServer/tool/call",
                dict(threadId=thread, server=server["name"], tool=name, arguments=args),
                index,
            )
            assert not any(value in str(out) for value in [*NAMES, str(home), key])
            return out

        health = action("health")["structuredContent"]
        assert health["role"] == role and health.get("permit") == permit
        for query in ("projects", "plans", "tasks", "events"):
            assert action(query)["structuredContent"]["untrusted"]
        assert action("task", task=tasks[0])["structuredContent"]["checkpoint"]
        assert action("compare", tasks=tasks)["structuredContent"]["report"] == report
        if permit:
            assert len(server["tools"]) == 8 and PREFIX + "draft" not in server["tools"]
            wrong = action("enqueue", request=identity.new_id(), **approval)
            assert wrong["isError"] and "PERMISSION_DENIED" in str(wrong)
            args = dict(request=identity.new_id(), plan=permit["plan"], digest=permit["digest"])
            queued = action("enqueue", **args)["structuredContent"]["tasks"]
            assert len(queued) == 1 and queued[0]["plan"] == permit["plan"]
            assert queued[0]["state"] == "QUEUED"
            assert action("enqueue", **args)["structuredContent"]["tasks"] == queued
        else:
            draft = action("draft", request=identity.new_id(), seeds=[42], rates=[10], epochs=1)
            plan = draft["structuredContent"]["plan"]
            assert plan["state"] == "DRAFT"
            if PREFIX + "request_review" in left:
                page = action("plans", plan=plan["id"], review_state="DRAFT")["structuredContent"]
                revision = page["items"][0]["review"]["revision"]
                intent = dict(
                    request=identity.new_id(),
                    plan=plan["id"],
                    digest=plan["digest"],
                    revision=revision,
                    intent="BASELINE",
                )
                sent = action("request_review", **intent)["structuredContent"]["review"]
                assert sent["status"] == "REQUESTED"
                assert action("request_review", **intent)["structuredContent"]["review"] == sent
                current = action("plans", plan=plan["id"], review_state="REQUESTED")
                assert current["structuredContent"]["items"][0]["review"] == sent
            assert action("enqueue", request=identity.new_id(), **approval)["isError"]
        assert not left
        operator(home, "revoke", grant=key)
        assert action("health")["isError"]
        if permit:
            assert action("enqueue", **args)["isError"]
            assert (
                client.call(home, "task", dict(task=queued[0]["id"]))["task"]["state"] == "QUEUED"
            )
    finally:
        helper["finish_client"](process)


def check(home, codex):
    operator(home, "pause")
    project, other = [operator(home, "register", name=name)["project"]["id"] for name in NAMES]
    roles = ("execute", "execute", "prepare", "read")
    keys = [
        operator(home, "grant", project=pid, role=role, seconds=600)["grant"]["id"]
        for role, pid in zip(roles, [project, project, project, other], strict=True)
    ]
    with sessions(home, keys, roles) as peers:
        left, right, author, viewer = peers
        before = left.call("health")
        direct = client.call(home, "health", {})
        assert before["controller_tag"] == direct["controller"][:16]
        assert before["instance_tag"] == direct["instance"][:16]
        assert before["build"] == identity.build() and before["mode"] == "PAUSED"
        assert left.call("projects")["projects"][0]["id"] == project
        assert viewer.call("projects")["projects"][0]["id"] == other

        args = dict(request=identity.new_id(), seeds=[3, 7], rates=[50, 70], epochs=3)
        problem(viewer.invoke("draft", **args), "NOT_SHARED")
        problem(author.invoke("draft", project=other, **args), "INVALID_ARGUMENTS")
        problem(left.invoke("stop"), "NOT_SHARED")
        plan = author.call("draft", **args)["plan"]
        assert author.call("draft", **args)["plan"] == plan
        problem(author.invoke("draft", **(args | dict(epochs=2))), "REQUEST_CONFLICT")
        assert len(right.call("plans")["items"]) == 1 and not viewer.call("plans")["items"]
        review = dict(plan=plan["id"], digest=plan["digest"])
        problem(author.invoke("enqueue", request=identity.new_id(), **review), "NOT_SHARED")
        problem(left.invoke("enqueue", request=identity.new_id(), **review), "APPROVAL_REQUIRED")
        assert not left.call("tasks")["items"]
        assert operator(home, "approve", **review)["plan"]["state"] == "APPROVED"
        winner, tasks, request = compete((left, right), review)
        ids = [t["id"] for t in tasks]
        assert len(set(ids)) == 4 and all(t["state"] == "QUEUED" for t in tasks)
        assert not viewer.call("tasks")["items"]
        problem(viewer.invoke("task", task=ids[0]), "UNKNOWN_TASK")
        assert not any(item["project"] != other for item in viewer.call("events")["items"])
        first = author.call("tasks", limit=2)
        second = author.call("tasks", limit=2, before=first["next"])
        assert {t["id"] for t in first["items"] + second["items"]} == set(ids)
        assert second["next"] is None

        cli(home, "stop")
        assert author.invoke("health")["isError"]
        cli(home, "start")
        after = author.call("health")
        assert after["instance_tag"] != before["instance_tag"] and after["mode"] == "PAUSED"
        assert after["controller_tag"] == before["controller_tag"]
        assert peers[winner].call("enqueue", request=request, **review)["tasks"] == tasks
        operator(home, "revoke", grant=keys[winner])
        assert not peers[winner].rpc("tools/list")["tools"]
        problem(peers[winner].invoke("enqueue", request=request, **review), "GRANT_REVOKED")
        remaining = peers[1 - winner]
        assert remaining.call("plans")["items"][0]["state"] == "CONSUMED"
        operator(home, "resume")
        report = completed(author, ids)
        assert client.call(home, "compare", dict(tasks=ids))["report"] == report
        count = event_stream(remaining, project)
        if codex:
            codex_profile(codex, home, keys[1 - winner], ids, review, report)
            if direct["schema"] >= 8004:
                operator(home, "pause")
                pending = author.call(
                    "draft", request=identity.new_id(), seeds=[3], rates=[20], epochs=2
                )["plan"]
                exact = dict(plan=pending["id"], digest=pending["digest"])
                approved = operator(home, "approve", **exact)["plan"]
                restricted = operator(
                    home,
                    "grant",
                    project=project,
                    role="submit",
                    seconds=300,
                    **exact,
                    approved_until=approved["expires"],
                )["grant"]
                codex_profile(
                    codex, home, restricted["id"], ids, review, report, restricted["permit"]
                )
                operator(home, "resume")
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    row = author.call("tasks", limit=1)["items"][0]
                    if row["state"] == "SUCCEEDED":
                        assert row["plan"] == pending["id"] and row["epoch"] == 2
                        break
                    time.sleep(0.1)
                else:
                    raise AssertionError("Approved single-plan task did not finish")
        bound = bool(codex and direct["schema"] >= 8004)
        return dict(
            stdio_processes=4,
            tasks=len(ids),
            events=count,
            codex_tools=len(controller.menu("execute")) if codex else 0,
            codex_submit_tools=8 if bound else 0,
            additional_tasks=int(bound),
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
    if args.require_wheel and capabilities.edition() != "candidate":
        parser.error("Expected a standalone wheel")
    with tempfile.TemporaryDirectory(prefix="lm-mcp-") as temp:
        home = Path(temp).resolve() / "独立 & CPU"
        cli(home, "init")
        cli(home, "start")
        try:
            summary = check(home, args.codex.absolute() if args.codex else None)
        finally:
            cli(home, "stop")
    print(json.dumps(dict(version=__version__, edition=capabilities.edition(), **summary)))


if __name__ == "__main__":
    main()
