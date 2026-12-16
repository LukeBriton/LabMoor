"""Only synthetic files and owned fake process handles. No network calls."""

import hashlib
import json
import socket
import subprocess
import time
import tomllib
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest

from labmoor import _winroutes, _winstate, _wintrust, easytier, managed, observer, routes, transport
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

PAIRED = (
    GUI.replace("[flags]", '[[peer]]\nuri = "udp://192.0.2.20:12999"\n[flags]')
    + """
bind_device = false
dev_name = "private-device"
enable_quic_proxy = true
proxy_forward_by_system = true
relay_all_peer_rpc = true
"""
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(_winroutes, "snapshot", lambda: _winroutes.Snapshot("test", ()))
    monkeypatch.setattr(time, "sleep", lambda _: None)

    def deny(*args, **kwargs):
        pytest.fail("real networking or process start")

    monkeypatch.setattr(subprocess, "Popen", deny)
    monkeypatch.setattr(socket, "socket", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)


@pytest.fixture
def plan(tmp_path, monkeypatch):
    monkeypatch.setattr(_winstate, "ordinary", lambda: None)
    monkeypatch.setattr(observer, "BUILD", "2.6.4")
    monkeypatch.setattr(observer, "CLI_SHA256", hashlib.sha256(b"synthetic").hexdigest())
    packet = tmp_path / "Packet.dll"
    packet.write_bytes(b"synthetic companion")
    monkeypatch.setattr(easytier, "PACKET_SHA256", hashlib.sha256(packet.read_bytes()).hexdigest())
    src = tmp_path / "source.toml"
    src.write_text(GUI)
    core = tmp_path / "easytier-core.exe"
    core.write_bytes(b"synthetic, not an executable")
    monkeypatch.setattr(observer, "CORE_SHA256", hashlib.sha256(core.read_bytes()).hexdigest())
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
        forwarding_approved=True,
    )


def elevated(plan, monkeypatch):
    grant = approval(plan)
    token = _winstate.Token(True, 1, "synthetic-user")
    monkeypatch.setattr(_winstate, "token_state", lambda: token)
    monkeypatch.setattr(_wintrust, "hold", lambda paths: nullcontext())
    monkeypatch.setattr(_wintrust, "private_acl", lambda *args: "trusted")
    monkeypatch.setattr(_wintrust, "directory_binding", lambda *args: "verified")
    rt = replace(grant.runtime, privilege="elevated-explicit", token=token, directory_id="verified")
    key = rt.binding(plan, grant.expires)
    return replace(
        grant,
        runtime=rt,
        ordinary_user=False,
        network_approval=key,
        privilege_approval=managed.elevated_binding(key),
        risks_accepted=True,
    )


@pytest.mark.parametrize(
    "issue",
    [
        "missing",
        "cross-mode",
        "token",
        "operator",
        "directory",
        "unknown-mode",
        "risk",
        "scope",
        "forward",
        "expired",
        "config",
        "runtime",
        "ordinary",
        "start",
    ],
)
def test_elevated_refusals(plan, monkeypatch, tmp_path, issue):
    grant = elevated(plan, monkeypatch)
    scope = dict(system=True, gpu=False, envs=[])
    if issue == "missing":
        grant = replace(grant, privilege_approval=None)
    elif issue == "cross-mode":
        ordinary = replace(grant.runtime, privilege="unprivileged", token=None, directory_id=None)
        grant = replace(grant, network_approval=ordinary.binding(plan, grant.expires))
    elif issue in {"token", "operator"}:
        token = _winstate.Token(
            issue != "token", 1, "other" if issue == "operator" else "synthetic-user"
        )
        monkeypatch.setattr(_winstate, "token_state", lambda: token)
    elif issue == "directory":
        monkeypatch.setattr(_wintrust, "directory_binding", lambda *args: "changed")
    elif issue == "unknown-mode":
        grant = replace(grant, runtime=replace(grant.runtime, privilege="auto"))
    elif issue == "risk":
        grant = replace(grant, risks_accepted=False)
    elif issue == "scope":
        scope["gpu"] = True
    elif issue == "forward":
        grant = replace(grant, forwarding_approved=False)
    elif issue == "expired":
        grant = replace(grant, expires=0)
    elif issue == "config":
        plan.source.write_text(GUI + "\n")
    elif issue == "runtime":
        grant = replace(grant, runtime=replace(grant.runtime, cli_sha256="0" * 64))
    elif issue == "ordinary":
        grant = replace(grant, ordinary_user=True)
    elif issue == "start":
        monkeypatch.setattr(observer.Observer, "preflight", lambda self: None)
        monkeypatch.setattr(managed, "read", lambda *args: b"changed")
    with pytest.raises(Problem):
        managed.refresh(
            tmp_path,
            plan.host,
            external="absent",
            plan=plan,
            approval=grant,
            scope=scope,
            inspection_approval=grant.inspection(scope),
        )
    assert not (tmp_path / "managed.lock").exists()


