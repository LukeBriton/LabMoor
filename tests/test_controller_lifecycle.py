"""Isolated real services and independent clients. No testing hooks in the product."""

from __future__ import annotations

import http.client
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from labmoor.controller import API, client, identity, lifecycle, operations, store
from labmoor.controller.identity import new_id
from labmoor.private import Problem, decode, encode
from labmoor.snapshot import policy


def command(home, *args, status=0):
    location = Path(identity.__file__).absolute().parents[2]
    code = "import sys;sys.path.insert(0,sys.argv.pop(1));from labmoor.cli import main;exit(main())"
    process = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            code,
            str(location),
            "controller",
            "--home",
            str(home),
            *args,
            "--json",
        ],
        cwd=home.parent,
        capture_output=True,
        timeout=40,
    )
    assert process.returncode == status
    assert not process.stderr and str(home).encode() not in process.stdout
    return decode(process.stdout)


def wait_for(predicate, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.04)
    pytest.fail("condition not observed within bound")


def write(home, operation, **params):
    return client.call(home, operation, dict(request=new_id(), **params))


def queue(home, project, seeds, epochs, **options):
    plan = write(home, "draft", project=project, seeds=seeds, rates=[25], epochs=epochs, **options)[
        "plan"
    ]
    args = dict(plan=plan["id"], digest=plan["digest"])
    write(home, "approve", **args)
    return write(home, "enqueue", **args)["tasks"]


@pytest.fixture
def online(tmp_path):
    home = tmp_path / "合成 & CPU"
    root = store.initialize(home, 2)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(lifecycle.serve, home)
        try:
            wait_for(lambda: (home / "runtime.json").exists() or future.done())
            if future.done():
                future.result()
                pytest.fail("unexpected service exit")
            assert client.call(home, "health", {})["controller"] == root.id
            yield root
        finally:
            if not future.done():
                lifecycle.stop(home)
            future.result(timeout=10)


def test_real_background_clients_and_stable_reentry(tmp_path):
    home = tmp_path / "单独启动 & 试验"
    initial = command(home, "init")
    assert command(home, "init", status=3)["error"]["code"] == "ROOT_EXISTS"
    assert command(home, "status")["service"] == "STOPPED"
    first = command(home, "start")
    try:
        assert first["service"] == "ONLINE" and first["controller"] == initial["controller"]
        again = command(home, "start")
        assert again["already"] and again["instance"] == first["instance"]
        assert command(home, "serve", status=3)["error"]["code"] == "CONTROLLER_BUSY"
        assert command(home, "pause")["mode"] == "PAUSED"
        project = command(home, "register", "--name", "基线")["project"]["id"]
        draft = command(
            home,
            "draft",
            "--project",
            project,
            "--seeds",
            "5",
            "7",
            "--rates",
            "25",
            "--epochs",
            "4",
        )["plan"]
        review = ("--plan", draft["id"], "--digest", draft["digest"])
        assert command(home, "approve", *review)["plan"]["state"] == "APPROVED"
        queued = command(home, "enqueue", *review)
        assert all(item["state"] == "QUEUED" for item in queued["tasks"])
        assert command(home, "status")["counts"]["QUEUED"] == 2
        new = command(home, "restart")
        assert new["instance"] != first["instance"] and new["controller"] == first["controller"]
        assert new["mode"] == "PAUSED"
        assert command(home, "enqueue", *review, "--request", queued["request"]) == queued
        assert command(home, "drain")["mode"] == "DRAINING"
        wait_for(lambda: client.call(home, "health", {})["mode"] == "PAUSED")
        assert command(home, "doctor")["ledger"]["counts"] == {"SUCCEEDED": 2}
        assert (
            command(home, "events", "--latest", "--milestones", "--limit", "1")["items"][0]["state"]
            == "PAUSED"
        )
        assert command(home, "tasks")["items"][0]["attempt"] == queued["tasks"][-1]["attempt"]
    finally:
        assert command(home, "stop")["service"] == "STOPPED"
    assert not (home / "runtime.json").exists()
    assert command(home, "status")["service"] == "STOPPED"
    assert command(home, "health", status=4)["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_crash_after_durable_first_epoch_never_reissues_attempt(tmp_path):
    root = store.initialize(tmp_path / "恢复")
    with store.authority(root) as svc:

        def decide(action, **args):
            return operations.handle(svc, action, dict(request=new_id(), **args))

        project = decide("register", name="exit")["project"]["id"]
        plan = decide("draft", project=project, seeds=[5, 6], rates=[25], epochs=4)["plan"]
        review = dict(plan=plan["id"], digest=plan["digest"])
        decide("approve", **review)
        before = decide("enqueue", **review)["tasks"]
    # The fixture terminates only itself, after the worker has committed its first point.
    crash = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from labmoor.controller import lifecycle,worker
save = worker.persist
def interrupted(*args):
    assert save(*args) is True
    os._exit(71)
worker.persist=interrupted
lifecycle.serve(Path(sys.argv[2]))
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            crash,
            str(Path(identity.__file__).absolute().parents[2]),
            str(root.home),
        ],
        timeout=20,
        capture_output=True,
    )
    assert result.returncode == 71
    assert store.offline(root)["service"] == "UNCONFIRMED"
    assert store.offline(root)["counts"] == {"QUEUED": 1, "RUNNING": 1}
    assert lifecycle.start(root.home)["service"] == "ONLINE"
    try:

        def done():
            return client.call(root.home, "health", {})["counts"]["SUCCEEDED"] == 1

        wait_for(done)
        records = [client.call(root.home, "task", dict(task=t["id"])) for t in before]
        assert [r["task"]["state"] for r in records] == ["INTERRUPTED", "SUCCEEDED"]
        assert len(records[0]["points"]) == 1 and records[0]["checkpoint"]
        for old, record in zip(before, records, strict=True):
            assert all(old[k] == record["task"][k] for k in ("id", "plan", "run", "attempt"))
        with pytest.raises(Problem, match="ALREADY_CONSUMED"):
            write(root.home, "enqueue", **review)
        events = client.call(root.home, "events", dict(limit=50))["items"]
        assert sum(e["state"] == "UNCLEAN_EXIT" for e in events) == 1
        assert sum(e["state"] == "RUNNING" and e["kind"] == "TASK" for e in events) == 2
    finally:
        lifecycle.stop(root.home)


