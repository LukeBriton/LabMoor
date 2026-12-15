import json
import shlex
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

from labmoor import _probe, transport
from labmoor.inventory import Host
from labmoor.observations import validate
from labmoor.private import Problem
from labmoor.state import scope_info


def profile(tmp_path):
    return Host(
        "gpu",
        "Demo",
        "alias",
        "node.invalid",
        2222,
        "demo",
        (tmp_path / "本地 key").as_posix(),
        (tmp_path / "known hosts").as_posix(),
        "native",
    )


def test_fixed_invocation(tmp_path):
    h = profile(tmp_path)
    args = transport.invocation(h)
    assert args == transport.invocation(replace(h, mode="external-overlay"))
    assert args[1:4] == ["-F", "none", "-T"]
    assert args[-6:-1] == ["-p", "2222", "-l", "demo", "node.invalid"]
    options = {args[i + 1] for i, p in enumerate(args) if p == "-o"}
    assert {
        "BatchMode=yes",
        "TCPKeepAlive=yes",
        "ServerAliveInterval=0",
        "ServerAliveCountMax=3",
        "StrictHostKeyChecking=yes",
        "ForwardAgent=no",
        "ForwardX11=no",
        "ClearAllForwardings=yes",
        "ControlMaster=no",
        "ControlPath=none",
        "ControlPersist=no",
        "UpdateHostKeys=no",
        "ProxyCommand=none",
        "PermitLocalCommand=no",
        "Tunnel=no",
        "ConnectionAttempts=1",
        "RequestTTY=no",
        "IdentitiesOnly=yes",
        "IdentityAgent=none",
        "GlobalKnownHostsFile=none",
        "ConnectTimeout=5",
    } <= options
    assert f'IdentityFile="{h.identity_file}"' in options
    assert shlex.split(args[-1]) == [
        "exec",
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "-c",
        transport.Path(_probe.__file__).read_text(encoding="utf-8"),
    ]
    assert h.address not in args[-1]


def test_missing_client(tmp_path, monkeypatch):
    monkeypatch.setattr(transport, "client", lambda: tmp_path / "absent")
    with pytest.raises(Problem, match="SSH_UNAVAILABLE"):
        transport.inspect_host(profile(tmp_path), {})


def child(source):
    return [sys.executable, "-I", "-S", "-c", source]


@pytest.mark.parametrize(
    "source,error",
    [
        ("print('a'*65537)", "OUTPUT_LIMIT"),
        ("import sys;sys.stderr.write('a'*8193)", "OUTPUT_LIMIT"),
        (
            "import sys;sys.stderr.write('unknown key');sys.exit(255)",
            "SSH_TRUST_AUTH_OR_CONNECTION_FAILED",
        ),
        (
            "import sys;sys.stderr.write('changed key');sys.exit(255)",
            "SSH_TRUST_AUTH_OR_CONNECTION_FAILED",
        ),
        (
            "import sys;sys.stderr.write('unsupported option');sys.exit(255)",
            "SSH_TRUST_AUTH_OR_CONNECTION_FAILED",
        ),
        ("raise SystemExit(127)", "PROBE_UNAVAILABLE"),
    ],
)
def test_controlled_subprocess_errors(source, error):
    with pytest.raises(Problem, match=error):
        transport.bounded(child(source), b"{}")


def test_timeout_and_boundary(monkeypatch):
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        transport.bounded(child("import time;time.sleep(10)"), b"{}", timeout=0.2)
    monkeypatch.setenv("SYNTHETIC_SECRET", "confidential")
    source = (
        "import sys,os; assert 'SYNTHETIC_SECRET' not in os.environ; "
        "sys.stdout.buffer.write(b'a'*65536)"
    )
    assert len(transport.bounded(child(source), b"{}")) == 65536


@pytest.mark.parametrize(
    "path", ["../a", "a//b", "a/../b", "/etc", "dir\nother", "$(test)", "a;exit"]
)
def test_restricted_scope(path):
    with pytest.raises(Problem):
        scope_info({"system": False, "gpu": False, "envs": [path]})


def test_probe_missing_gpu_and_environment(monkeypatch):
    monkeypatch.setattr(
        _probe.os,
        "uname",
        lambda: SimpleNamespace(sysname="Linux", machine="aarch64"),
        raising=False,
    )
    monkeypatch.setattr(_probe, "capture", lambda *args: (9, b"", b"", False))
    monkeypatch.setattr(_probe, "metadata", lambda *args: "")
    monkeypatch.setattr(_probe, "conda_marker", lambda *args: False)
    scope = dict(system=False, gpu=True, envs=["env"])
    data = _probe.inspect(scope)
    missing = validate(data, scope_info(scope))
    assert data["gpus"] is None
    assert "gpus:query_unavailable" in missing and "env0:unavailable" in missing


