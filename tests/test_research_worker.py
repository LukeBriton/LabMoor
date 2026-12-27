"""Real Linux processes and the packaged v3 worker, with local pipes replacing SSH."""

import os
import shlex
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from labmoor import state
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest
from labmoor.research import deployment, evidence, physical, survey
from labmoor.research import protocol as wire
from labmoor.snapshot import policy

linux = pytest.mark.skipif(
    sys.platform != "linux" or getattr(os, "getuid", lambda: 0)() == 0,
    reason="requires non-root Linux Python",
)
SAMPLE = b"""import json,os,sys,time
from pathlib import Path
print('before',flush=True)
print('error message',file=sys.stderr)
assert sys.argv[1:]==["$(exit 4) ; 'safe'",'a b']
assert os.environ['CUDA_VISIBLE_DEVICES']==''
assert 'SSH_AUTH_SOCK' not in os.environ
assert os.environ['HOME'] != str(Path.cwd())
time.sleep(0.3)
out=Path(os.environ['LABMOOR_OUTPUT_DIR'])
(out/'metrics.json').write_text(json.dumps({'loss':0.25}))
(out/'epoch.pt').write_bytes(b'checkpoint sample')
print('after',flush=True)
"""


def make_sub(target, source=SAMPLE, seconds=10):
    file = dict(path="run.py", sha256=policy.hash_bytes(source), bytes=len(source))
    manifest = dict(version=3, files=[file], bytes=len(source))
    spec = dict(
        manifest=manifest,
        entry="run.py",
        argv=["$(exit 4) ; 'safe'", "a b"],
        imports=[],
        outputs=["metrics.json"],
        checkpoints=["epoch.pt"],
        cpu=1,
        memory_mib=64,
        seconds=seconds,
        log_bytes=1024**2,
        artifact_bytes=65536,
    )
    contract = dict(
        deployment=digest(target),
        node=target["node"],
        placement=digest("placement"),
        inputs=spec,
        snapshot=wire.manifest(manifest),
        env=None,
        gpu=None,
        references=[],
    )
    if target.get("runner") == deployment.FROZEN[wire.SHARING]:
        contract["runner"] = wire.SHARING
    elif target.get("runner") == deployment.FROZEN[wire.DUAL]:
        contract["runner"] = wire.DUAL
    elif target.get("runner") not in deployment.FROZEN.values():
        contract["runner"] = wire.VERSION
    return dict(
        run=codec.identifier(),
        attempt=codec.identifier(),
        approval=digest("approved"),
        plan=digest("plan"),
        expires=(state.now() + timedelta(minutes=2)).isoformat(),
        contract=contract,
    )


def local_boot(fs):
    """Local fixtures on WSL1/overlay bypass only the field filesystem-type admission."""
    if fs in physical.LOCAL:
        return deployment.command()
    assert fs in ("wslfs", "overlay", "tmpfs", "zfs")
    code = Path(physical.__file__).read_text(encoding="utf-8")
    code += "\nLOCAL=(*LOCAL," + repr(fs) + ",)\n"
    code += Path(deployment.bootstrap.__file__).read_text(encoding="utf-8")
    return survey.fixed(code + "\nboot_main()\n")


