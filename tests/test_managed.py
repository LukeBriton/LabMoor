"""Only synthetic files and owned fake process handles. No network calls."""

import hashlib
import json
import socket
import subprocess
import time
import tomllib
from dataclasses import replace
from types import SimpleNamespace

import pytest

from labmoor import _winstate, easytier, managed, observer, transport
from labmoor.cli import main
from labmoor.inventory import Host, save
from labmoor.private import Problem, encode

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
    cli = plan.core.with_name("easytier-cli.exe")
    cli.write_bytes(b"synthetic")
    runtime = observer.Runtime(
        plan.core.parent, cli, hashlib.sha256(cli.read_bytes()).hexdigest(), "2.6.4"
    )
    expires = time.time() + 120
    return managed.Preflight(
        plan.approval,
        "2.6.4",
        expires,
        "absent",
        runtime,
        runtime.binding(plan, expires),
        private_acl_verified=True,
        forced_shutdown_accepted=True,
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
    child = Child()
    samples = []

    def start(p, path):
        assert p == plan and path.read_bytes() == plan.config
        return child

    def sample(self, proc, deadline, request):
        facts = observer.Evidence(
            child.pid, plan.approval, time.monotonic(), "local", True, request
        )
        samples.append(facts)
        return replace(facts, **changes)

    monkeypatch.setattr(managed, "_launch", start)
    monkeypatch.setattr(observer.Observer, "preflight", lambda self: None)
    monkeypatch.setattr(observer.Observer, "sample", sample)
    monkeypatch.setattr(_winstate, "listeners", lambda: [])
    return samples, child


def test_transformation_and_cli(plan, tmp_path, capsys):
    data = tomllib.loads(plan.config.decode())
    assert data["flags"]["no_tun"] and data["flags"]["disable_upnp"]
    assert not data["flags"]["enable_kcp_proxy"] and not data["listeners"]
    assert data["port_forward"] == [
        dict(proto="tcp", bind_addr="127.0.0.1:50222", dst_addr="192.0.2.42:2222")
    ]
    assert "rpc_portal" not in data and data["hostname"] == "labmoor"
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
        dict(forced_shutdown_accepted=False),
        dict(private_acl_verified=False),
        dict(network_approval="bad"),
    ],
)
def test_preconditions(tmp_path, plan, update):
    with pytest.raises(Problem):
        with managed.connect(tmp_path, plan, replace(approval(plan), **update)):
            pytest.fail("unapproved")


def test_prefer_external_and_recheck(tmp_path, plan):
    with managed.connect(tmp_path, plan, replace(approval(plan), external="ready")) as s:
        assert s is None
    assert not (tmp_path / "managed.lock").exists()
    plan.core.write_bytes(b"changed")
    with pytest.raises(Problem, match="CORE_NOT_VERIFIED"):
        with managed.connect(tmp_path, plan, approval(plan)):
            pytest.fail("changed program")


def test_managed_inspection(tmp_path, plan, monkeypatch):
    events, child = simulate(monkeypatch, plan)
    grant = approval(plan)
    scope = dict(system=True, gpu=False, envs=[])
    key = grant.inspection(scope)

    def fake(args, payload):
        assert args[-2] == "127.0.0.1" and args[-5] == "50222"
        assert "HostKeyAlias=[192.0.2.42]:2222" in args and "StrictHostKeyChecking=yes" in args
        assert "UpdateHostKeys=no" in args and json.loads(payload) == scope
        return encode(
            dict(version=1, cpu=8, memory_mib=2048, os="Linux", arch="x86_64", environments=[])
        )

    monkeypatch.setattr(transport, "bounded", fake)
    with managed.connect(tmp_path, plan, grant) as s:
        assert s.status()["ssh_service"] is None and not s.status()["ssh_verified"]
        with pytest.raises(Problem, match="NETWORK_CONFLICT"):
            with managed.connect(tmp_path, plan, grant):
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
    [dict(pid=42), dict(plan_id="other"), dict(sampled=float("inf")), dict(sampled=0)],
)
def test_evidence_conflict(tmp_path, monkeypatch, plan, changes):
    events, child = simulate(monkeypatch, plan, **changes)
    with pytest.raises(Problem):
        with managed.connect(tmp_path, plan, approval(plan)):
            pytest.fail("invalid evidence")
    assert child.stopped


@pytest.mark.parametrize("changes", [dict(local_id=None), dict(mapping_verified=False)])
def test_partial_readiness_timeout(tmp_path, monkeypatch, plan, changes):
    _, child = simulate(monkeypatch, plan, **changes)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    with pytest.raises(Problem, match="NETWORK_READINESS_TIMEOUT"):
        with managed.connect(tmp_path, plan, approval(plan)):
            pytest.fail("timeout")
    assert child.stopped


