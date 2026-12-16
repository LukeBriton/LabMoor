"""T1. Run the exact isolated zipapp via a local POSIX shell, never SSH."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from labmoor import inventory, operation, transport
from labmoor.execution import bundle, codec, controller, ledger, runtime
from labmoor.private import Problem


@unittest.skipUnless(sys.platform == "linux", "Linux detached process integration")
class LinuxRunner(unittest.TestCase):
    def setUp(self):
        if not os.getuid():
            self.skipTest("ordinary user required")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / runtime.ROOT
        command, data = bundle.installation()
        self.install_env = dict(HOME=str(self.home), LC_ALL="C.UTF-8")
        install = subprocess.run(
            ["/bin/sh", "-c", command],
            input=data,
            env=self.install_env,
            capture_output=True,
            timeout=8,
            check=True,
        )
        self.digest = bundle.build()["runner"]
        self.assertEqual(install.stdout.decode().strip(), self.digest)
        self.archive = self.root / (self.digest + ".pyz")
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        self.script = self.home / "例 子.py"
        self.source = self.home / "job.toml"
        key = self.home / "key"
        trust = self.home / "trust"
        key.touch()
        trust.write_bytes(b"synthetic")
        h = inventory.Host(
            "lab", "lab", "lab", "host.invalid", 22, "demo", str(key), str(trust), "native"
        )
        inventory.save(self.home, h, h.profile)
        self.exe = Path("/usr/bin/python3").resolve()
        self.secret = "synthetic-not-for-child"
        self.enterContext(patch.object(operation, "confirm"))
        self.enterContext(patch.object(transport, "bounded", self.local))

    def local(self, argv, payload, **kwargs):
        self.assertEqual(argv[-1], bundle.command(self.digest))
        proc = subprocess.run(
            ["/bin/sh", "-c", argv[-1]],
            input=payload,
            capture_output=True,
            timeout=8,
            env=dict(HOME=str(self.home), LC_ALL="C.UTF-8", TEST_CREDENTIAL=self.secret),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[:250])
        self.assertEqual(proc.stderr, b"")
        return proc.stdout

    def make_plan(self, program, limit=1024, seconds=6):
        self.script.write_text(program, encoding="utf8")
        self.script.chmod(0o600)
        self.source.write_text(
            f"""
host="lab"
uid={os.getuid()}
executable="{self.exe}"
executable_sha256="{hashlib.sha256(self.exe.read_bytes()).hexdigest()}"
entry="{self.script}"
entry_sha256="{hashlib.sha256(self.script.read_bytes()).hexdigest()}"
cwd="{self.home}"
argv=["; echo 不执行", "--help", "$(exit 3)", "a b"]
env={{OMP_NUM_THREADS="1"}}
seconds={seconds}
output_bytes={limit}
grace_seconds=1
escalate=true
""",
            encoding="utf8",
        )
        plan = controller.plan(self.home, self.source)
        return plan["plan"], plan["plan_digest"]

    def launch(self, *args, **kwargs):
        p, digest = self.make_plan(*args, **kwargs)
        result, status = controller.apply(self.home, p["plan_id"], digest)
        self.assertEqual(status, 0, result)
        return result["run"]["run_id"]

    def wait_for(self, run, expected):
        end = time.monotonic() + 10
        while True:
            result, status = controller.query(self.home, run, "reconcile")
            self.assertEqual(status, 0, result)
            row = result["run"]
            if row["execution"] == expected:
                return row
            if time.monotonic() >= end or row["execution"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
                self.fail((expected, row))
            time.sleep(0.05)

    def cleaned(self, row):
        end = time.monotonic() + 3
        for key in ("child", "supervisor"):
            while runtime.matches(row[key]) and time.monotonic() < end:
                time.sleep(0.05)
            self.assertFalse(runtime.matches(row[key]))

    def test_disconnect_reconnect_output_and_isolation(self):
        run = self.launch("""import os,sys,time