class Worker:
    def __init__(self, root, *, version=wire.VERSION):
        import pwd

        self.root = root
        self.user = pwd.getpwuid(os.getuid()).pw_name
        # The test interpreter may differ from the system Python used over SSH.
        query = dict(
            account=self.user,
            nonce=codec.identifier(),
            target=dict(root=str(root), resources={}, catalog={}, environments={}, aliases={}),
        )
        output = subprocess.run(
            shlex.split(survey.command())[1:],
            input=wire.frame(query),
            capture_output=True,
            timeout=12,
            check=True,
        )
        self.node = survey.verify(output.stdout, query)["node"]
        self.package = deployment.archive(version)
        self.runner = policy.hash_bytes(self.package)
        storage = physical.storage(str(root), {})
        self.cmd = local_boot(storage["path"]["chain"][-1]["mount"]["fs"])
        self.target = dict(
            account=self.user,
            root=str(root),
            folder="lm3-" + "a" * 32,
            node=digest(self.node),
            storage=digest(storage["path"]),
            cooperative=True,
            runner=self.runner,
        )
        self.proof = None

    def pipe(self, raw):
        args = shlex.split(self.cmd)
        assert args[0] == "exec" and len(args) == 7
        result = subprocess.run(
            args[1:],
            input=raw,
            timeout=12,
            capture_output=True,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"},
        )
        assert result.returncode == 0 and not result.stderr, result.stderr
        return result.stdout

    def install(self):
        packet = deployment.header("install", self.target, None) + self.package
        raw = self.pipe(packet)
        deployment.verified(raw)
        self.proof = wire.parse(raw)["installed"]
        assert self.proof["binding"] == digest(self.target)
        return packet

    def rpc(self, op, body):
        message = wire.request(op, body)
        raw = self.pipe(
            deployment.header("rpc", self.target, self.proof) + wire.frame(message, wire.REQUEST)
        )
        deployment.verified(raw)
        return wire.response(message, raw)

    def submit(self, sub, source=SAMPLE):
        return self.rpc("submit", dict(submission=sub, source=wire.b64(source)))

    def until(self, sub, states):
        deadline = time.monotonic() + 12
        prior = None
        while time.monotonic() < deadline:
            message = self.rpc("status", dict(ref=wire.reference(sub)))
            prior = evidence.reconcile(sub, self.node, prior, message)
            if prior["execution"] in states:
                return prior
            time.sleep(0.08)
        pytest.fail("last worker state " + repr(prior))


def read_item(name):
    return dict(name=name, offset=0, identity=None, prior=policy.hash_bytes(b""))


def _short_result(worker, sub, source):
    """Synchronize this short fixture with publication, then require a single real status."""
    path = worker.root / worker.target["folder"] / sub["attempt"] / "receipt.json"
    with patch.object(worker, "rpc", wraps=worker.rpc) as calls:
        accepted = worker.submit(sub, source)
        prior = evidence.reconcile(sub, worker.node, None, accepted)
        assert prior["phase"] == "ACCEPTED"
        # Only the final RPC supplies terminal evidence. Reading here orders the test after
        # the supervisor's last atomic replacement without suppressing status errors.
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            with path.open("rb") as stream:
                raw = stream.read(262145)
            assert len(raw) <= 262144
            kind = decode(raw)["events"][-1]["kind"]
            if kind == "exited":
                break
            if kind == "rejected":
                pytest.fail("short fixture rejected before exit")
            time.sleep(0.01)
        else:
            pytest.fail("timed out waiting for short fixture exit receipt")
        final = worker.rpc("status", dict(ref=wire.reference(sub)))
    assert [call.args[0] for call in calls.call_args_list] == ["submit", "status"]
    assert final["events"][:1] == accepted["events"] and final["events"][-1]["kind"] == "exited"
    return evidence.reconcile(sub, worker.node, prior, final)


@linux
@pytest.mark.parametrize(
    "version", ["research-3.1", "research-3.2", "research-3.3", "research-3.4", "research-3.5"]
)
def test_multicore_worker_contract(tmp_path, version):
    worker = Worker(tmp_path, version=version)
    worker.install()
    hello = worker.rpc("hello", {})
    assert hello["version"] == version
    assert ("dual-gpu" in hello["capabilities"]) == (version in (wire.DUAL, wire.VERSION))
    source = (
        b"import os\n"
        b"for k in ('OMP', 'OPENBLAS', 'MKL', 'NUMEXPR'):\n"
        b"    assert os.environ[k + '_NUM_THREADS'] == '4'\n"
    )
    sub = make_sub(worker.target, source)
    sub["contract"]["inputs"]["cpu"] = 4
    if version == "research-3.1":
        assert "cpu-capacity" not in hello["capabilities"]
        with pytest.raises(Problem, match="RUNNER_INVALID_MESSAGE"):
            worker.rpc("preflight", dict(contract=sub["contract"]))
        return
    assert "cpu-capacity" in hello["capabilities"]
    if len(os.sched_getaffinity(0)) < 4:
        with pytest.raises(Problem, match="RUNNER_CPU_LOW"):
            worker.rpc("preflight", dict(contract=sub["contract"]))
        return
    result = worker.rpc("preflight", dict(contract=sub["contract"]))
    evidence.admission(sub["contract"], result["observed"])
    terminal = _short_result(worker, sub, source)
    assert terminal["execution"] == "SUCCEEDED" and terminal["code"] == 0


