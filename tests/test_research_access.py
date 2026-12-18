"""Research authority and evidence tests. All network operations are replaced."""

import json
import os
import sys
from datetime import timedelta
from unittest.mock import patch

import pytest

from labmoor import inventory, state, transport
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import access

SCOPE = digest({"action": "system-gpu"})
SAMPLE = dict(
    version=2,
    os="Linux",
    arch="x86_64",
    cpu=8,
    memory_mib=8192,
    environments=[],
    gpus=None,
    driver_cuda=None,
    toolkit=None,
    tools=[
        dict(
            operation="devices",
            available=False,
            exit=None,
            duration_ms=0,
            category="NOT_FOUND",
            nvml=None,
        )
    ],
)


def target(home):
    home.mkdir(mode=0o700, exist_ok=True)
    cred = home / "reference"
    trust = home / "trust"
    cred.write_text("fixture")
    trust.write_text("fixture-trust")
    host = inventory.Host(
        "worker",
        "Worker",
        "worker",
        "node.invalid",
        22,
        "fixture",
        str(cred),
        str(trust),
        "external-overlay",
    )
    inventory.save(home, host, host.profile)
    return host


def grant(home, host, actions=None, *, recovery=None):
    start = state.now()
    return access.declaration(
        home,
        host,
        actions or ["observe"],
        start.isoformat(),
        (start + timedelta(minutes=5)).isoformat(),
        digest("authorization"),
        SCOPE,
        recovery=recovery,
    )


@pytest.fixture
def approved(tmp_path):
    home = tmp_path.resolve() / "控制器"
    host = target(home)
    key = access.record(home, grant(home, host))
    return home, host, key


def local_result(argv, payload, timeout, *, request_limit):
    assert json.loads(payload) == {"system": True, "gpu": True, "envs": []}
    assert "StrictHostKeyChecking=yes" in argv
    assert "ForwardAgent=no" in argv
    assert "IdentityAgent=none" in argv
    assert (
        argv[-1]
        == transport.invocation(
            inventory.Host(
                "x",
                "x",
                "x",
                "test.invalid",
                22,
                "example",
                str(os.path.abspath("ref")),
                str(os.path.abspath("trust")),
                "native",
            )
        )[-1]
    )
    return None, transport.Capture(encode(SAMPLE), b"", 0, "OK", sent=True)


def test_explicit_gpu_evidence_and_no_permanent_permit(approved):
    home, host, key = approved
    with patch.object(transport, "_run", side_effect=local_result) as run:
        assert access.observe(home, host, key, SCOPE) == SAMPLE
        assert run.call_count == 1
    assert not state.record_path(home, host, "permit").exists()
    with access.transaction(home) as db:
        obs = access.latest(db, host.id, "system")
        assert obs["body"] == SAMPLE
        call = db.execute("select intent,outcome,received from research_calls").fetchone()
        assert call[1:] == ("TRANSPORT_OK", len(encode(SAMPLE)))
    proof = decode(next((home / "transport").glob("*.json")).read_bytes())
    assert proof["context"] == decode(call[0])
    assert proof["stdin_sha256"] == proof["context"]["stdin"]
    assert proof["stderr"]["bytes"] == 0


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "expired",
        "revoked",
        "scope",
        "trust",
        "credential",
        "isolation",
        "action",
        "operator",
        "short",
        "recovery",
    ],
)
def test_zero_launch(approved, case):
    home, host, key = approved
    now = state.now()
    scope = SCOPE
    if case == "missing":
        key = "bad"
    elif case == "expired":
        now += timedelta(hours=1)
    elif case == "revoked":
        access.revoke(home, key)
    elif case == "scope":
        scope = digest("changed")
    elif case in ("trust", "credential"):
        (home / ("trust" if case == "trust" else "reference")).write_text("changed reference")
    elif case == "isolation":
        (home / "managed").mkdir()
        (home / "managed" / "unverified-worker.json").touch()
    elif case == "action":
        key = access.record(home, grant(home, host, ["survey"]))
    elif case == "operator":
        with access.transaction(home) as db:
            db.execute("update research_grants set digest='bad'")
    elif case == "short":
        now += timedelta(seconds=285)
    elif case == "recovery":
        key = access.record(
            home, grant(home, host, ["hello", "status"], recovery=access.codec.identifier())
        )
    with patch.object(state, "now", return_value=now), patch.object(transport, "_run") as run:
        with pytest.raises(Problem):
            access.observe(home, host, key, scope)
        run.assert_not_called()