def post(root, path, body, **headers):
    address = client.endpoint(root)
    conn = http.client.HTTPConnection("127.0.0.1", address["port"], timeout=5)
    try:
        conn.request("POST", path, encode(body), {"Content-Type": "application/json", **headers})
        response = conn.getresponse()
        assert not response.getheader("Access-Control-Allow-Origin")
        return response.status, decode(response.read())
    finally:
        conn.close()


def test_service_ipc_is_versioned_and_separate_from_browser(online):
    root = online
    address = client.endpoint(root)
    secret = root.key("operator")
    body = dict(
        api=API,
        controller=root.id,
        instance=address["instance"],
        actor="operator",
        nonce=new_id(),
        issued=int(time.time()),
        action="health",
        args={},
    )

    def frame(**updates):
        data = {**body, **updates}
        return dict(body=data, proof=client.sign(secret, "request", data))

    headers = {"X-LabMoor": "ipc"}
    for bad in (
        frame(controller=new_id()),
        frame(instance=new_id()),
        frame(api="controller/0"),
        frame(issued=0),
        {**frame(), "proof": ""},
    ):
        assert post(root, client.PATH, bad, **headers)[0] == 403
    for extra in ({"Origin": "null"}, {"Cookie": "none"}, {"Host": "localhost"}):
        assert post(root, client.PATH, frame(), **headers, **extra)[0] == 403
    status, response = post(root, client.PATH, frame(), **headers)
    assert status == 200 and response["body"]["result"]["controller"] == root.id
    assert client.authentic(secret, "response", response["body"], response["proof"])
    assert post(root, client.PATH, frame(), **headers)[1]["body"]["error"] == "DUPLICATE_MESSAGE"
    assert post(root, "/v1/action", dict(action="health", args={}), **headers)[0] == 403


def test_pair_open_replaces_only_browser_session(online):
    address = client.endpoint(online)
    origin = f"http://127.0.0.1:{address['port']}"
    headers = {"Origin": origin, "X-LabMoor": "workbench"}
    first = lifecycle.open_page(online.home, browser=False)
    path = online.home / first["launcher"]
    raw = policy.stable(path, 4096)
    pairing = raw.split(b"#pair=")[1].split(b'"')[0].decode()
    assert pairing not in json.dumps(first)
    status, packet = post(online, "/v1/pair", dict(code=pairing), **headers)
    assert status == 200 and not path.exists()
    auth = {"Authorization": "Bearer " + packet["result"]["bearer"]}
    action = dict(action="health", args={})
    assert post(online, "/v1/action", action, **headers, **auth)[0] == 200
    assert post(online, "/v1/pair", dict(code=pairing), **headers)[0] == 401
    second = lifecycle.open_page(online.home, browser=False)
    assert second != first
    assert post(online, "/v1/action", action, **headers, **auth)[0] == 401
    assert client.call(online.home, "health", {})["instance"] == address["instance"]


def test_concurrent_same_decision_over_real_http(online):
    home = online.home
    project = write(home, "register", name="parallel")["project"]["id"]
    write(home, "pause")
    plan = write(home, "draft", project=project, seeds=[0, 1], rates=[20, 50], epochs=6)["plan"]
    review = dict(plan=plan["id"], digest=plan["digest"])
    write(home, "approve", **review)
    request = dict(request=new_id(), **review)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: client.call(home, "enqueue", request), range(6)))
    assert all(r == results[0] for r in results)
    assert client.call(home, "health", {})["counts"]["QUEUED"] == 4
    write(home, "resume")
    wait_for(lambda: client.call(home, "health", {})["counts"]["SUCCEEDED"] == 4)
    assert len(client.call(home, "tasks", {})["items"]) == 4