@linux
@pytest.mark.parametrize("seconds", [0, 86400])
def test_deploy_and_detached_reconnect(tmp_path, seconds):
    worker = Worker(tmp_path)
    packet = worker.install()
    assert wire.parse(worker.pipe(packet)) == {"refused": "BOOTSTRAP_FAILED"}
    result = worker.rpc("hello", {})
    assert result["node"] == worker.node
    assert result["runner"] == worker.runner
    assert result["limits"]["seconds"] is None
    assert {"optional-deadline", "available-vram"} <= set(result["capabilities"])
    sub = make_sub(worker.target, seconds=seconds)
    result = worker.rpc("preflight", dict(contract=sub["contract"]))
    evidence.admission(sub["contract"], result["observed"])
    answer = worker.submit(sub)
    assert answer["events"][0]["kind"] == "accepted"
    terminal = worker.until(sub, evidence.TERMINAL)
    assert terminal["execution"] == "SUCCEEDED", terminal
    assert terminal["code"] == 0
    assert [v["kind"] for v in terminal["events"]] == [
        "accepted",
        "supervisor",
        "spawn",
        "ready",
        "started",
        "exited",
    ]
    assert terminal["files"][-1]["kind"] == "checkpoint"
    assert terminal["files"][-1]["sha256"] is None
    assert terminal["files"][-1]["bytes"] == 17
    # Raw duplicate RPC returns the original receipt, never a second process.
    assert worker.submit(sub)["events"] == terminal["events"]
    with pytest.raises(Problem, match="CONFLICT"):
        worker.submit(dict(sub, approval=digest("new")))
    response = worker.rpc(
        "read",
        dict(
            ref=wire.reference(sub),
            reads=[read_item(name) for name in ("stdout", "stderr", "metrics.json")],
        ),
    )
    assert [wire.unb64(r["data"], 65536) for r in response["chunks"]] == [
        b"before\nafter\n",
        b"error message\n",
        b'{"loss": 0.25}',
    ]
    with pytest.raises(Problem, match="NOT_ALLOWED"):
        worker.rpc("read", dict(ref=wire.reference(sub), reads=[read_item("epoch.pt")]))
    with pytest.raises(Problem, match="CANCEL_UNVERIFIED"):
        worker.rpc("cancel", dict(ref=wire.reference(sub)))


@linux
@pytest.mark.parametrize("mode", ["cancel", "unlimited-cancel", "deadline"])
def test_signal_only_after_live_child(tmp_path, mode):
    worker = Worker(tmp_path)
    worker.install()
    source = b"import time;print('ready',flush=True);time.sleep(6)"
    cancel = mode != "deadline"
    seconds = {"cancel": 12, "unlimited-cancel": 0, "deadline": 1}[mode]
    sub = make_sub(worker.target, source, seconds=seconds)
    worker.submit(sub, source)
    first = worker.until(sub, {"RUNNING"})
    assert first["reason"] is None
    if cancel:
        requested = worker.rpc("cancel", dict(ref=wire.reference(sub)))
        assert requested["pending"]
    terminal = worker.until(sub, evidence.TERMINAL)
    assert terminal["execution"] == ("CANCELLED" if cancel else "FAILED")
    assert terminal["reason"] == ("cancel_requested" if cancel else "deadline")
    assert terminal["signal"] == "signal_sent"
    assert terminal["code"] == -15