def test_invalid_recovery_and_time_window(approved):
    home, host, key = approved
    attempt = access.codec.identifier()
    with pytest.raises(Problem, match="RECOVERY_ONLY"):
        grant(home, host, ["hello", "submit"], recovery=attempt)
    with pytest.raises(Problem, match="INVALID_WINDOW"):
        access.declaration(
            home,
            host,
            ["observe"],
            state.now().isoformat(),
            (state.now() + timedelta(hours=9)).isoformat(),
            digest("test"),
            SCOPE,
        )
    read = access.record(home, grant(home, host, ["hello", "status"], recovery=attempt))
    with access.transaction(home) as db:
        access.check(db, home, host, read, "status", SCOPE, attempt)
        with pytest.raises(Problem, match="RECOVERY_ONLY"):
            access.check(db, home, host, read, "status", SCOPE, access.codec.identifier())


@pytest.mark.parametrize(
    "kind",
    [
        "SSH_TRUST_AUTH_OR_CONNECTION_FAILED",
        "SSH_TIMEOUT",
        "UNEXPECTED_STDERR",
        "INVALID_OBSERVATION",
    ],
)
def test_failures_and_quarantine(approved, kind):
    home, host, key = approved
    failure = transport.Capture(
        b"{}",
        b"noise" if kind == "UNEXPECTED_STDERR" else b"",
        255 if "TRUST" in kind else 0,
        "OK" if kind == "INVALID_OBSERVATION" else kind,
        sent=True,
    )
    with patch.object(transport, "_run", return_value=(None, failure)) as run:
        with pytest.raises(Problem, match=kind):
            access.observe(home, host, key, SCOPE)
        assert run.call_count == 1
    assert state.record_path(home, host, "unverified").exists() == ("TRUST" in kind)
    with access.transaction(home) as db:
        assert access.latest(db, host.id, "system")["error"] == kind
        assert db.execute("select count(*) from research_calls").fetchone()[0] == 1


def test_writer_released_on_context_exit(approved):
    import subprocess
    from pathlib import Path

    home, host, key = approved
    program = (
        "import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
        "from labmoor.research.access import writer;from labmoor.private import Problem\n"
        "try:\n with writer(Path(sys.argv[2])): pass\n"
        "except Problem as e: print(e.code)"
    )

    def acquire():
        return subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                program,
                str(Path(access.__file__).parents[2]),
                str(home),
            ]
        ).strip()

    with access.writer(home):
        assert acquire() == b"CONTROLLER_BUSY"
    assert acquire() == b""


def test_bulk_requires_dedicated_journal(tmp_path):
    argv = [
        sys.executable,
        "-I",
        "-S",
        "-B",
        "-c",
        "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())",
    ]
    data = b"X" * 100000
    with pytest.raises(Problem, match="RESEARCH_EVIDENCE_REQUIRED"):
        transport.bounded(argv, data, request_limit=transport.RESEARCH_IN, bulk=True)
    with pytest.raises(Problem, match="REQUEST_LIMIT"):
        transport.bounded(argv, data, request_limit=transport.RESEARCH_IN)
    with transport.recording(tmp_path.resolve(), dict(operation="submit")):
        assert transport.bounded(argv, data, request_limit=transport.RESEARCH_IN, bulk=True) == data
    with transport.recording(tmp_path.resolve(), dict(operation="observe")):
        with pytest.raises(Problem, match="RESEARCH_EVIDENCE_REQUIRED"):
            transport.bounded(argv, data, request_limit=transport.RESEARCH_IN, bulk=True)
