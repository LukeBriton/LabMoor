import json
import os
import socket
import subprocess
from dataclasses import asdict, replace
from datetime import timedelta
from pathlib import Path

import pytest

from labmoor import state, transport
from labmoor.cli import main
from labmoor.inventory import Host, import_ssh, inventory, save
from labmoor.private import Problem, encode, write


@pytest.fixture
def host(tmp_path):
    anchor = tmp_path / "known hosts"
    anchor.write_text("synthetic verified public reference", encoding="utf8")
    return Host(
        "a",
        "实验 A",
        "demo",
        "example.invalid",
        22,
        "synthetic_user",
        str(tmp_path / "never-read key"),
        str(anchor),
        "native",
    )


@pytest.fixture
def run(tmp_path, capsys, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("unexpected process or DNS")

    monkeypatch.setattr(subprocess, "Popen", unexpected)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)

    def cli(*args, code=0):
        actual = main(["--home", str(tmp_path), *args, "--json"])
        out = capsys.readouterr()
        assert not out.err
        assert "synthetic_user" not in out.out and "never-read" not in out.out
        assert "example.invalid" not in out.out and "confidential" not in out.out
        assert actual == code, out.out
        data = json.loads(out.out)
        assert data["ok"] == (code == 0)
        return data

    return cli


def test_import_and_preview(tmp_path, host, run):
    path = tmp_path / "带 空格"
    config = """Host *
 User synthetic_user
 Port 2222
Host other
 HostName other.invalid
 IdentityFile ~/ignored
Host demo
 Port 22
 User ignored
 HostName example.invalid
 IdentityFile "~/never-read key"
"""
    path.write_text(config, encoding="utf8")
    before = path.read_bytes()
    args = ("hosts", "import-ssh", "--file", str(path), "--alias", "demo", "--id", "a")
    plan = run(*args)
    assert not plan["saved"] and plan["port"] == 2222
    assert inventory(tmp_path) == []
    run(*args, "--confirm", "invalid", code=3)
    run(*args, "--confirm", plan["profile"])
    assert path.read_bytes() == before
    (found,) = inventory(tmp_path)
    assert found.user == host.user and found.address == host.address
    assert len(run("hosts", "list")["hosts"]) == 1
    run("doctor", "--host", "a", "--refresh", code=3)
    run(*args, code=2)


@pytest.mark.parametrize(
    "line",
    [
        "Match exec test",
        "ProxyCommand helper",
        "PermitLocalCommand yes",
        "LocalCommand x",
        "KnownHostsCommand tool",
        "RemoteCommand x",
        "Include *.conf",
        "ProxyJump indirect",
        "ControlMaster auto",
        "ControlPath path",
        "ControlPersist yes",
        "UpdateHostKeys yes",
        "ForwardAgent yes",
        "ForwardX11 yes",
        "LocalForward 1 host:2",
        "RemoteForward 1 host:2",
        "DynamicForward 1",
        "Tunnel yes",
        "Host *.example",
        "Host a b",
        "IdentityFile ~/two",
        "UserKnownHostsFile a b",
        "StrictHostKeyChecking no",
        "HostName bad extra",
    ],
)
def test_reject_directives(tmp_path, line, run):
    path = tmp_path / "config"
    path.write_text(
        "Host demo\n HostName example.invalid\n User test\n IdentityFile ~/one\n " + line
    )
    run("hosts", "import-ssh", "--file", str(path), "--alias", "demo", "--id", "a", code=2)
    assert not (tmp_path / "inventory.json").exists()
    with pytest.raises(Problem):
        import_ssh(path, "missing", "id", "name", "native")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("address", "-oControlPath=evil"),
        ("address", "self;exit"),
        ("alias", "line\nbreak"),
        ("address", "a b"),
        ("id", "../a"),
        ("user", "$(example)"),
        ("user", "-G"),
        ("mode", "managed"),
        ("port", True),
        ("port", 65536),
        ("identity_file", "~/%d"),
        ("known_hosts", "//server/share/file"),
        ("name", "fault\x00"),
    ],
)
def test_reject_invalid_profiles(host, field, value):
    with pytest.raises(Problem):
        replace(host, **{field: value})