@linux
def test_input_drift_proof_and_untrusted_results(tmp_path):
    worker = Worker(tmp_path)
    worker.install()
    source = b"""import os
from pathlib import Path
path=Path(os.environ['LABMOOR_OUTPUT_DIR'])
(path/'metrics.json').symlink_to('/etc/passwd')
(path/'epoch.pt').mkdir()
print('a'*10000)
"""
    sub = make_sub(worker.target, source)
    sub["contract"]["inputs"]["log_bytes"] = 65
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        worker.submit(sub, source + b"#")
    assert not (tmp_path / worker.target["folder"] / sub["attempt"]).exists()
    term = _short_result(worker, sub, source)
    assert term["execution"] == "SUCCEEDED"
    assert term["files"][0]["bytes"] == 65 and term["files"][0]["truncated"]
    assert all(r["error"] == "UNSAFE" for r in term["files"][2:])
    reads = dict(ref=wire.reference(sub), reads=[read_item("metrics.json")])
    with pytest.raises(Problem, match="OUTPUT_UNAVAILABLE"):
        worker.rpc("read", reads)
    reads["reads"] = [read_item("../output/metrics.json")]
    with pytest.raises(Problem, match="NOT_ALLOWED"):
        worker.rpc("read", reads)
    reads["reads"] = [dict(read_item("stdout"), offset=1)]
    with pytest.raises(Problem, match="OUTPUT_CHANGED"):
        worker.rpc("read", reads)
    # Replacing a sealed file on disk cannot change a verified result.
    path = tmp_path / worker.target["folder"] / sub["attempt"] / "stdout"
    path.write_bytes(b"x" * 65)
    reads["reads"] = [read_item("stdout")]
    with pytest.raises(Problem, match="OUTPUT_CHANGED"):
        worker.rpc("read", reads)


@linux
def test_bulk_and_log_resume(tmp_path):
    worker = Worker(tmp_path)
    worker.install()
    source = b"import sys;sys.stdout.buffer.write(b'X'*680000)\n#" + b"a" * 1200000
    sub = make_sub(worker.target, source)
    term = _short_result(worker, sub, source)
    assert term["execution"] == "SUCCEEDED"
    ref = wire.reference(sub)
    first = worker.rpc("read", dict(ref=ref, reads=[read_item("stdout")]))["chunks"][0]
    assert first["length"] == wire.CHUNK
    next_read = dict(
        name="stdout", identity=first["identity"], offset=wire.CHUNK, prior=first["sha256"]
    )
    reply = worker.rpc("read", dict(ref=ref, reads=[next_read]))
    assert wire.unb64(reply["chunks"][0]["data"], wire.CHUNK) == b"X" * (680000 - wire.CHUNK)


@linux
def test_install_tamper_and_scope(tmp_path):
    worker = Worker(tmp_path)
    assert wire.parse(worker.pipe(deployment.header("install", worker.target, None) + b"bad")) == {
        "refused": "RUNNER_CHANGED"
    }
    assert not (tmp_path / worker.target["folder"]).exists()
    worker.install()
    with pytest.raises(Problem, match="DEPLOYMENT_CHANGED"):
        original = worker.proof
        worker.proof = dict(original, bytes=1)
        worker.rpc("hello", {})
    worker.proof = original
    path = tmp_path / worker.target["folder"] / ("runner-" + worker.runner + ".pyz")
    path.write_bytes(b"changed")
    with pytest.raises(Problem, match="RUNNER_CHANGED"):
        worker.rpc("hello", {})


@linux
def test_no_execution_after_expiry(tmp_path):
    worker = Worker(tmp_path)
    worker.install()
    sub = make_sub(worker.target)
    with pytest.raises(Problem, match="APPROVAL_EXPIRED"):
        worker.submit(dict(sub, expires=(state.now() - timedelta(seconds=1)).isoformat()))
    assert not (tmp_path / worker.target["folder"] / sub["attempt"]).exists()