def test_stuck_cleanup_retains_lock(tmp_path, monkeypatch, plan):
    events, child = simulate(monkeypatch, plan)

    def fail(timeout):
        raise subprocess.TimeoutExpired("synthetic", timeout)

    monkeypatch.setattr(child, "wait", fail)
    with pytest.raises(Problem, match="CORE_CLEANUP_UNCONFIRMED"):
        with managed.connect(tmp_path, plan, approval(plan)):
            pass
    assert (tmp_path / "managed.lock" / "core.toml").read_bytes() == plan.config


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
    key = grant.inspection(scope)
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
            scope=scope,
            inspection_approval=key,
        )
    assert calls == [True] and child.stopped and not (tmp_path / "state").exists()


def test_no_stale_readiness(tmp_path, plan, monkeypatch):
    # Two observations can land on the same Windows monotonic clock tick.
    monkeypatch.setattr(time, "monotonic", lambda: 50.0)
    _, child = simulate(monkeypatch, plan)
    grant = approval(plan)
    with managed.connect(tmp_path, plan, grant) as s:
        initial = s.evidence
        monkeypatch.setattr(s.monitor, "sample", lambda proc, deadline, request: initial)
        scope = dict(system=True, gpu=False, envs=[])
        with pytest.raises(Problem, match="STALE_NETWORK_EVIDENCE"):
            s.inspect(scope, grant.inspection(scope))
        assert not s.attempted
    assert child.stopped


def test_distinct_samples_on_same_tick(tmp_path, plan, monkeypatch):
    monkeypatch.setattr(time, "monotonic", lambda: 50.0)
    samples, child = simulate(monkeypatch, plan)
    with managed.connect(tmp_path, plan, approval(plan)) as session:
        assert session.sample(52.0)
        assert samples[0].sampled == samples[1].sampled
        assert samples[0].request is not samples[1].request
    assert child.stopped


def test_changed_trust_anchor_aborts_before_start(tmp_path, plan):
    (tmp_path / "trust").write_text("rotated")
    with pytest.raises(Problem, match="MANAGED_PLAN_CHANGED"):
        with managed.connect(tmp_path, plan, approval(plan)):
            pytest.fail("rotated")


def test_child_exit_does_not_signal_another_process(tmp_path, plan, monkeypatch):
    events, child = simulate(monkeypatch, plan)
    child.gone = True
    with pytest.raises(Problem, match="CORE_EXITED"):
        with managed.connect(tmp_path, plan, approval(plan)):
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
    monkeypatch.setattr(managed, "environment", lambda: {"SystemRoot": "synthetic"})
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
            scope=dict(system=True, gpu=True, envs=["env"]),
            inspection_approval="bad",
        )


def route_table(plan):
    return [
        dict(
            ipv4="192.0.2.5/24", path_len=0, next_hop_ipv4="-", hostname="labmoor", version="2.6.4"
        ),
        dict(ipv4=plan.host.address, path_len=1, next_hop_ipv4="DIRECT"),
    ]


def rules(plan):
    return {
        "cfgs": [
            dict(
                socket_type=0,
                bind_addr=dict(ip={"Ipv4": {"addr": 2130706433}}, port=plan.port),
                dst_addr=dict(ip={"Ipv4": {"addr": 3221226026}}, port=plan.host.port),
            )
        ]
    }


def test_route_and_relay_policy(plan):
    runtime = approval(plan).runtime
    table = route_table(plan)
    assert observer.route(plan, runtime, encode(table))
    assert observer.route(plan, runtime, encode(table[:1])) is None
    via = "192.0.2.7"
    table.append(dict(ipv4=via, path_len=1, next_hop_ipv4="DIRECT"))
    table[1].update(path_len=2, next_hop_ipv4=via)
    with pytest.raises(Problem, match="UNAPPROVED_ROUTE"):
        observer.route(plan, runtime, encode(table))
    assert observer.route(plan, replace(runtime, via=via), encode(table))
    table.append(table[1])
    with pytest.raises(Problem, match="AMBIGUOUS_ROUTE"):
        observer.route(plan, runtime, encode(table))


@pytest.mark.parametrize(
    "bad", [b"{}", b"[]", b"[null]", b"[{}]", b'[{"a":0,"a":1}]', b'false,"extra":1']
)
def test_invalid_routes(plan, bad):
    with pytest.raises(Problem):
        observer.route(plan, approval(plan).runtime, bad)


@pytest.mark.parametrize("bad", ["port", "type", "second", "destination"])
def test_invalid_mapping(plan, bad):
    mapping = rules(plan)
    row = mapping["cfgs"][0]
    if bad == "port":
        row["bind_addr"]["port"] += 1
    elif bad == "type":
        row["socket_type"] = False
    elif bad == "second":
        mapping["cfgs"].append(row)
    else:
        row["dst_addr"]["ip"]["Ipv4"]["addr"] += 1
    with pytest.raises(Problem, match="INVALID_FORWARDING"):
        observer.mapping(plan, encode(mapping))