def test_probe_metadata(monkeypatch, tmp_path):
    def metadata(base, relative):
        return {
            "meminfo": "MemTotal: 4096 kB",
            "env/pyvenv.cfg": "version = 3.11.7",
            "cuda/version.json": json.dumps({"cuda": {"version": "11.8"}}),
        }.get(relative, "")

    def smi(args, deadline):
        if "-q" in args:
            return 0, b"CUDA Version : 12.5", b"", False
        return (
            0,
            b"GPU-00000001-0000-0000-0000-000000000000, Synthetic, 16384, 400, [N/A], 552.1",
            b"",
            False,
        )

    monkeypatch.setattr(_probe, "metadata", metadata)
    monkeypatch.setattr(_probe, "capture", smi)
    monkeypatch.setattr(
        _probe.os,
        "uname",
        lambda: SimpleNamespace(sysname="Linux", machine="x86_64"),
        raising=False,
    )
    monkeypatch.setattr(_probe.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(_probe.os.path, "expanduser", lambda _: str(tmp_path))
    site = tmp_path / "env/lib/python3.11/site-packages"
    (site / "torch-2.3.1+cu121.dist-info").mkdir(parents=True)
    (site / "nvidia_cuda_runtime_cu12-12.1.1.dist-info").mkdir()

    def names(home, relative):
        path = tmp_path / relative
        return [p.name for p in path.iterdir()] if path.exists() else []

    monkeypatch.setattr(_probe, "package_names", names)
    scope = dict(system=True, gpu=True, envs=["env"])
    data = _probe.inspect(scope)
    assert data["memory_mib"] == 4 and data["driver_cuda"] == "12.5" and data["toolkit"] == "11.8"
    assert data["environments"] == [
        dict(
            kind="venv",
            python="3.11.7",
            torch="2.3.1+cu121",
            torch_cuda="121",
            cuda_runtime="12.1.1",
        )
    ]
    assert validate(data, scope_info(scope)) == ["gpu0.utilization:unavailable"]


def test_credential_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(transport, "client", lambda: transport.Path(sys.executable))
    with pytest.raises(Problem, match="CREDENTIAL_UNAVAILABLE"):
        transport.inspect_host(profile(tmp_path), {})


def test_conda_detection(monkeypatch):
    monkeypatch.setattr(_probe, "metadata", lambda *args: "")
    monkeypatch.setattr(_probe, "conda_marker", lambda *args: True)
    monkeypatch.setattr(_probe, "package_names", lambda *args: ())
    data = _probe.environment("/synthetic", "env")
    assert data["kind"] == "conda" and data["python"] is None


@pytest.mark.skipif(sys.platform != "linux", reason="Linux directory descriptors")
def test_linux_metadata_links(tmp_path):
    home = str(tmp_path)
    env = tmp_path / "env"
    (env / "conda-meta").mkdir(parents=True)
    (env / "conda-meta/history").touch()
    assert _probe.conda_marker(home, "env")
    (env / "pyvenv.cfg").write_bytes(b"version = 3.11.4")
    (env / "torch-2.0.dist-info").mkdir()
    (tmp_path / "link").symlink_to(env, target_is_directory=True)
    assert _probe.metadata(home, "env/pyvenv.cfg") == "version = 3.11.4"
    assert _probe.metadata(home, "link/pyvenv.cfg") == ""
    assert list(_probe.package_names(home, "env")) == ["torch-2.0.dist-info"]
    assert list(_probe.package_names(home, "link")) == []


def test_client_environment_allowlist(monkeypatch):
    monkeypatch.setenv("ProgramData", "synthetic-public-data")
    monkeypatch.setenv("SSH_AUTH_SOCK", "confidential")
    monkeypatch.setenv("SSH_ASKPASS", "confidential")
    monkeypatch.setenv("SYNTHETIC_TOKEN", "confidential")
    source = (
        "import os; "
        "assert not any(k in os.environ for k in "
        "('SSH_AUTH_SOCK','SSH_ASKPASS','SYNTHETIC_TOKEN')); "
        "print(os.environ.get('ProgramData','absent'))"
    )
    expected = b"synthetic-public-data" if sys.platform == "win32" else b"absent"
    assert transport.bounded(child(source), b"{}").strip() == expected


@pytest.mark.parametrize(
    "message,hint",
    [
        ("ssh: connect to host private port 22: Connection timed out", "NETWORK_TCP"),
        ("kex_exchange_identification: Connection closed by remote host", "PRE_BANNER_CLOSE"),
        ("Connection closed by private port 22", "UNKNOWN"),
        ("Unable to negotiate with private: no matching cipher", "HANDSHAKE"),
        ("Host key verification failed.", "HOST_KEY"),
        ("private: Permission denied (publickey).", "PUBLIC_KEY"),
        ("Permission denied (publickey)\nConnection refused", "UNKNOWN"),
        ("localized confidential", "UNKNOWN"),
    ],
)
def test_bounded_ssh_diagnostic(message, hint):
    source = f"import sys;sys.stderr.write({message!r});sys.exit(255)"
    with pytest.raises(transport.TransportFailure) as caught:
        transport.bounded(child(source), b"{}")
    assert caught.value.hint == hint
    assert str(caught.value) == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
    assert transport.ssh_hint(b"x" * 8192 + message.encode()) == "UNKNOWN"


def test_remote_command_hint():
    with pytest.raises(transport.TransportFailure) as caught:
        transport.bounded(child("raise SystemExit(127)"), b"{}")
    assert caught.value.hint == "REMOTE_COMMAND" and caught.value.status == 4
