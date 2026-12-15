"""Only synthetic files and owned fake process handles. No network calls."""

import hashlib
import json
import socket
import subprocess
import time
import tomllib
from dataclasses import replace
from queue import Empty, Queue
from types import SimpleNamespace

import pytest

from labmoor import easytier, managed, transport
from labmoor.cli import main
from labmoor.inventory import Host, save
from labmoor.private import Problem, digest, encode

GUI = """
instance_name = "synthetic-private"
hostname = "synthetic-private"
listeners = ["tcp://0.0.0.0:1234"]
rpc_portal = "0.0.0.0:2222"
dhcp = false
ipv4 = "192.0.2.59"
[network_identity]
network_name = "synthetic-private"
network_secret = "fixture-only"
[[peer]]
uri = "tcp://192.0.2.20:12999"
[flags]
no_tun = false
enable_kcp_proxy = true
"""


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("real networking or process start")

    monkeypatch.setattr(subprocess, "Popen", deny)
    monkeypatch.setattr(socket, "socket", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)


@pytest.fixture
def plan(tmp_path):
    src = tmp_path / "source.toml"
    src.write_text(GUI)
    core = tmp_path / "easytier-core.exe"
    core.write_bytes(b"synthetic, not an executable")
    anchor = tmp_path / "trust"
    anchor.write_bytes(b"synthetic anchor")
    key = tmp_path / "key"
    key.touch()
    host = Host(
        "a", "Demo", "demo", "192.0.2.42", 2222, "demo", str(key), str(anchor), "external-overlay"
    )
    return easytier.plan(
        host, src, core, hashlib.sha256(core.read_bytes()).hexdigest(), 50222, 50223
    )


def approval(plan):
    return managed.Preflight(
        plan.approval,
        "2.6.4",
        time.time() + 100,
        "absent",
        opt_in=True,
        no_other_instance=True,
        ports_free=True,
        ordinary_user=True,
        enrollment_approved=True,
        rpc_approved=True,
    )


class Child:
    pid = 214
    stopped = False
    gone = False

    def poll(self):
        return 0 if self.stopped or self.gone else None

    def terminate(self):
        assert not self.gone
        self.stopped = True

    def wait(self, timeout):
        assert timeout == 10
        return 0


def simulate(monkeypatch, plan, **changes):
    events = Queue()
    child = Child()

    def start(p, path):
        assert p == plan and path.read_bytes() == plan.config
        facts = managed.Evidence(child.pid, p.approval, time.monotonic(), True, True, True)
        events.put(replace(facts, **changes))
        return child

    monkeypatch.setattr(managed, "_launch", start)
    return events, child