def test_inventory_schema_and_duplicates(tmp_path, host, run):
    row = asdict(host)
    file = tmp_path / "inventory.json"
    for rows in (
        [row, {**row, "alias": "x"}],
        [row, {**row, "id": "x"}],
        [{**row, "password": "confidential"}],
        [{"id": "x"}],
    ):
        write(file, {"hosts": rows, "version": 1})
        run("hosts", "validate", code=2)
    file.write_text('{"version":1,"version":1,"hosts":[]}')
    run("hosts", "validate", code=5)
    file.write_bytes(b"x" * 262145)
    run("hosts", "validate", code=5)


def register(host, run):
    args = (
        "hosts",
        "add",
        "--id",
        host.id,
        "--alias",
        host.alias,
        "--address",
        host.address,
        "--user",
        host.user,
        "--identity-file",
        host.identity_file,
        "--known-hosts",
        host.known_hosts,
        "--mode",
        host.mode,
    )
    preview = run(*args)
    result = run(*args, "--confirm", preview["profile"])
    assert result["saved"] and not result["authorized"]
    return result


def grant(host, run):
    args = ("hosts", "authorize", "--host", host.id, "--known-hosts", host.known_hosts, "--gpu")
    response = run(*args)
    assert not response["authorized"]
    run(*args, "--system", "--confirm", response["binding"], code=3)
    assert run(*args, "--confirm", response["binding"])["authorized"]


def response():
    return {
        "version": 1,
        "os": "Linux",
        "arch": "x86_64",
        "environments": [],
        "driver_cuda": "12.5",
        "toolkit": "11.8",
        "gpus": [
            dict(
                uuid="GPU-1234567" + str(i),
                model="Synthetic",
                total_mib=1000,
                free_mib=900 - i,
                utilization=20,
                driver="555.1",
            )
            for i in (0, 1)
        ],
    }


def test_approval_refresh_cache_recovery(host, tmp_path, run, monkeypatch):
    register(host, run)
    assert run("hosts", "validate")["count"] == 1
    run("doctor", "--all", "--refresh", code=4)
    grant(host, run)
    run("doctor", "--host", "a", code=4)
    monkeypatch.setattr(transport, "inspect_host", lambda h, s: encode(response()))
    result = run("doctor", "--host", "a", "--refresh")["hosts"][0]
    assert result["state"] == "fresh" and not result["cached"]
    assert result["runtime_usability"] == "unverified"

    def offline(*args):
        raise Problem("SSH_TIMEOUT", 4)

    monkeypatch.setattr(transport, "inspect_host", offline)
    assert run("gpu", "list")["hosts"][0]["data"]["gpus"] == response()["gpus"]
    run("cache", "backup", "--host", "a")
    cache = tmp_path / "state/cache-a.json"
    before = cache.read_bytes()
    assert b"synthetic_user" not in before and b"example.invalid" not in before
    assert b"never-read" not in before
    failed = run("doctor", "--host", "a", "--refresh", code=4)["hosts"][0]
    assert failed["state"] == "stale" and failed["observed_at"] == result["observed_at"]
    cache.write_bytes(b"bad")
    run("doctor", "--host", "a", "--cached", code=5)
    run("cache", "restore", "--host", "a")
    assert cache.read_bytes() == before
    backup = tmp_path / "state/backup-a.json"
    backup.write_bytes(b"corrupt")
    run("cache", "restore", "--host", "a", code=5)
    assert cache.read_bytes() == before
    future = state.now() + timedelta(seconds=state.TTL)
    monkeypatch.setattr(state, "now", lambda: future)
    assert run("doctor", "--all", code=6)["hosts"][0]["state"] == "stale"
    run("hosts", "revoke", "--host", "a")
    backup.write_bytes(before)
    run("cache", "restore", "--host", "a", code=3)
    run("doctor", "--host", "a", "--refresh", code=3)