@pytest.mark.parametrize(
    "issue",
    [
        "success",
        "occupied",
        "duplicate",
        "wildcard",
        "udp",
        "version",
        "residual",
        "route_lost",
        "ip_changed",
        "early_exit",
        "core_start",
        "missing_inspection",
        "cancel",
        "replaced_owner",
        "stale_approval",
        "invalid_cli",
    ],
)
def test_controller(plan, tmp_path, monkeypatch, issue):
    grant = approval(plan)
    scope = dict(system=True, gpu=False, envs=[])
    child = Child()
    attempts = []
    queries = []
    started = []

    def alive():
        return bool(started and child.poll() is None)

    def instances():
        return {999} if issue == "duplicate" else {child.pid} if alive() else set()

    def listeners():
        row = _winstate.Listener(child.pid, "127.0.0.1", plan.port, True)
        if issue == "occupied" or (issue == "residual" and child.stopped):
            return [row]
        if not alive():
            return []
        rpc = replace(row, port=plan.rpc_port)
        if issue == "wildcard":
            rpc = replace(rpc, address="0.0.0.0")
        if issue == "udp":
            return [row, rpc, replace(row, tcp=False)]
        if issue == "replaced_owner" and queries:
            rpc = replace(rpc, pid=4242)
        return [row, rpc]

    def query(exe, args, deadline):
        assert deadline <= time.monotonic() + 2
        if args == ["--version"]:
            return f"{exe.stem} 2.6.4".encode()
        assert exe == grant.runtime.cli
        assert args[:4] == ["--rpc-portal", "127.0.0.1:50223", "--output", "json"]
        assert args[4:] in (["route", "list"], ["port-forward", "list"])
        queries.append(args[4])
        if args[4] == "route":
            table = route_table(plan)
            if issue == "version":
                table[0]["version"] = "2.4.3"
            if issue == "route_lost" and len(queries) > 1:
                table.pop()
            if issue == "ip_changed" and attempts:
                table[0]["ipv4"] = "192.0.2.55"
            if issue == "early_exit":
                child.gone = True
            return encode(table)
        return encode(rules(plan))

    def launch(p, path):
        if issue == "core_start":
            raise OSError("private")
        started.append(True)
        return child

    def inspect(args, payload):
        attempts.append(args)
        assert args[-2] == "127.0.0.1" and "HostKeyAlias=[192.0.2.42]:2222" in args
        assert json.loads(payload) == scope
        if issue == "cancel":
            raise KeyboardInterrupt
        return encode(
            dict(version=1, os="Linux", arch="x86_64", cpu=2, memory_mib=4096, environments=[])
        )

    monkeypatch.setattr(_winstate, "ordinary", lambda: None)
    monkeypatch.setattr(_winstate, "instances", instances)
    monkeypatch.setattr(_winstate, "listeners", listeners)
    monkeypatch.setattr(observer, "query", query)
    monkeypatch.setattr(managed, "_launch", launch)
    monkeypatch.setattr(transport, "bounded", inspect)
    if issue == "stale_approval":
        grant = replace(grant, expires=time.time() - 1)
    if issue == "invalid_cli":
        grant.runtime.cli.write_bytes(b"changed")

    def run():
        return managed.refresh(
            tmp_path,
            plan.host,
            external="absent",
            plan=plan,
            approval=grant,
            scope=scope,
            inspection_approval=None if issue == "missing_inspection" else grant.inspection(scope),
        )

    if issue == "success":
        result = run()
        assert result["cleanup_confirmed"] and result["ssh_verified"] and not result["cached"]
        assert result["endpoint"] == "managed" and result["plan"] == plan.approval
        assert queries == ["route", "port-forward"] * 3
        with pytest.raises(Problem, match="APPROVAL_CONSUMED"):
            run()
    else:
        with pytest.raises(KeyboardInterrupt if issue == "cancel" else Problem):
            run()
    assert len(attempts) == int(issue in ("success", "cancel", "residual", "ip_changed"))
    assert not (tmp_path / "state").exists()
    assert not started or child.stopped or child.gone
    assert (tmp_path / "managed.lock").exists() == (issue == "residual")
    assert bool(list(tmp_path.rglob("core.toml"))) == (issue == "residual")


@pytest.mark.parametrize(
    ("tcp", "v6", "stride"),
    [(True, True, 56), (True, False, 24), (False, True, 28), (False, False, 12)],
)
def test_windows_tables(tcp, v6, stride):
    buf = bytearray(stride)
    buf[(15 if v6 else 7 if tcp else 3)] = 1
    idx = 20 if v6 else 8 if tcp else 4
    buf[idx : idx + 2] = bytes([1, 2])
    buf[-4] = 42
    raw = (1).to_bytes(4, "little") + buf
    assert _winstate.rows(raw, tcp, v6) == [
        _winstate.Listener(42, "::1" if v6 else "0.0.0.1", 258, tcp)
    ]
    with pytest.raises(Problem):
        _winstate.rows(raw[:-1], tcp, v6)