def test_transformation_and_cli(plan, tmp_path, capsys):
    data = tomllib.loads(plan.config.decode())
    assert data["flags"]["no_tun"] and data["flags"]["disable_upnp"]
    assert not data["flags"]["enable_kcp_proxy"] and not data["listeners"]
    assert data["port_forward"] == [
        dict(proto="tcp", bind_addr="127.0.0.1:50222", dst_addr="192.0.2.42:2222")
    ]
    assert "rpc_portal" not in data and "hostname" not in data
    assert "fixture-only" not in repr(plan)
    save(tmp_path, plan.host, plan.host.profile)
    opts = ["--core", str(plan.core), "--sha256", plan.sha256, "--json"]
    assert (
        main(
            [
                "--home",
                str(tmp_path),
                "network",
                "plan-easytier",
                "--file",
                str(plan.source),
                "--host",
                "a",
                "--core-version",
                "2.6.4",
                "--port",
                "50222",
                "--rpc-port",
                "50223",
                *opts,
            ]
        )
        == 0
    )
    raw = capsys.readouterr().out
    assert all(
        t not in raw for t in ("fixture-only", "synthetic-private", "192.0.2.", str(tmp_path))
    )
    result = json.loads(raw)
    assert "rpc_portal" in result["replaced_fields"] and not result["authorized"]
    assert not (tmp_path / "state").exists() and plan.source.read_text() == GUI
    assert main(["network", "status", *opts]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["digest_matches"] and status["enrollment"] == "unknown"
    assert not status["version_verified"]


@pytest.mark.parametrize(
    "bad",
    [
        "port_forward=[]\n" + GUI,
        "proxy_network=[]\n" + GUI,
        "new_field=true\n" + GUI,
        GUI.replace("tcp://192.0.2.20", "tcp://localhost"),
        GUI.replace("tcp://192.0.2.20", "tcp://127.0.0.1"),
        GUI.replace("tcp://192.0.2.20", "tcp://person@192.0.2.20"),
        GUI.replace("fixture-only", ""),
        GUI + "enable_exit_node=true",
        GUI + "enable_encryption=false",
        GUI + "unsafe=true",
    ],
)
def test_reject_unreviewed_transform(plan, bad):
    plan.source.write_text(bad)
    with pytest.raises(Problem):
        plan.recheck()


@pytest.mark.parametrize(
    "update",
    [
        dict(opt_in=False),
        dict(external="unknown"),
        dict(no_other_instance=False),
        dict(ports_free=False),
        dict(expires=0),
        dict(plan_id="other"),
        dict(version="2.4.3"),
        dict(enrollment_approved=False),
        dict(rpc_approved=False),
        dict(ordinary_user=False),
    ],
)
def test_preconditions(tmp_path, plan, update):
    with pytest.raises(Problem):
        with managed.connect(tmp_path, plan, replace(approval(plan), **update), Queue()):
            pytest.fail("unapproved")


def test_prefer_external_and_recheck(tmp_path, plan):
    with managed.connect(tmp_path, plan, replace(approval(plan), external="ready"), Queue()) as s:
        assert s is None
    assert not (tmp_path / "managed.lock").exists()
    plan.core.write_bytes(b"changed")
    with pytest.raises(Problem, match="CORE_NOT_VERIFIED"):
        with managed.connect(tmp_path, plan, approval(plan), Queue()):
            pytest.fail("changed program")


def test_managed_inspection(tmp_path, plan, monkeypatch):
    events, child = simulate(monkeypatch, plan)
    grant = approval(plan)
    scope = dict(system=False, gpu=False, envs=[])
    key = digest(["managed-inspection-v1", plan.approval, grant.expires, scope])

    def fake(args, payload):
        assert args[-2] == "127.0.0.1" and args[-5] == "50222"
        assert "HostKeyAlias=[192.0.2.42]:2222" in args and "StrictHostKeyChecking=yes" in args
        assert "UpdateHostKeys=no" in args and json.loads(payload) == scope
        return encode(dict(version=1, os="Linux", arch="x86_64", environments=[]))

    monkeypatch.setattr(transport, "bounded", fake)
    with managed.connect(tmp_path, plan, grant, events) as s:
        assert s.status()["ssh_service"] and not s.status()["ssh_verified"]
        with pytest.raises(Problem, match="NETWORK_CONFLICT"):
            with managed.connect(tmp_path, plan, grant, events):
                pytest.fail("duplicate")
        with pytest.raises(Problem, match="INSPECTION_NOT_APPROVED"):
            s.inspect(scope, "wrong")
        assert not s.inspect(scope, key)["missing"] and s.status()["ssh_verified"]
        with pytest.raises(Problem, match="ALREADY_ATTEMPTED"):
            s.inspect(scope, key)
    assert child.stopped and not (tmp_path / "managed.lock").exists()
    assert not list(tmp_path.rglob("core.toml"))
    args = transport.invocation(replace(plan.host, port=22), loopback_port=50222)
    assert "HostKeyAlias=192.0.2.42" in args


@pytest.mark.parametrize(
    "changes",
    [dict(pid=42), dict(plan_id="other"), dict(unexpected_listener=True), dict(sampled=0)],
)
def test_evidence_conflict(tmp_path, monkeypatch, plan, changes):
    events, child = simulate(monkeypatch, plan, **changes)
    with pytest.raises(Problem):
        with managed.connect(tmp_path, plan, approval(plan), events):
            pytest.fail("invalid evidence")
    assert child.stopped


@pytest.mark.parametrize("missing", ["enrolled", "mapping_verified", "service_ready"])
def test_partial_readiness_timeout(tmp_path, monkeypatch, plan, missing):
    now = [50.0]
    monkeypatch.setattr(managed.time, "monotonic", lambda: now[0])
    events, child = simulate(monkeypatch, plan, **{missing: False})

    def next_event(timeout):
        if not events.empty():
            return Queue.get(events, block=False)
        now[0] += 31
        raise Empty

    monkeypatch.setattr(events, "get", next_event)
    with pytest.raises(Problem, match="NETWORK_READINESS_TIMEOUT"):
        with managed.connect(tmp_path, plan, approval(plan), events):
            pytest.fail("timeout")
    assert child.stopped


def test_stuck_cleanup_retains_lock(tmp_path, monkeypatch, plan):
    events, child = simulate(monkeypatch, plan)

    def fail(timeout):
        raise subprocess.TimeoutExpired("synthetic", timeout)

    monkeypatch.setattr(child, "wait", fail)
    with pytest.raises(Problem, match="CORE_CLEANUP_UNCONFIRMED"):
        with managed.connect(tmp_path, plan, approval(plan), events):
            pass
    assert (tmp_path / "managed.lock").exists()


def test_route_once_and_no_fallback(tmp_path, plan, monkeypatch):
    calls = []

    def failed(root, host, refresh):
        calls.append(host.id)
        raise Problem("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3)

    monkeypatch.setattr(managed.state, "observe", failed)
    for mode, external in [("native", "unknown"), ("external-overlay", "ready")]:
        with pytest.raises(Problem, match="SSH_TRUST_AUTH_OR_CONNECTION_FAILED"):
            managed.refresh(tmp_path, replace(plan.host, mode=mode), external=external)
    assert calls == ["a", "a"]
    with pytest.raises(Problem, match="NETWORK_NOT_APPROVED"):
        managed.refresh(tmp_path, plan.host, external="unknown")


def test_opt_in_refresh_stops_after_identity_failure(tmp_path, plan, monkeypatch):
    events, child = simulate(monkeypatch, plan)
    grant = approval(plan)
    scope = dict(system=True, gpu=True, envs=[])
    key = digest(["managed-inspection-v1", plan.approval, grant.expires, scope])
    calls = []

    def fail(*args):
        calls.append(True)
        raise transport.TransportFailure("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3, "HOST_KEY")

    monkeypatch.setattr(transport, "bounded", fail)
    with pytest.raises(Problem, match="SSH_TRUST_AUTH_OR_CONNECTION_FAILED"):
        managed.refresh(
            tmp_path,
            plan.host,
            external="absent",
            plan=plan,
            approval=grant,
            monitor=events,
            scope=scope,
            inspection_approval=key,
        )
    assert calls == [True] and child.stopped and not (tmp_path / "state").exists()


def test_no_stale_readiness(tmp_path, plan, monkeypatch):
    events, child = simulate(monkeypatch, plan)
    events.put(managed.Evidence(child.pid, plan.approval, time.monotonic(), True, True, True))
    with pytest.raises(Problem, match="STALE_NETWORK_EVIDENCE"):
        with managed.connect(tmp_path, plan, approval(plan), events):
            pytest.fail("stale")
    assert not child.stopped


def test_changed_trust_anchor_aborts_before_start(tmp_path, plan):
    (tmp_path / "trust").write_text("rotated")
    with pytest.raises(Problem, match="MANAGED_PLAN_CHANGED"):
        with managed.connect(tmp_path, plan, approval(plan), Queue()):
            pytest.fail("rotated")


def test_child_exit_does_not_signal_another_process(tmp_path, plan, monkeypatch):
    events, child = simulate(monkeypatch, plan)
    child.gone = True
    with pytest.raises(Problem, match="CORE_EXITED"):
        with managed.connect(tmp_path, plan, approval(plan), events):
            pytest.fail("gone")
    assert not child.stopped


def test_windows_launch_contract(tmp_path, plan, monkeypatch):
    calls = []

    def record(args, **kwargs):
        calls.append((args, kwargs))
        return Child()

    monkeypatch.setattr(
        managed,
        "os",
        SimpleNamespace(
            name="nt",
            environ={
                "SystemRoot": "synthetic",
                "ET_NETWORK_SECRET": "forbidden",
                "SSH_AUTH_SOCK": "forbidden",
            },
        ),
    )
    monkeypatch.setattr(subprocess, "Popen", record)
    config = tmp_path / "core.toml"
    managed._launch(plan, config)
    [(args, kwargs)] = calls
    assert args[0] == str(plan.core)
    assert args[args.index("--config-file") + 1] == str(config)
    assert "--no-listener" in args and "--disable-env-parsing" in args
    assert args[args.index("--rpc-portal") + 1] == "127.0.0.1:50223"
    assert args[args.index("--rpc-portal-whitelist") + 1] == "127.0.0.1/32"
    assert "fixture-only" not in str(args)
    assert kwargs["env"] == {"SystemRoot": "synthetic"} and not kwargs["shell"]
    assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL


def test_port_collision_and_scope(tmp_path, plan):
    for port in (0, 22, 65536, plan.rpc_port):
        with pytest.raises(Problem, match="INVALID_LOOPBACK_PORTS"):
            easytier.plan(plan.host, plan.source, plan.core, plan.sha256, port, plan.rpc_port)
    with pytest.raises(Problem, match="OVERLAY_PROFILE_REQUIRED"):
        easytier.plan(
            replace(plan.host, mode="native"),
            plan.source,
            plan.core,
            plan.sha256,
            plan.port,
            plan.rpc_port,
        )
    with pytest.raises(Problem, match="INSPECTION_NOT_APPROVED"):
        managed.refresh(
            tmp_path,
            plan.host,
            external="absent",
            plan=plan,
            approval=approval(plan),
            monitor=Queue(),
            scope=dict(system=True, gpu=True, envs=["env"]),
            inspection_approval="bad",
        )