def test_no_automatic_privilege_fallback(plan, monkeypatch, tmp_path):
    def deny():
        raise Problem("ORDINARY_USER_REQUIRED", 3)

    monkeypatch.setattr(_winstate, "ordinary", deny)
    monkeypatch.setattr(_winstate, "token_state", lambda: pytest.fail("automatic fallback"))
    with pytest.raises(Problem, match="ORDINARY_USER_REQUIRED"):
        with managed.connect(tmp_path, plan, approval(plan)):
            pytest.fail("started")
    assert not list(tmp_path.glob("used-*"))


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
        local = changes.get("local_id", "local")
        route = (
            routes.Route("direct", self.runtime.policy, local, 1)
            if local
            else routes.Route("local-pending", self.runtime.policy)
        )
        facts = observer.Evidence(
            child.pid, plan.approval, time.monotonic(), local, True, request, route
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
    assert status["packet_dll_verified"] and not status["version_verified"]
    assert result["profile_policy"] == "strict"


def convert(plan, policy):
    return easytier.plan(
        plan.host, plan.source, plan.core, plan.sha256, plan.port, plan.rpc_port, policy=policy
    )


def test_explicit_peer_policy(plan):
    plan.source.write_text(PAIRED)
    with pytest.raises(Problem, match="UNREVIEWED_OVERLAY_FLAGS"):
        plan.recheck()
    full = convert(plan, "no-tun-all-peers")
    tcp = convert(plan, "no-tun-paired-tcp")
    tcp.recheck()
    assert (full.peers, full.udp_retained, full.udp_omitted) == (2, 1, 0)
    assert (tcp.peers, tcp.udp_retained, tcp.udp_omitted) == (1, 0, 1)
    assert tomllib.loads(full.config.decode())["peer"] == tomllib.loads(PAIRED)["peer"]
    assert full.approval != tcp.approval
    with pytest.raises(Problem, match="TCP_PEERS_REQUIRED"):
        approval(full).runtime.check(full)
    approval(tcp).runtime.check(tcp)
    data = tomllib.loads(tcp.config.decode())
    assert data["peer"] == tomllib.loads(GUI)["peer"]
    assert not data["listeners"] and "rpc_portal" not in data and data["dhcp"]
    flags = data["flags"]
    assert flags["no_tun"] and flags["enable_encryption"] and not flags["bind_device"]
    assert "dev_name" not in flags and not flags["proxy_forward_by_system"]
    assert flags["relay_network_whitelist"] == "" and not flags["relay_all_peer_rpc"]
    assert flags["disable_relay_data"] and flags["disable_p2p"]
    for proto in ("kcp", "quic"):
        assert not flags[f"enable_{proto}_proxy"] and flags[f"disable_{proto}_input"]
    assert not tcp.summary()["authorized"] and plan.source.read_text() == PAIRED
    assert all(
        token not in json.dumps(tcp.summary())
        for token in ("private-device", "fixture-only", "192.0.2.", "synthetic-private")
    )


def test_paired_cli_preview_only(plan, tmp_path, capsys):
    save(tmp_path, plan.host, plan.host.profile)
    plan.source.write_text(PAIRED)
    args = [
        "--home",
        str(tmp_path),
        "network",
        "plan-easytier",
        "--file",
        str(plan.source),
        "--host",
        plan.host.id,
        "--core-version",
        "2.6.4",
        "--core",
        str(plan.core),
        "--sha256",
        plan.sha256,
        "--port",
        "50222",
        "--rpc-port",
        "50223",
        "--json",
    ]
    assert main(args) != 0
    assert "UNREVIEWED_OVERLAY_FLAGS" in capsys.readouterr().out
    assert main([*args, "--profile-policy", "no-tun-paired-tcp"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["profile_policy"] == "no-tun-paired-tcp" and summary["udp_omitted"] == 1
    assert not any(summary[key] for key in ("authorized", "saved", "runtime_validated"))
    assert not (tmp_path / "managed.lock").exists() and plan.source.read_text() == PAIRED


def test_ordinary_required_even_with_verified_files(plan, monkeypatch):
    def elevated():
        raise Problem("ORDINARY_USER_REQUIRED", 3)

    monkeypatch.setattr(_winstate, "ordinary", elevated)
    candidate = convert(plan, "no-tun-paired-tcp")
    with pytest.raises(Problem, match="ORDINARY_USER_REQUIRED"):
        observer.Observer(candidate, approval(candidate).runtime).preflight()


def test_target_only_overlay_rules(plan):
    chains = tomllib.loads(plan.config.decode())["acl"]["acl_v1"]["chains"]
    assert len(chains) == 3 and {c["chain_type"] for c in chains} == {1, 2, 3}
    for chain in chains:
        assert chain["enabled"] and chain["default_action"] == 2
        if chain["chain_type"] != 2:
            assert chain["rules"] == []
            continue
        [rule] = chain["rules"]
        assert rule["enabled"] and rule["action"] == 1 and rule["protocol"] == 1
        assert rule["destination_ips"] == [plan.host.address + "/32"]
        assert rule["ports"] == [str(plan.host.port)]


@pytest.mark.parametrize(
    ("source", "error"),
    [
        (PAIRED.replace("udp://192.0.2.20", "udp://192.0.2.21"), "UNPAIRED_UDP_PEER"),
        (PAIRED.replace('12999"\n[flags]', '12998"\n[flags]'), "UNPAIRED_UDP_PEER"),
        (PAIRED.replace("udp://", "tcp://"), "DUPLICATE_PEER"),
        (PAIRED.replace("udp://", "udp://user@"), "INVALID_OVERLAY_PEERS"),
        (PAIRED.replace("bind_device = false", "bind_device = 0"), "UNREVIEWED_OVERLAY_FLAGS"),
        (PAIRED.replace('"private-device"', "true"), "UNREVIEWED_OVERLAY_FLAGS"),
        (PAIRED + "enable_exit_node=true", "UNSAFE_NETWORK_POLICY"),
        (PAIRED + "enable_encryption=false", "UNSAFE_NETWORK_POLICY"),
        (PAIRED + 'relay_network_whitelist="*"', "UNREVIEWED_OVERLAY_FLAGS"),
        ("acl={}\n" + PAIRED, "UNREVIEWED_OVERLAY_FIELDS"),
        (PAIRED.replace("fixture-only", "$ENV"), "INVALID_NETWORK_VALUE"),
    ],
)
def test_reject_unsafe_conversion(plan, source, error):
    plan.source.write_text(source)
    with pytest.raises(Problem, match=error):
        convert(plan, "no-tun-paired-tcp")


@pytest.mark.parametrize("missing", [True, False])
def test_packet_required_before_execution(plan, tmp_path, missing):
    grant = approval(plan)
    packet = tmp_path / "Packet.dll"
    if missing:
        packet.unlink()
    else:
        packet.write_bytes(b"changed")
    assert not easytier.core_status(plan.core, plan.sha256)["packet_dll_verified"]
    with pytest.raises(Problem, match="PACKET_DLL_NOT_VERIFIED"):
        with managed.connect(tmp_path, plan, grant):
            pytest.fail("unverified dependency")
    assert not (tmp_path / "managed.lock").exists()


def test_policy_and_dll_invalidate_approval(plan, monkeypatch):
    other = convert(plan, "no-tun-paired-tcp")
    assert other.config == plan.config and other.approval != plan.approval
    with pytest.raises(Problem, match="UNREVIEWED_OVERLAY_POLICY"):
        convert(plan, "automatic")
    grant = approval(plan)
    monkeypatch.setattr(easytier, "PACKET_SHA256", "0" * 64)
    with pytest.raises(Problem, match="NETWORK_NOT_APPROVED"):
        managed.Session(plan, grant).check()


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


@pytest.mark.parametrize("content", [b"", b"synthetic"])
def test_private_log_cleanup(tmp_path, plan, monkeypatch, content):
    _, child = simulate(monkeypatch, plan)
    log = tmp_path / "managed.lock" / "easytier.log"
    expected = pytest.raises(Problem, match="RESIDUAL_MANAGED_FILES") if content else nullcontext()
    with expected, managed.connect(tmp_path, plan, approval(plan)):
        log.write_bytes(content)
    assert child.stopped
    assert log.exists() == bool(content)
    assert not (log.parent / "core.toml").exists()


def test_elevated_token_change_stops_before_ssh(tmp_path, plan, monkeypatch):
    grant = elevated(plan, monkeypatch)
    _, child = simulate(monkeypatch, plan)
    with managed.connect(tmp_path, plan, grant) as session:
        monkeypatch.setattr(
            _winstate, "token_state", lambda: _winstate.Token(True, 2, "synthetic-user")
        )
        scope = dict(system=True, gpu=False, envs=[])
        with pytest.raises(Problem, match="TOKEN_MISMATCH"):
            session.inspect(scope, grant.inspection(scope))
        assert not session.attempted
    assert child.stopped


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
    assert args[args.index("--file-log-level") + 1] == "off"
    assert args[args.index("--console-log-level") + 1] == "off"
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


@pytest.mark.parametrize("length", [None, True, 0, -1, 2.0, "2", 2147483648])
def test_invalid_route_length(plan, length):
    table = route_table(plan)
    table[1]["path_len"] = length
    with pytest.raises(Problem, match="INVALID_ROUTES"):
        observer.route(plan, approval(plan).runtime, encode(table))


def test_route_reasons_and_private_addresses(plan):
    table = route_table(plan)

    def classify(via=None):
        return routes.classify(encode(table), "2.6.4", plan.host.address, via)

    assert classify().kind == "direct"
    via = "192.0.2.7"
    assert classify(via).rejection == "RELAY_REQUIRED"
    dest = table.pop()
    assert classify().kind == "target-pending"
    local = table[0].pop("ipv4")
    table[0]["ipv4"] = ""
    assert classify().kind == "local-pending"
    table[0]["ipv4"] = local
    table.append(dest)
    dest.update(path_len=2, next_hop_ipv4=via + "/24")
    assert classify(via).rejection == "NEXT_HOP_NOT_DIRECT"
    table.append(dict(ipv4=via, path_len=1, next_hop_ipv4="DIRECT"))
    choice = classify()
    assert choice.kind == "indirect" and choice.neighbor and choice.length == 2
    assert choice.rejection == "UNAPPROVED_NEXT_HOP"
    assert classify(via).allowed()
    assert classify("192.0.2.8").rejection == "UNAPPROVED_NEXT_HOP"
    assert via not in repr(choice) + json.dumps(choice.summary())
    dest["path_len"] = 3
    assert classify(via).rejection == "UNSUPPORTED_PATH_LENGTH"
    dest.update(path_len=2, next_hop_ipv4="")
    assert classify(via).rejection == "NEXT_HOP_UNAVAILABLE"
    dest["next_hop_ipv4"] = via + "/bad"
    with pytest.raises(Problem, match="INVALID_ROUTES"):
        classify(via)


def test_unaddressed_intermediate_cannot_match_via(plan):
    table = route_table(plan)
    table.append(dict(ipv4="", path_len=1, next_hop_ipv4="DIRECT"))
    table[1].update(path_len=2, next_hop_ipv4="")
    for via in (None, "192.0.2.7"):
        result = routes.classify(encode(table), "2.6.4", plan.host.address, via)
        assert result.length == 2 and result.kind == "indirect"
        assert result.hop is None and result.neighbor is None
        assert result.rejection == "NEXT_HOP_UNAVAILABLE"
        with pytest.raises(Problem, match="UNAPPROVED_ROUTE"):
            result.allowed()


def trusted(plan, grant):
    runtime = replace(grant.runtime, route_policy="trusted-overlay")
    network = runtime.binding(plan, grant.expires)
    return replace(
        grant,
        runtime=runtime,
        network_approval=network,
        overlay_approval=managed.overlay_binding(network),
        privilege_approval=managed.elevated_binding(network) if runtime.token else None,
    )


def test_overlay_route_matrix(plan):
    table = route_table(plan)
    direct = approval(plan).runtime
    relay = replace(direct, route_policy="single-relay", via="192.0.2.7")
    overlay = replace(direct, route_policy="trusted-overlay")

    def accepts(*allowed):
        for rt in (direct, relay, overlay):
            if rt in allowed:
                assert observer.route(plan, rt, encode(table))
            else:
                with pytest.raises(Problem, match="UNAPPROVED_ROUTE"):
                    observer.route(plan, rt, encode(table))

    accepts(direct, overlay)
    table[1].update(path_len=2, next_hop_ipv4=relay.via)
    accepts()
    table.append(dict(ipv4=relay.via, path_len=1, next_hop_ipv4="DIRECT"))
    accepts(relay, overlay)
    table[1]["next_hop_ipv4"] = table[2]["ipv4"] = "192.0.2.8"
    accepts(overlay)
    table[2].update(path_len=2, next_hop_ipv4="")
    accepts()
    table[1]["next_hop_ipv4"] = ""
    table[2].update(ipv4="", path_len=1, next_hop_ipv4="DIRECT")
    accepts(overlay)
    result = observer.classify(plan, overlay, encode(table))
    assert result.hop is result.neighbor is result.rejection is None
    assert result.summary()["policy"] == "trusted-overlay"
    table[1]["path_len"] = 3
    accepts()


@pytest.mark.parametrize(
    "via,policy",
    [
        ("192.0.2.7", "trusted-overlay"),
        ("192.0.2.7", "direct"),
        (None, "single-relay"),
        (None, "any"),
    ],
)
def test_conflicting_policies(plan, via, policy):
    with pytest.raises(Problem, match="INVALID_ROUTE_POLICY"):
        replace(approval(plan).runtime, via=via, route_policy=policy).binding(plan, 1)


@pytest.mark.parametrize(
    "bad",
    [
        "absent",
        "null",
        "direct",
        "placeholder",
        "self",
        "duplicate",
        "noninteger",
        "overflow",
        "invalid_neighbor",
        "wrong_core",
    ],
)
def test_overlay_malformed(plan, bad):
    table = route_table(plan)
    dest = table[1]
    dest.update(path_len=2, next_hop_ipv4="")
    if bad == "absent":
        del dest["next_hop_ipv4"]
    elif bad in ("null", "direct", "placeholder", "self"):
        dest["next_hop_ipv4"] = {
            "null": None,
            "direct": "DIRECT",
            "placeholder": "-",
            "self": table[0]["ipv4"],
        }[bad]
    elif bad == "duplicate":
        table.append(dict(dest, ipv4=dest["ipv4"] + "/24"))
    elif bad in ("noninteger", "overflow"):
        dest["path_len"] = True if bad == "noninteger" else 2**31
    elif bad == "wrong_core":
        table[0]["hostname"] = "other"
    else:
        table.append(dict(ipv4="", path_len=1, next_hop_ipv4=""))
    with pytest.raises(Problem, match="INVALID_ROUTES|AMBIGUOUS_ROUTE|WRONG_CORE"):
        observer.route(plan, trusted(plan, approval(plan)).runtime, encode(table))


def test_overlay_grants(plan, monkeypatch, tmp_path):
    direct = elevated(plan, monkeypatch)
    grant = trusted(plan, direct)
    scope = dict(system=True, gpu=False, envs=[])
    assert grant.network_approval != direct.network_approval
    assert grant.inspection(scope) != direct.inspection(scope)
    for invalid, error in [
        (replace(grant, overlay_approval=None), "OVERLAY_NOT_APPROVED"),
        (
            replace(grant, overlay_approval=managed.overlay_binding(direct.network_approval)),
            "OVERLAY_NOT_APPROVED",
        ),
        (replace(direct, overlay_approval=grant.overlay_approval), "OVERLAY_NOT_APPROVED"),
        (replace(grant, runtime=direct.runtime), "NETWORK_NOT_APPROVED"),
        (replace(direct, runtime=grant.runtime), "NETWORK_NOT_APPROVED"),
        (replace(grant, privilege_approval=direct.privilege_approval), "ELEVATED_NOT_APPROVED"),
        (replace(grant, route_only=True), "NETWORK_NOT_APPROVED"),
        (replace(grant, expires=grant.expires + 1), "NETWORK_NOT_APPROVED"),
    ]:
        with pytest.raises(Problem, match=error):
            managed.Session(plan, invalid).check()
    with pytest.raises(Problem, match="SYSTEM_ONLY_REQUIRED"):
        trusted(plan, approval(plan)).inspection(dict(scope, gpu=True))
    for external, error in [
        ("absent", "INSPECTION_NOT_APPROVED"),
        ("ready", "NETWORK_NOT_APPROVED"),
    ]:
        with pytest.raises(Problem, match=error):
            managed.refresh(
                tmp_path,
                plan.host,
                external=external,
                plan=plan,
                approval=grant,
                scope=scope,
                inspection_approval=direct.inspection(scope),
            )
    assert not list(tmp_path.glob("used-*"))


@pytest.mark.parametrize("mismatch", ["request", "local", "policy", "missing"])
def test_overlay_evidence_identity(plan, monkeypatch, tmp_path, mismatch):
    grant = trusted(plan, approval(plan))
    _, child = simulate(monkeypatch, plan)
    with managed.connect(tmp_path, plan, grant) as session:
        previous = session.evidence

        def inconsistent(proc, deadline, request):
            route = previous.route
            if mismatch == "policy":
                route = replace(route, policy="direct")
            if mismatch == "local":
                route = replace(route, local_id="other")
            if mismatch == "missing":
                route = None
            return replace(
                previous,
                sampled=time.monotonic(),
                route=route,
                request=previous.request if mismatch == "request" else request,
            )

        monkeypatch.setattr(session.monitor, "sample", inconsistent)
        scope = dict(system=True, gpu=False, envs=[])
        with pytest.raises(Problem, match="STALE_NETWORK_EVIDENCE"):
            session.inspect(scope, grant.inspection(scope))
        assert not session.attempted
    assert child.stopped


@pytest.mark.parametrize("changed_at", ["running", "cleaned"])
def test_system_route_review_before_or_after_ssh(plan, tmp_path, monkeypatch, changed_at):
    empty = _winroutes.Snapshot("test", ())
    entry = _winroutes.Entry(4, 1, 2, "0.0.0.0/0", "192.0.2.2", 5, 2, 0, 1, 10, 9)
    changed = _winroutes.Snapshot("test", (entry,))
    samples = iter([empty, empty, changed if changed_at == "running" else empty, changed, changed])
    monkeypatch.setattr(_winroutes, "snapshot", lambda: next(samples))
    _, child = simulate(monkeypatch, plan)

    def inspect(args, payload):
        assert changed_at == "cleaned"
        return encode(
            dict(version=1, cpu=2, memory_mib=8192, os="Linux", arch="x86_64", environments=[])
        )

    monkeypatch.setattr(transport, "bounded", inspect)
    grant = approval(plan)
    scope = dict(system=True, gpu=False, envs=[])
    audit = managed.Audit()

    def run():
        return managed.refresh(
            tmp_path,
            plan.host,
            external="absent",
            plan=plan,
            approval=grant,
            scope=scope,
            inspection_approval=grant.inspection(scope),
            audit=audit,
        )

    if changed_at == "running":
        with pytest.raises(Problem, match="OS_ROUTES_CHANGED"):
            run()
        assert not audit.attempted
    else:
        result = run()
        assert result["ssh_verified"] and result["route_evidence"]["windows_review_required"]
    assert child.stopped and audit.cleaned and audit.changed


@pytest.mark.parametrize("scenario", ["diagnose", "forwarding", "inspect", "changed", "private"])
def test_route_only_and_rejection(plan, monkeypatch, tmp_path, scenario):
    diagnostic = scenario in {"diagnose", "forwarding", "private"}
    plan = easytier.plan(
        plan.host,
        plan.source,
        plan.core,
        plan.sha256,
        plan.port,
        plan.rpc_port,
        route_only=diagnostic,
    )
    grant = elevated(plan, monkeypatch)
    rt = replace(grant.runtime, retain_differences=scenario == "private")
    net = rt.binding(plan, grant.expires)
    grant = replace(
        grant,
        route_only=diagnostic,
        forwarding_approved=not diagnostic,
        runtime=rt,
        network_approval=net,
        privilege_approval=managed.elevated_binding(net, diagnostic),
    )
    child = Child()
    launched = []
    seen = []
    via = "192.0.2.7"

    def launch(p, path):
        cfg = tomllib.loads(path.read_text())
        if diagnostic:
            assert "port_forward" not in cfg
            assert all(not c["rules"] for c in cfg["acl"]["acl_v1"]["chains"])
        launched.append(True)
        return child

    def listeners():
        ports = [plan.rpc_port] if diagnostic else [plan.rpc_port, plan.port]
        if not launched or child.stopped:
            return []
        return [_winstate.Listener(child.pid, "127.0.0.1", port, True) for port in ports]

    def query(exe, args, deadline):
        if args == ["--version"]:
            return f"{exe.stem} 2.6.4".encode()
        if args[-2] == "port-forward":
            return encode(rules(plan) if scenario in {"forwarding", "changed"} else {"cfgs": []})
        seen.append(True)
        table = route_table(plan)
        if scenario != "changed" or len(seen) > 1:
            table[1].update(path_len=2, next_hop_ipv4=via)
            table.append(dict(ipv4=via, path_len=1, next_hop_ipv4="DIRECT"))
        return encode(table)

    monkeypatch.setattr(managed, "_launch", launch)
    monkeypatch.setattr(observer, "query", query)
    monkeypatch.setattr(_winstate, "instances", lambda: {child.pid} if listeners() else set())
    monkeypatch.setattr(_winstate, "listeners", listeners)
    audit = managed.Audit()
    scope = dict(system=True, gpu=False, envs=[])
    if diagnostic:
        with pytest.raises(Problem, match="INSPECTION_NOT_APPROVED"):
            grant.inspection(scope)
        with pytest.raises(Problem, match="INSPECTION_NOT_APPROVED"):
            managed.refresh(tmp_path, plan.host, external="ready", plan=plan, approval=grant)
        if scenario == "forwarding":
            with pytest.raises(Problem, match="UNEXPECTED_FORWARDING"):
                managed.diagnose(plan, grant, audit)
        else:
            result = managed.diagnose(plan, grant, audit)
            assert result["routes"][0]["rejection"] == "UNAPPROVED_NEXT_HOP"
    else:
        error = "NETWORK_EVIDENCE_CHANGED" if scenario == "changed" else "UNAPPROVED_ROUTE"
        with pytest.raises(Problem, match=error):
            managed.refresh(
                tmp_path,
                plan.host,
                external="absent",
                plan=plan,
                approval=grant,
                scope=scope,
                inspection_approval=grant.inspection(scope),
                audit=audit,
            )
    summary = audit.summary()
    assert len(launched) == 1 and child.stopped and summary["cleanup_confirmed"]
    assert not summary["ssh_attempted"] and len(summary["windows"]) == 5
    assert len(seen) == (2 if scenario == "changed" else 1)
    assert all(s not in json.dumps(summary) for s in ("192.0.2.", net, plan.approval))
    files = list(tmp_path.glob("routes-*.json"))
    if scenario == "private":
        [file] = files
        assert json.loads(file.read_bytes())["details"] == [{"request": 1, "next_hop": via}]
    else:
        assert files == []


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
        "elevated",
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
        "overlay_stable",
        "overlay_dynamic",
        "overlay_reject",
        "overlay_lost",
        "overlay_local_change",
        "overlay_wrong_target",
        "overlay_after",
    ],
)
def test_controller(plan, tmp_path, monkeypatch, issue):
    overlay = issue.startswith("overlay_")
    grant = elevated(plan, monkeypatch) if issue == "elevated" or overlay else approval(plan)
    if overlay:
        grant = trusted(plan, grant)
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
            if overlay:
                table[1].update(path_len=2, next_hop_ipv4="")
                table.append(dict(ipv4="", path_len=1, next_hop_ipv4="DIRECT"))
                if len(queries) > 1:
                    if issue == "overlay_dynamic":
                        if attempts:
                            table[1]["next_hop_ipv4"] = table[2]["ipv4"] = "192.0.2.8"
                        else:
                            table = route_table(plan)
                    if issue == "overlay_local_change":
                        table[0]["ipv4"] = "192.0.2.55"
                    if issue == "overlay_reject" or (issue == "overlay_after" and attempts):
                        table[1]["path_len"] = 3
                    if issue == "overlay_lost":
                        table.pop(1)
            if issue == "version":
                table[0]["version"] = "2.4.3"
            if issue == "route_lost" and len(queries) > 1:
                table.pop()
            if issue == "ip_changed" and attempts:
                table[0]["ipv4"] = "192.0.2.55"
            if issue == "early_exit":
                child.gone = True
            return encode(table)
        if issue == "overlay_wrong_target" and len(queries) > 2:
            invalid = rules(plan)
            invalid["cfgs"][0]["dst_addr"]["port"] += 1
            return encode(invalid)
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

    if issue in ("success", "elevated", "overlay_dynamic", "overlay_stable"):
        result = run()
        assert result["privilege"] == grant.runtime.privilege
        assert result["token_elevated"] == (issue == "elevated" or overlay)
        if overlay:
            assert result["route_policy"] == "trusted-overlay"
            audit = result["route_evidence"]
            assert len(audit["windows"]) == 5 and not audit["windows_review_required"]
            assert [event["path_len"] for event in audit["routes"]] == (
                [2, 1, 2] if issue == "overlay_dynamic" else [2, 2, 2]
            )
            assert "192.0.2." not in json.dumps(audit)
        assert result["cleanup_confirmed"] and result["ssh_verified"] and not result["cached"]
        assert result["endpoint"] == "managed" and result["plan"] == plan.approval
        assert queries == ["route", "port-forward"] * 3
        with pytest.raises(Problem, match="APPROVAL_CONSUMED"):
            run()
    else:
        with pytest.raises(KeyboardInterrupt if issue == "cancel" else Problem):
            run()
    assert len(attempts) == int(
        issue
        in (
            "success",
            "elevated",
            "cancel",
            "residual",
            "ip_changed",
            "overlay_dynamic",
            "overlay_stable",
            "overlay_after",
        )
    )
    assert len(started) <= 1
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
