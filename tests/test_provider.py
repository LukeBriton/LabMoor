"""CLI to managed.refresh using inert files, synthetic Windows tables and fake handles."""

import hashlib
import json
import socket
import subprocess
import sys
import time
from contextlib import nullcontext
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from labmoor import (
    _winroutes,
    _winstate,
    _wintrust,
    easytier,
    managed,
    observer,
    operation,
    provider,
    state,
    transport,
)
from labmoor.cli import main
from labmoor.inventory import Host, save
from labmoor.private import Problem, encode, write

SYSTEM = dict(system=True, gpu=False, envs=[])
REGISTER = ("network", "register", "--host", "lab")
APPROVE = ("network", "approve", "--host", "lab")
DOCTOR = ("doctor", "--host", "lab")
OFFLINE = (*DOCTOR, "--via", "managed")
REFRESH = (*OFFLINE, "--refresh")
STATUS = ("network", "provider", "--host", "lab")
REVOKE = ("network", "revoke", "--host", "lab")


def payload(scope, issue=""):
    data = dict(version=1, os="Linux", arch="x86_64", cpu=4, memory_mib=1024, environments=[])
    if scope["gpu"]:
        card = dict(
            uuid="GPU-12345678-0000-0000-0000-000000000000",
            model="Mock",
            total_mib=1024,
            free_mib=900,
            utilization=1,
            driver="555.1",
        )
        tools = [
            dict(operation=op, available=True, exit=0, duration_ms=7, category="OK", nvml=None)
            for op in ("devices", "capability")
        ]
        data.update(version=2, driver_cuda="12.5", toolkit="11.8", tools=tools, gpus=[card])
        if scope.get("gpu_details"):
            data.update(kernel_driver="555.1", nvcc="12.3", nvcc_release="12.3")
            tools.append(dict(tools[-1], operation="compiler"))
        if issue == "infra":
            data.update(
                gpus=None,
                driver_cuda=None,
                tools=[dict(tools[0], exit=18, category="NVIDIA_DRIVER_LIBRARY_MISMATCH")],
            )
        if issue == "duplicate":
            data["gpus"].append(card)
    return encode(data)