assert "TEST_CREDENTIAL" not in os.environ and "LABMOOR_CLAIM" not in os.environ
assert os.environ["OMP_NUM_THREADS"]=="1"
assert sys.stdin.read()==""
print(" ".join(sys.argv[1:]))
time.sleep(1)
print("complete",file=sys.stderr)
""")
        self.wait_for(run, "RUNNING")
        row = self.wait_for(run, "SUCCEEDED")
        self.cleaned(row)
        self.assertEqual(row["exit_code"], 0)
        for stream, expected in (
            ("stdout", "; echo 不执行 --help $(exit 3) a b\n"),
            ("stderr", "complete\n"),
        ):
            result, status = controller.query(self.home, run, "logs", stream=stream)
            self.assertEqual(status, 0, result)
            self.assertEqual(base64.b64decode(result["log"]["base64"]), expected.encode())
        self.assertFalse(row["logs_synced"])
        with self.assertRaisesRegex(Problem, "RECONCILE_FIRST"):
            controller.query(self.home, run, "cancel")

    def test_nonzero_and_bounded_output(self):
        run = self.launch("print('x'*200000)\nraise SystemExit(7)", limit=64)
        row = self.wait_for(run, "FAILED")
        self.cleaned(row)
        self.assertTrue(row["output"]["stdout_truncated"])
        self.assertEqual(row["exit_code"], 7)
        self.assertEqual((self.root / row["attempt_id"] / "stdout").stat().st_size, 64)

    def test_installer_does_not_replace_or_trust_drift(self):
        command, data = bundle.installation()
        for payload in (data, data + b"x", b"x" * 262145):
            result = subprocess.run(
                ["/bin/sh", "-c", command],
                input=payload,
                env=self.install_env,
                capture_output=True,
                timeout=8,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(self.archive.read_bytes(), data)
        self.archive.write_bytes(b"invalid")
        result = subprocess.run(
            ["/bin/sh", "-c", bundle.command(self.digest)],
            input=b"",
            env=self.install_env,
            capture_output=True,
            timeout=8,
        )
        self.assertEqual(result.returncode, 4)
        self.assertEqual(self.archive.read_bytes(), b"invalid")

    def test_verified_cancel(self):
        run = self.launch("import time\ntime.sleep(5)")
        self.wait_for(run, "RUNNING")
        result, status = controller.query(self.home, run, "cancel")
        self.assertEqual(status, 0, result)
        self.assertEqual(result["run"]["control"], "CANCEL_REQUESTED")
        row = self.wait_for(run, "CANCELLED")
        self.assertEqual(row["exit_code"], -15)
        self.cleaned(row)

    def test_lost_ack_new_controller_process(self):
        plan, digest = self.make_plan("print('once')")

        def lose_ack(argv, payload, **options):
            data = self.local(argv, payload, **options)
            if codec.parse(payload)["operation"] == "submit":
                raise Problem("SSH_TIMEOUT", 4)
            return data

        with patch.object(transport, "bounded", lose_ack):
            result, status = controller.apply(self.home, plan["plan_id"], digest)
        self.assertEqual(status, 4)
        original = result["run"]
        self.assertEqual(original["execution"], "UNKNOWN")
        recovered = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "labmoor",
                "--home",
                str(self.home),
                "apply",
                plan["plan_id"],
                "--confirm",
                digest,
                "--json",
            ],
            capture_output=True,
            check=True,
            timeout=8,
            env={
                "PYTHONPATH": str(Path(inventory.__file__).resolve().parents[1]),
                "LC_ALL": "C.UTF-8",
            },
        )
        cached = json.loads(recovered.stdout)
        self.assertTrue(cached["repeated"])
        self.assertEqual(cached["run"]["attempt_id"], original["attempt_id"])
        row = self.wait_for(original["run_id"], "SUCCEEDED")
        self.assertEqual(len([e for e in row["events"] if e["kind"] == "started"]), 1)
        self.cleaned(row)

    def test_cancel_can_finish_with_normal_exit(self):
        run = self.launch(
            "import signal,sys,time\n"
            "signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))\n"
            "print('ready')\ntime.sleep(5)"
        )
        self.wait_for(run, "RUNNING")
        ready, status = controller.query(self.home, run, "logs")
        self.assertEqual(status, 0)
        self.assertEqual(base64.b64decode(ready["log"]["base64"]), b"ready\n")
        self.assertEqual(controller.query(self.home, run, "cancel")[1], 0)
        row = self.wait_for(run, "SUCCEEDED")
        self.assertEqual(row["control"], "CANCEL_REQUESTED")
        self.assertIn("signal_sent", [e["kind"] for e in row["events"]])
        self.cleaned(row)

    def test_deadline_escalation(self):
        run = self.launch(
            "import signal,time\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\ntime.sleep(6)",
            seconds=1,
        )
        row = self.wait_for(run, "FAILED")
        self.assertEqual(row["exit_code"], -9)
        self.assertEqual(row["control"], "NONE")
        self.cleaned(row)

    def test_concurrent_duplicate_and_conflict(self):
        p, digest = self.make_plan("with open('starts','a') as out: out.write('1')")
        run, _ = ledger.consume(self.home, p, digest)
        sub, _ = ledger.read_run(self.home, run)
        host = controller.target(self.home, "lab")

        def submit(_):
            try:
                return controller._exchange(
                    self.home, host, sub["binding"], self.digest, "submit", sub
                )
            except Problem as exc:
                self.assertEqual(exc.code, "MISSING_RECEIPT")

        with ThreadPoolExecutor(4) as pool:
            self.assertTrue(any(list(pool.map(submit, range(4)))))
        row = self.wait_for(run, "SUCCEEDED")
        self.cleaned(row)
        self.assertEqual(submit(0)["events"], row["events"])
        sub["spec"]["env"] = {}
        sub["input_digest"] = codec.input_digest(sub["spec"])
        sub.pop("submission_digest")
        sub["submission_digest"] = codec.fingerprint("submission", sub)
        with self.assertRaisesRegex(Problem, "CONFLICT"):
            controller._exchange(self.home, host, sub["binding"], self.digest, "submit", sub)
        self.assertEqual((self.home / "starts").read_text(), "1")

    def test_entry_drift_and_symlink(self):
        p, digest = self.make_plan("raise SystemExit(11)")
        self.script.write_text("raise SystemExit(12)")
        result, status = controller.apply(self.home, p["plan_id"], digest)
        self.assertEqual(status, 5)
        self.assertEqual(result["error"]["code"], "INPUT_CHANGED")
        self.assertFalse((self.root / result["run"]["attempt_id"]).exists())
        self.script.rename(self.home / "other")
        self.script.symlink_to(self.home / "other")
        p, digest = self.make_plan("raise SystemExit(11)")
        result, status = controller.apply(self.home, p["plan_id"], digest)
        self.assertEqual(status, 5)
        self.assertEqual(result["error"]["code"], "INPUT_CHANGED")