@pytest.mark.parametrize(
    "field,value",
    [
        ("user", "changed"),
        ("address", "other.invalid"),
        ("port", 2222),
        ("mode", "external-overlay"),
        ("alias", "renamed"),
        ("identity_file", "~/other"),
    ],
)
def test_change_invalidates(host, tmp_path, run, field, value):
    register(host, run)
    grant(host, run)
    file = tmp_path / "inventory.json"
    current = json.loads(file.read_bytes())
    current["hosts"][0][field] = value
    write(file, current)
    assert run("doctor", "--all", "--refresh", code=3)["hosts"][0]["state"] == "invalidated"
    run("gpu", "list", code=3)


def test_multi_host_and_trust_failure(host, tmp_path, run, monkeypatch):
    b = replace(host, id="b", alias="other", mode="external-overlay")
    for h in (host, b):
        register(h, run)
        grant(h, run)
    register(replace(host, id="c", alias="unapproved"), run)

    def fake(h, scope):
        if h.id == "b":
            raise Problem("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3)
        assert h.id == "a" and scope["gpu"]
        return encode(response())

    monkeypatch.setattr(transport, "inspect_host", fake)
    arow, brow = run("doctor", "--all", "--refresh", code=6)["hosts"]
    assert arow["state"] == "fresh" and brow["state"] == "identity_unverified"
    assert arow["binding"] != brow["binding"]
    Path(host.known_hosts).write_text("changed")
    run("doctor", "--host", "a", "--cached", code=3)


@pytest.mark.parametrize(
    "payload",
    [
        b"{}",
        b"bad",
        b'{"version":1,"version":1}',
        b"[]",
        b"\xff",
        encode(response())[:-1],
        b"banner" + encode(response()),
        encode({**response(), "extra": "confidential"}),
        encode({**response(), "gpus": response()["gpus"] * 20}),
    ],
)
def test_untrusted_response(host, run, monkeypatch, payload):
    register(host, run)
    grant(host, run)
    monkeypatch.setattr(transport, "inspect_host", lambda h, s: payload)
    assert run("doctor", "--all", "--refresh", code=5)["hosts"][0]["data"] is None


def test_atomic_failure(tmp_path, host, monkeypatch):
    save(tmp_path, host, host.profile)

    def fail(*args):
        raise OSError

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        write(tmp_path / "inventory.json", {})
    assert inventory(tmp_path) == [host]


def test_unsupported_network(run):
    assert run("network", "connect", "confidential", code=2)["error"]["code"] == "INVALID_ARGUMENTS"


def test_packaged_examples(tmp_path, run):
    examples = Path(__file__).resolve().parents[1] / "examples"
    run(
        "hosts",
        "import-ssh",
        "--file",
        str(examples / "ssh.synthetic.conf"),
        "--alias",
        "demo-gpu",
        "--id",
        "demo",
    )
    result = run(
        "network",
        "import-easytier",
        "--file",
        str(examples / "easytier.synthetic.toml"),
        "--core-version",
        "2.4.3",
    )
    assert result["preview_only"] and not result["saved"] and result["peer_count"] == 1
    assert not list(tmp_path.iterdir())


def test_private_preview(tmp_path, run):
    path = tmp_path / "input"
    path.write_text(
        '[network_identity]\nnetwork_name="confidential"\nnetwork_secret="confidential"'
    )
    args = ("network", "import-easytier", "--file", str(path), "--core-version")
    result = run(*args, "2.6.4")
    assert result["secret_present"] and not result["runtime_validated"]
    run(*args, "2.0", code=2)
    for text in (
        "malformed",
        "rpc_portal='confidential'",
        "listeners=['confidential']",
        "[[port_forward]]\ndst='confidential'",
        "unexpected=true",
        "[flags]\nno_tun=1",
    ):
        path.write_text('network_identity={network_name="confidential"}\n' + text)
        run(*args, "2.4.3", code=2)
    assert list(tmp_path.iterdir()) == [path]


def test_reject_network_paths_before_stat(run, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("network path reached filesystem")

    monkeypatch.setattr(Path, "is_file", unexpected)
    share = "//example.invalid/share/file"
    run("hosts", "import-ssh", "--file", share, "--alias", "a", "--id", "a", code=2)
    run("--home", share, "hosts", "list", code=2)


def test_authorization_requires_verified_reference(host, run):
    register(host, run)
    args = ("hosts", "authorize", "--host", "a", "--known-hosts")
    assert run(*args, "~/unknown", code=3)["error"]["code"] == "TRUST_REFERENCE_MISMATCH"
    run(*args, host.known_hosts, "--env", "../env", code=2)
    Path(host.known_hosts).write_bytes(b"")
    assert run(*args, host.known_hosts, code=3)["error"]["code"] == "TRUST_UNAVAILABLE"


def test_cache_identity_failure_and_corruption(host, tmp_path, run, monkeypatch):
    register(host, run)
    grant(host, run)
    monkeypatch.setattr(transport, "inspect_host", lambda h, s: encode(response()))
    run("doctor", "--host", "a", "--refresh")
    run("cache", "backup", "--host", "a")

    def failed(*args):
        raise Problem("SSH_TRUST_AUTH_OR_CONNECTION_FAILED", 3)

    monkeypatch.setattr(transport, "inspect_host", failed)
    run("doctor", "--host", "a", "--refresh", code=3)
    hidden = run("doctor", "--host", "a", "--cached", code=3)["hosts"][0]
    assert hidden["data"] is None and hidden["state"] == "identity_unverified"
    run("cache", "restore", "--host", "a")
    assert run("gpu", "list", code=3)["hosts"][0]["data"] is None

    def timeout(*args):
        raise Problem("SSH_TIMEOUT", 4)

    monkeypatch.setattr(transport, "inspect_host", timeout)
    assert run("doctor", "--host", "a", "--refresh", code=3)["hosts"][0]["data"] is None
    monkeypatch.setattr(transport, "inspect_host", lambda h, s: encode(response()))
    assert run("doctor", "--host", "a", "--refresh")["hosts"][0]["data"] == response()
    cache = tmp_path / "state/cache-a.json"
    old = json.loads(cache.read_bytes())
    for field, value in (
        ("version", True),
        ("ttl", True),
        ("observed_at", "confidential"),
        ("failure", {"code": "confidential", "at": old["observed_at"]}),
        ("data", []),
    ):
        write(cache, {**old, field: value})
        run("gpu", "list", "--host", "a", code=5)
    cache.write_bytes(b"x" * 262145)
    run("doctor", "--host", "a", code=5)


def test_scoped_offline_observations(host, tmp_path, run, monkeypatch):
    register(host, run)
    args = (
        "hosts",
        "authorize",
        "--host",
        "a",
        "--known-hosts",
        host.known_hosts,
        "--env",
        "confidential/venv",
    )
    permit = run(*args)
    run(*args, "--confirm", permit["binding"])
    data = dict(
        version=1,
        os="Linux",
        arch="aarch64",
        environments=[
            dict(kind="conda", python="3.11", torch="2.1", torch_cuda="121", cuda_runtime="12.1")
        ],
    )
    monkeypatch.setattr(transport, "inspect_host", lambda h, s: encode(data))
    run("doctor", "--host", "a", "--refresh")
    assert run("doctor", "--host", "a")["hosts"][0]["data"] == data
    assert b"confidential" not in (tmp_path / "state/cache-a.json").read_bytes()
    assert run("gpu", "list", code=6)["hosts"][0]["missing"] == ["gpus:not_authorized"]
    grant(host, run)
    run("doctor", "--host", "a", code=3)