@pytest.fixture
def lab(tmp_path, monkeypatch, capsys):
    def deny(*args, **kwargs):
        pytest.fail("unexpected process, socket or DNS lookup")

    for module, name in ((socket, "socket"), (socket, "getaddrinfo"), (subprocess, "Popen")):
        monkeypatch.setattr(module, name, deny)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    base = tmp_path / "应用 folder"
    home = tmp_path / "私有 home"
    runtime = base / "runtime"
    runtime.mkdir(parents=True)
    source = base / "profile.toml"
    source.write_text(
        '[network_identity]\nnetwork_name="private"\nnetwork_secret="fixture-only"\n'
        '[[peer]]\nuri="tcp://192.0.2.20:12999"\n[[peer]]\nuri="udp://192.0.2.20:12999"\n'
        "[flags]\nproxy_forward_by_system=true\n"
    )
    for name, module, key in (
        ("easytier-core.exe", observer, "CORE_SHA256"),
        ("easytier-cli.exe", observer, "CLI_SHA256"),
        ("Packet.dll", easytier, "PACKET_SHA256"),
    ):
        (base / name).write_bytes(name.encode())
        monkeypatch.setattr(module, key, hashlib.sha256(name.encode()).hexdigest())
    key, trust = tmp_path / "key", tmp_path / "trust"
    key.write_bytes(b"not-a-real-key")
    trust.write_bytes(b"fixture-only")
    host = Host(
        "lab",
        "Synthetic",
        "test",
        "192.0.2.42",
        2222,
        "researcher",
        str(key),
        str(trust),
        "external-overlay",
    )
    save(home, host, host.profile)
    lab = SimpleNamespace(
        home=home,
        runtime=runtime,
        source=source,
        host=host,
        issue="",
        attempts=[],
        children=[],
        queries=[],
        prompts=[],
        snaps=0,
        token=_winstate.Token(True, 1, "sid"),
    )

    def confirm(message, words):
        lab.prompts.append(words)
        if words.startswith(lab.issue) and lab.issue:
            raise Problem("OPERATION_DECLINED", 3)

    monkeypatch.setattr(operation, "confirm", confirm)
    monkeypatch.setattr(_winstate, "token_state", lambda: lab.token)
    monkeypatch.setattr(_winstate, "ordinary", lambda: None)
    monkeypatch.setattr(_wintrust, "private_acl", lambda *args: "acl")
    monkeypatch.setattr(_wintrust, "hold", lambda paths: nullcontext())

    def run(*args, code=0):
        result = main(["--home", str(home), *map(str, args), "--json"])
        output = capsys.readouterr()
        assert not output.err
        assert result == code, output.out
        for hidden in (
            "fixture-only",
            "not-a-real-key",
            "researcher",
            "192.0.2.",
            "profile.toml",
            "private",
            "easytier-core.exe",
        ):
            assert hidden not in output.out.replace("private_record_saved", "")
        return json.loads(output.out)

    def register(route="trusted-overlay", privilege="elevated-explicit", name="lab"):
        args = (
            *REGISTER[:-1],
            name,
            "--file",
            source,
            "--runtime",
            runtime,
            "--route-policy",
            route,
            "--privilege",
            privilege,
        )
        preview = run(*args)
        assert not preview["saved"] and not preview["authorized"] and preview["udp_omitted"] == 1
        out = run(*args, "--confirm", preview["preview"])
        assert out["saved"] and not out["authorized"]

    lab.run = run
    lab.register = register
    lab.file = lambda kind: provider.path(home, host, kind)

    class Child:
        stopped = False
        pid = 123

        def poll(self):
            return 0 if self.stopped else None

        def terminate(self):
            assert not self.stopped
            if lab.issue != "stuck":
                self.stopped = True

        def wait(self, timeout):
            if not self.stopped:
                raise subprocess.TimeoutExpired("inert", timeout)

    def launch(plan, config):
        assert config.read_bytes() == plan.config
        assert run_status_consumed()
        if lab.issue == "launch":
            raise OSError("private")
        child = Child()
        lab.children.append(child)
        return child

    def run_status_consumed():
        record = provider.load(lab.file("operation"))
        return provider.load(operation.decision(home, record["id"]))["decision"] == "consumed"

    def live():
        return lab.children and not lab.children[-1].stopped

    def listeners():
        if lab.issue == "port":
            return [_winstate.Listener(999, "127.0.0.1", 50222, True)]
        if live() or lab.issue == "residual" and lab.children:
            return [_winstate.Listener(123, "127.0.0.1", p, True) for p in (50222, 50223)]
        return []

    def query(exe, args, deadline):
        assert run_status_consumed()
        lab.queries.append(args)
        if args == ["--version"]:
            return f"{exe.stem} {observer.BUILD}".encode()
        if args[-2] == "route":
            route = dict(ipv4=host.address, path_len=2, next_hop_ipv4="")
            if lab.issue == "direct":
                route.update(path_len=1, next_hop_ipv4="DIRECT")
            if lab.issue == "long":
                route.update(path_len=3)
            return encode(
                [
                    dict(
                        ipv4="192.0.2.5/24",
                        path_len=0,
                        next_hop_ipv4="-",
                        hostname="labmoor",
                        version=observer.BUILD,
                    ),
                    route,
                ]
            )
        assert args[-2:] == ["port-forward", "list"]
        return encode(
            dict(
                cfgs=[
                    dict(
                        socket_type=0,
                        bind_addr=dict(ip={"Ipv4": {"addr": 2130706433}}, port=50222),
                        dst_addr=dict(ip={"Ipv4": {"addr": 3221226026}}, port=2222),
                    )
                ]
            )
        )

    def inspect(args, raw):
        scope = json.loads(raw)
        assert live() and args[-2] == "127.0.0.1"
        assert "HostKeyAlias=[192.0.2.42]:2222" in args and "StrictHostKeyChecking=yes" in args
        assert "IdentityAgent=none" in args and "PreferredAuthentications=publickey" in args
        lab.attempts.append(scope)
        if lab.issue in ("identity", "residual"):
            raise transport.TransportFailure("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3, "HOST_KEY")
        if lab.issue == "timeout":
            raise Problem("SSH_TIMEOUT", 4)
        if lab.issue == "interrupt":
            raise KeyboardInterrupt
        return payload(scope, lab.issue)

    def snapshot():
        lab.snaps += 1
        entries = ()
        if lab.issue == "changed" and lab.snaps >= 4:
            entries = (_winroutes.Entry(4, 1, 2, "0.0.0.0/0", "192.0.2.2", 5, 2, 0, 1, 10, 9),)
        if lab.issue == "missing" and lab.snaps == 5:
            raise Problem("ROUTE_UNAVAILABLE", 5)
        return _winroutes.Snapshot("test", entries)

    monkeypatch.setattr(_winroutes, "snapshot", snapshot)
    monkeypatch.setattr(_winstate, "listeners", listeners)
    monkeypatch.setattr(
        _winstate,
        "instances",
        lambda: {999} if lab.issue == "external" else {123} if live() else set(),
    )
    monkeypatch.setattr(managed, "_launch", launch)
    monkeypatch.setattr(observer, "query", query)
    monkeypatch.setattr(transport, "bounded", inspect)
    return lab


def test_registration_is_offline(lab):
    assert not lab.run(*STATUS)["registered"]
    lab.register()
    assert lab.run(*STATUS)["configuration_available"]
    assert lab.run(*REFRESH, code=3)["hosts"][0]["error"] == "NOT_AUTHORIZED"
    lab.run(*OFFLINE, code=4)
    lab.run(*DOCTOR, "--refresh", code=3)
    lab.run("doctor", "--all", "--refresh", code=4)
    lab.run("doctor", "--all", "--via", "managed", "--refresh", code=2)
    lab.run(*DOCTOR, "--via", "native", code=3)
    lab.run(*APPROVE, "--gpu-details", code=2)
    lab.run(*APPROVE, "--valid-for", "1801", code=2)
    assert not lab.queries and not lab.attempts
    for f in lab.home.rglob("*.json"):
        assert b"fixture-only" not in f.read_bytes() and b"not-a-real-key" not in f.read_bytes()
    assert "runtime" not in (lab.home / "inventory.json").read_text()


def test_repeated_cli_and_provenance(lab):
    lab.register()
    assert lab.run(*APPROVE)["authorized"]
    assert lab.run(*STATUS)["requires_presence"]
    first = lab.run(*REFRESH)["hosts"][0]
    assert first["data"]["version"] == 1 and first["windows_samples"] == 5
    assert first["cleanup_confirmed"] and first["route_ready"] and first["ssh_verified"]
    assert lab.run(*OFFLINE)["hosts"][0]["cached"]
    assert lab.run(*REFRESH, code=3)["hosts"][0]["error"] == "APPROVAL_CONSUMED"
    lab.run(*APPROVE, "--gpu")
    second = lab.run(*REFRESH)["hosts"][0]
    assert second["data"]["version"] == 2 and second["scope"]["gpu"]
    assert lab.attempts == [SYSTEM, dict(SYSTEM, gpu=True)]
    assert len(lab.children) == 2 and all(c.stopped for c in lab.children)
    assert lab.snaps == 10 and not (lab.runtime / "managed.lock").exists()
    assert lab.prompts.count("ELEVATED lab") == 2
    assert len(list(lab.runtime.glob("used-*"))) == 2
    assert len(list((lab.home / "managed").glob("decision-*"))) == 2
    stored = provider.load(lab.file("cache"))
    assert all(stored[k] for k in ("plan", "registration", "target", "runtime", "profile", "build"))
    assert stored["host"] == "lab" and stored["provider"] == "easytier"
    assert not state.record_path(lab.home, lab.host, "cache").exists()
    assert lab.run(*OFFLINE)["hosts"][0]["data"] == second["data"]
    assert "approval" not in second and "plan" not in second


@pytest.mark.parametrize(
    "change",
    [
        "version",
        "unexpected",
        "route",
        "privilege",
        "source",
        "trust",
        "credential",
        "binary",
        "operator",
        "scope",
        "provider",
        "copy",
        "port",
    ],
)
def test_replacement(lab, change):
    lab.register()
    lab.run(*APPROVE)
    file = lab.file("provider")
    record = provider.load(file)
    if change == "version":
        record["version"] = True
    elif change == "unexpected":
        record["extra"] = True
    elif change == "source":
        lab.source.write_bytes(lab.source.read_bytes() + b"\n")
    elif change == "trust":
        Path(lab.host.known_hosts).write_text("changed")
    elif change == "credential":
        k = Path(lab.host.identity_file)
        new = k.with_suffix(".new")
        new.write_bytes(k.read_bytes())
        new.replace(k)
    elif change == "binary":
        (lab.source.parent / "Packet.dll").write_bytes(b"changed")
    elif change == "operator":
        lab.token = replace(lab.token, operator="other")
    elif change == "scope":
        operation_file = lab.file("operation")
        pending = provider.load(operation_file)
        pending["inspection"]["gpu"] = True
        write(operation_file, pending)
    elif change == "provider":
        record["provider"] = "other"
    elif change == "route":
        record["options"]["route"] = "direct"
    elif change == "privilege":
        record["options"]["privilege"] = "unprivileged"
    elif change == "port":
        record["options"]["port"] += 2
    if change in ("route", "privilege", "provider", "version", "copy", "unexpected", "port"):
        write(file, record)
    lab.run(*REFRESH, code=5 if change == "version" else 3)
    assert not lab.queries and not lab.attempts


def test_expire_and_revoke(lab, monkeypatch):
    lab.register()
    lab.run(*APPROVE)
    assert lab.run(*REVOKE)["revoked"]
    assert lab.run(*REFRESH, code=3)["hosts"][0]["error"] == "APPROVAL_REVOKED"
    lab.run(*APPROVE, "--valid-for", "90")
    future = state.now() + timedelta(seconds=95)
    monkeypatch.setattr(state, "now", lambda: future)
    assert lab.run(*REFRESH, code=3)["hosts"][0]["error"] == "APPROVAL_EXPIRED"
    assert not lab.queries


def test_approval_requires_operator(lab, monkeypatch):
    lab.register()
    for label in ("TRUST", "NETWORK", "SYSTEM"):
        lab.issue = label
        lab.run(*APPROVE, code=3)
        assert not lab.file("operation").exists()
    lab.issue = ""
    lab.run(*APPROVE, "--gpu")
    lab.issue = "ELEVATED"
    lab.run(*REFRESH, code=3)
    assert not lab.queries and not lab.children


def test_no_redirected_consent(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    with pytest.raises(Problem, match="OPERATOR_REQUIRED"):
        operation.confirm("synthetic", "test")


@pytest.mark.parametrize(
    "issue,code",
    [
        ("external", 3),
        ("port", 3),
        ("launch", 4),
        ("long", 3),
        ("identity", 3),
        ("timeout", 4),
        ("interrupt", 5),
        ("stuck", 5),
        ("residual", 3),
        ("changed", 3),
        ("missing", 5),
        ("duplicate", 5),
        ("infra", 6),
    ],
)
def test_failures(lab, issue, code):
    lab.register()
    lab.run(*APPROVE, "--gpu")
    lab.issue = issue
    row = lab.run(*REFRESH, code=code)["hosts"][0]
    assert len(lab.attempts) <= 1 and len(lab.children) <= 1
    assert not lab.run(*STATUS)["authorized"]
    if issue == "infra":
        assert row["data"]["gpus"] is None and "gpus:query_unavailable" in row["missing"]
    else:
        assert row["data"] is None and row["failure"]
    if issue in ("stuck", "residual", "missing", "changed"):
        assert row["review_required"]
        assert lab.run(*STATUS)["review_required"]
    if issue in ("stuck", "residual"):
        assert (lab.runtime / "managed.lock" / "core.toml").exists() and not row[
            "cleanup_confirmed"
        ]
    if issue == "residual":
        assert row["state"] == "identity_unverified"
    if issue == "changed":
        assert row["windows_audit"] == "changed" and row["cleanup_confirmed"]
    if issue in ("interrupt", "identity", "timeout"):
        assert row["cleanup_confirmed"] and lab.children[0].stopped
    if issue in ("external", "port", "launch", "long"):
        assert not lab.attempts


def test_residual_and_competing_writer(lab):
    lab.register()
    lab.run(*APPROVE)
    with provider.writer(lab.home):
        assert lab.run(*STATUS)["controller_locked"]
        assert lab.run(*REFRESH, code=3)["hosts"][0]["error"] == "CONTROLLER_LOCKED"
        lab.run(*REVOKE, code=3)
    for item in ("core.toml", "managed.lock"):
        residual = lab.runtime / item
        residual.touch()
        assert lab.run(*STATUS)["residual"]
        lab.run(*REFRESH, code=5)
        assert residual.exists()
        residual.unlink()
    assert not lab.queries


def test_backup_quarantine_and_provider_switch(lab, monkeypatch):
    lab.register()
    direct = state.binding(lab.host, SYSTEM)
    state.authorize(lab.home, lab.host, SYSTEM, direct)
    monkeypatch.setattr(transport, "inspect_host", lambda *args: payload(SYSTEM))
    lab.run(*DOCTOR, "--via", "external", "--refresh")
    lab.run(*APPROVE)
    lab.run(*REFRESH)
    cache = ("cache", "backup", "--host", "lab", "--via", "managed")
    lab.run(*cache)
    lab.issue = "identity"
    lab.run(*APPROVE)
    lab.run(*REFRESH, code=3)
    lab.issue = "timeout"
    lab.run(*APPROVE)
    lab.run(*REFRESH, code=3)
    lab.run("cache", "restore", *cache[2:])
    for args in (OFFLINE, DOCTOR, (*DOCTOR, "--via", "external", "--refresh")):
        row = lab.run(*args, code=3)["hosts"][0]
        assert row["state"] == "identity_unverified" and row["data"] is None
    lab.run(*REFRESH, code=3)
    assert len(lab.attempts) == 3
    lab.issue = ""
    lab.run(*APPROVE)
    lab.run(*REFRESH)

    def fail(*args):
        raise Problem("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3)

    monkeypatch.setattr(transport, "inspect_host", fail)
    lab.run(*DOCTOR, "--refresh", code=3)
    assert lab.run(*OFFLINE, code=3)["hosts"][0]["state"] == "identity_unverified"


def test_ordinary_direct_details_and_freshness(lab, monkeypatch):
    lab.token = replace(lab.token, elevated=False)
    lab.register("direct", "unprivileged")
    lab.issue = "direct"
    lab.run(*APPROVE, "--gpu", "--gpu-details")
    assert lab.run(*REFRESH)["hosts"][0]["scope"]["gpu_details"]
    assert "ELEVATED lab" not in lab.prompts
    future = state.now() + timedelta(seconds=300)
    monkeypatch.setattr(state, "now", lambda: future)
    assert lab.run(*OFFLINE, code=6)["hosts"][0]["state"] == "stale"
    current = provider.load(lab.file("cache"))
    current["cleanup_confirmed"] = False
    write(lab.file("cache"), current)
    lab.run(*OFFLINE, code=5)


def test_cross_host_and_policy_replay(lab):
    lab.register()
    lab.run(*APPROVE)
    other = replace(lab.host, id="other", alias="other")
    save(lab.home, other, other.profile)
    lab.register(name="other")
    pending = provider.load(lab.file("operation"))
    write(provider.path(lab.home, other, "operation"), pending)
    out = lab.run("doctor", "--host", "other", "--via", "managed", "--refresh", code=3)
    assert out["hosts"][0]["error"] == "APPROVAL_MISMATCH"
    lab.register(route="direct")
    assert lab.run(*REFRESH, code=3)["hosts"][0]["error"] == "APPROVAL_MISMATCH"
    assert not lab.queries


def test_revoke_during_confirmation(lab, monkeypatch):
    lab.register()
    lab.run(*APPROVE)

    def revoke(*args):
        operation.revoke(lab.home, lab.host)

    monkeypatch.setattr(operation, "presence", revoke)
    assert lab.run(*REFRESH, code=3)["hosts"][0]["error"] == "APPROVAL_REVOKED"
    assert not lab.queries


def test_two_controllers(lab, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from labmoor import managed_cache

    lab.register()
    lab.run(*APPROVE)
    barrier = Barrier(2)
    monkeypatch.setattr(operation, "presence", lambda *args: barrier.wait(timeout=5))

    def refresh():
        try:
            return managed_cache.observe(lab.home, lab.host, True)["state"]
        except Problem as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: refresh(), range(2)))
    assert answers.count("fresh") == 1
    assert set(answers) & {"CONTROLLER_LOCKED", "APPROVAL_CONSUMED"}
    assert len(lab.attempts) == len(lab.children) == 1


def test_forced_exit_blocks_restore(lab, monkeypatch):
    lab.register()
    lab.run(*APPROVE)
    lab.run(*REFRESH)
    lab.run("cache", "backup", "--host", "lab", "--via", "managed")
    lab.run(*APPROVE)

    def interrupted(*args, **kwargs):
        raise SystemExit

    monkeypatch.setattr(managed, "refresh", interrupted)
    with pytest.raises(SystemExit):
        lab.run(*REFRESH)
    assert lab.run(*STATUS)["review_required"]
    lab.run("cache", "restore", "--host", "lab", "--via", "managed")
    assert lab.run(*OFFLINE, code=5)["hosts"][0]["data"] is None
    lab.run(*APPROVE, code=5)
    assert len(lab.attempts) == 1


def test_one_gpu_source_per_view(lab, monkeypatch):
    scope = dict(SYSTEM, gpu=True)
    state.authorize(lab.home, lab.host, scope, state.binding(lab.host, scope))
    monkeypatch.setattr(transport, "inspect_host", lambda *args: payload(scope))
    lab.run(*DOCTOR, "--via", "external", "--refresh")
    lab.register()
    lab.run(*APPROVE, "--gpu")
    lab.run(*REFRESH)
    for selection in ([], ["--host", "lab", "--via", "managed"]):
        rows = lab.run("gpu", "list", *selection)["hosts"]
        assert len(rows) == 1 and len(rows[0]["data"]["gpus"]) == 1
        assert rows[0]["endpoint"] == ("managed" if selection else "external-overlay")
    assert len(lab.attempts) == 1


def test_interrupt_reaps_owned_local_child(monkeypatch):
    created = []
    popen = subprocess.Popen

    def launch(*args, **kwargs):
        child = popen(*args, **kwargs)
        created.append(child)
        wait = child.wait

        def interrupt(timeout=None):
            child.wait = wait
            raise KeyboardInterrupt

        child.wait = interrupt
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(KeyboardInterrupt):
        transport.bounded([sys.executable, "-I", "-S", "-c", "import time; time.sleep(5)"], b"{}")
    assert len(created) == 1 and created[0].poll() is not None
