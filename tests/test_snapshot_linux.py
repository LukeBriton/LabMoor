"""T1, isolated v2 archive, real Linux children, local stdin/stdout instead of SSH."""

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

from test_snapshot import EXAMPLES, Fixture

from labmoor.execution import bundle, controller, ledger
from labmoor.private import Problem
from labmoor.snapshot import policy, results, source, wire

# Every CLI invocation below gets a new interpreter. No socket or SSH server.
SCRIPT = """
import os, subprocess, sys
from labmoor import cli, operation, transport
from labmoor.execution import bundle
def local(argv, payload, **kw):
    assert argv[-1] == bundle.command(bundle.build(snapshot=True)["runner"])
    p = subprocess.run(["/bin/sh","-c",argv[-1]],input=payload,capture_output=True,
                       timeout=8,check=True,env=dict(HOME=sys.argv[1],LC_ALL="C.UTF-8"))
    assert not p.stderr
    return p.stdout
transport.bounded = local
operation.confirm = lambda *_: None
raise SystemExit(cli.main(sys.argv[2:]))
"""


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0, "ordinary Linux user required")
class Workflow(Fixture):
    def setUp(self):
        super().setUp()
        install, archive = bundle.installation(snapshot=True)
        self.digest_runner = policy.hash_bytes(archive)
        self.env = dict(HOME=str(self.remote), LC_ALL="C.UTF-8")
        response = self.shell(install, archive)
        self.assertEqual(response.decode().strip(), self.digest_runner)
        self.ops = []
        self.network.side_effect = self.local

    def shell(self, command, payload):
        proc = subprocess.run(
            ["/bin/sh", "-c", command], input=payload, capture_output=True, timeout=8, env=self.env
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[:250])
        self.assertFalse(proc.stderr)
        return proc.stdout

    def local(self, argv, payload, **kwargs):
        self.assertEqual(argv[-1], bundle.command(self.digest_runner))
        self.ops.append(wire.parse(payload)["operation"])
        self.assertLessEqual(len(payload), 65536)
        return self.shell(argv[-1], payload)

    def fresh(self, *args):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                SCRIPT,
                str(self.remote),
                "--home",
                str(self.home),
                *args,
                "--json",
            ],
            timeout=15,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, (proc.stderr[:500], proc.stdout[-500:]))
        return json.loads(proc.stdout)

    def wait(self):
        end = time.monotonic() + 12
        while True:
            data, rc = controller.query(self.home, self.run, "reconcile")
            self.assertEqual(rc, 0, data.get("error"))
            row = data["run"]
            if row["execution"] == "SUCCEEDED":
                self.assertIsNotNone(row["verified"])
                return row
            if row["execution"] == "FAILED" or time.monotonic() >= end:
                path = self.root / self.attempt / "stderr"
                self.fail(
                    (
                        row["execution"],
                        row.get("reason"),
                        path.read_bytes()[:500] if path.is_file() else "missing",
                    )
                )

    def test_qualification_pair(self):
        # Each fresh CLI starts an interpreter. Leave room for the first sync to see a
        # strict prefix even when the last line precedes the process exit by one second.
        self.rehearse(10, 1)

    def test_long_unicode_proof_survives_reconciliation(self):
        self.remote = self.remote.joinpath(*["\U0001f680" * 60] * 6)
        self.remote.mkdir(parents=True, mode=0o700)
        self.env["HOME"] = str(self.remote)
        self.root = self.remote / self.root.name
        self.shell(*bundle.installation(snapshot=True))
        self.declaration()
        self.preview()
        self.assertEqual(self.apply()[1], 0)
        row = self.wait()
        proof = self.root / self.attempt / "verified.json"
        self.assertGreater(proof.stat().st_size, 4096)
        self.assertEqual(json.loads(proof.read_bytes()), row["verified"])
        self.assertTrue(self.fresh("sync", self.run, "--blocks", "1")["run"]["logs_synced"])

    def rehearse(self, a, b):
        """Use 420,10 for the full local rehearsal, shorter waits in routine CI."""
        original = controller.plan(self.home, EXAMPLES / "existing-run.toml")
        old, _ = ledger.consume(self.home, original["plan"], original["plan_digest"])
        history = ledger.read_run(self.home, old)
        sample = EXAMPLES / "snapshot-project"
        source = b"".join(
            (sample / k).read_bytes() for k in ("helper.py", "main.py", "message.txt")
        )
        snapshot = "e51e41326cfa9c0500aba9f4979f6a12a0558ca7196dde63a448b81ca1bab4be"
        self.assertEqual(len(source), 532)
        message = (sample / "message.txt").read_bytes()
        (self.repo / "message.txt").write_bytes(message)
        helper = self.repo / "helper.py"
        helper.write_bytes(b"# index version\n")
        self.git("add", "helper.py", "main.py")
        template = self.job.read_text("utf8").replace(
            "output_bytes = 65536", "output_bytes = 16384"
        )
        runs = []
        for first, steps, deadline in ((True, a, 540), (False, b, 30)):
            helper.write_bytes((sample / "helper.py").read_bytes())
            self.job.write_text(
                template.replace('argv = ["1"]', f'argv = ["{steps}"]').replace(
                    "seconds = 30", f"seconds = {deadline}"
                ),
                encoding="utf8",
            )
            preview = self.fresh("plan", "--snapshot", str(self.job))
            p = preview["plan"]
            self.assertEqual(p["descriptor"]["snapshot"], snapshot)
            self.assertEqual(p["connections"], 3)
            self.assertEqual(p["provenance"]["untracked"], ["message.txt"])
            self.assertEqual(p["spec"]["argv"], [str(steps)])
            args = ("apply", p["plan_id"], "--confirm", preview["plan_digest"])
            run = self.fresh(*args)["run"]["run_id"]
            self.assertEqual((self.home / "snapshots" / snapshot).read_bytes(), source)
            self.assertEqual((self.root / ("source-" + snapshot)).read_bytes(), source)
            self.assertTrue(self.fresh(*args)["repeated"])
            if first:
                time.sleep(0.4)
                live = self.fresh("reconcile", run)["run"]
                self.assertEqual(live["execution"], "RUNNING")
                self.assertEqual(live["verified"]["snapshot"], snapshot)
                partial = self.fresh("sync", run, "--blocks", "1")["run"]
                self.assertFalse(partial["logs_synced"])
                cursor = partial["streams"]["stdout"]["offset"]
                self.assertGreater(cursor, 0)
                helper.write_bytes(b"raise SystemExit(77)\n")
                (self.repo / "message.txt").write_bytes(b"later edit")
            time.sleep(steps + 0.7)
            recovered = self.fresh("runs", "list")["runs"][0]
            self.assertEqual(recovered["run_id"], run)
            row = self.fresh("reconcile", run)["run"]
            self.assertEqual(row["execution"], "SUCCEEDED")
            self.assertEqual(
                [e["kind"] for e in row["events"]], ["accepted", "supervisor", "started", "exited"]
            )
            proof = row["verified"]
            self.assertEqual(proof["snapshot"], snapshot)
            self.assertEqual(proof["executable_sha256"], p["spec"]["executable_sha256"])
            self.assertEqual(proof["entry"], "main.py")
            self.assertEqual(proof["cwd"], p["spec"]["cwd"])
            logs = self.fresh("sync", run, "--blocks", "1")["run"]
            self.assertTrue(logs["logs_synced"])
            stdout = b"".join(str(i).encode() + b" " + message for i in range(steps))
            if first:
                self.assertLess(cursor, len(stdout))
                (self.repo / "message.txt").write_bytes(message)
            for k, raw in (("stdout", stdout), ("stderr", b"finished\n")):
                stream = logs["streams"][k]
                self.assertEqual(stream["end"], len(raw))
                self.assertEqual(stream["sha256"], policy.hash_bytes(raw))
                self.assertEqual(Path(stream["path"]).read_bytes(), raw)
                self.assertLessEqual(len(raw), 16384)
            item = self.fresh("artifacts", run)["run"]["artifacts"]["report.txt"]
            self.assertEqual(Path(item["path"]).read_bytes(), message)
            self.assertEqual(item["sha256"], policy.hash_bytes(message))
            self.assertEqual(self.fresh("summary", run)["run"]["artifacts"]["report.txt"], item)
            runs.append((run, proof, item))
            if a == 420:
                print(
                    "steps",
                    steps,
                    "partial",
                    cursor if first else None,
                    "stdout",
                    len(stdout),
                    policy.hash_bytes(stdout),
                    "artifact",
                    item["sha256"],
                    flush=True,
                )
        for key in ("attempt_id", "work", "out", "cwd"):
            self.assertNotEqual(runs[0][1][key], runs[1][1][key])
        self.assertNotEqual(runs[0][2]["path"], runs[1][2]["path"])
        for run, proof, item in runs:
            self.assertEqual((Path(proof["cwd"]) / "out/report.txt").read_bytes(), message)
            self.assertEqual(self.fresh("summary", run)["run"]["artifacts"]["report.txt"], item)
        self.assertEqual(ledger.read_run(self.home, old), history)

    def test_cli_restart_and_two_private_work_copies(self):
        initial = self.entry.read_bytes()
        p = self.fresh("plan", "--snapshot", str(self.job))
        run = p["plan"]["run_id"]
        plan = p["plan"]["plan_id"]
        args = ("apply", plan, "--confirm", p["plan_digest"])
        self.assertEqual(self.fresh(*args)["run"]["run_id"], run)
        self.entry.write_bytes(b"raise SystemExit(1)")
        (self.repo / "message.txt").write_bytes(b"edited")
        self.assertTrue(self.fresh(*args)["repeated"])
        self.assertEqual(self.fresh("runs", "list")["runs"][0]["run_id"], run)
        time.sleep(1.1)
        row = self.fresh("reconcile", run)["run"]
        self.assertEqual(row["execution"], "SUCCEEDED")
        self.assertEqual(sum(e["kind"] == "started" for e in row["events"]), 1)
        self.assertEqual(row["verified"]["snapshot"], p["plan"]["descriptor"]["snapshot"])
        work = Path(row["verified"]["cwd"])
        self.assertEqual((work / "main.py").read_bytes(), initial)
        self.assertEqual((work / "out/report.txt").read_bytes(), "水\n".encode())
        logs = self.fresh("sync", run, "--blocks", "1")["run"]
        self.assertTrue(logs["logs_synced"])
        for name, want in (("stdout", "0 水\n"), ("stderr", "finished\n")):
            self.assertEqual(Path(logs["streams"][name]["path"]).read_bytes(), want.encode())
        self.assertTrue(self.fresh("sync", run)["run"]["logs_synced"])
        result = self.fresh("artifacts", run)["run"]["artifacts"]["report.txt"]
        self.assertEqual(Path(result["path"]).read_bytes(), "水\n".encode())
        self.assertEqual(self.fresh("summary", run)["run"]["artifacts"]["report.txt"], result)
        self.entry.write_bytes(initial)
        (self.repo / "message.txt").write_bytes("水\r\n".encode())
        (work / "helper.py").write_bytes(b"changed")
        self.preview()
        self.assertEqual(self.d["snapshot"], row["verified"]["snapshot"])
        self.assertEqual(self.apply()[1], 0)
        second = self.wait()
        other = Path(second["verified"]["cwd"])
        self.assertNotEqual(work, other)
        self.assertFalse((work / "main.py").samefile(other / "main.py"))
        self.assertNotEqual((work / "helper.py").read_bytes(), (other / "helper.py").read_bytes())
        self.assertEqual(self.ops.count("submit"), 1)

    def test_lost_ack_incremental_recovery(self):
        self.entry.write_bytes(
            b"import sys,time\nprint('x'*16383+'\\u6c34')\n"
            b"print('err',file=sys.stderr)\ntime.sleep(2)\nprint('done')\n" + b"#" * 18000
        )
        self.preview()

        def lose(argv, payload, **kw):
            data = self.local(argv, payload)
            if self.ops[-1] == "submit":
                raise Problem("SSH_TIMEOUT", 4)
            return data

        self.network.side_effect = lose
        self.assertEqual(self.apply()[1], 4)
        self.assertTrue(self.apply()[0]["repeated"])
        self.network.side_effect = self.local
        self.assertEqual(self.ops, ["hello", "put", "put", "submit"])
        self.assertEqual(len(self.ops), self.plan["connections"])
        time.sleep(0.2)
        self.command("reconcile", self.run)
        row = self.command("sync", self.run, "--blocks", "1")["run"]
        self.assertFalse(row["logs_synced"])
        self.assertEqual(row["streams"]["stdout"]["offset"], 16384)
        self.wait()
        row = self.fresh("sync", self.run)["run"]
        self.assertTrue(row["logs_synced"])
        self.assertEqual(
            Path(row["streams"]["stdout"]["path"]).read_bytes(),
            b"x" * 16383 + "水\ndone\n".encode(),
        )
        remote = self.root / self.attempt / "stdout"
        remote.write_bytes(b"cut")
        self.assertEqual(results.synchronize(self.home, self.run, "sync")[1], 5)
        self.assertFalse(ledger.view(self.home, self.run)["logs_synced"])
        remote.rename(remote.with_name("old"))
        remote.write_bytes(b"x" * 16383 + "水\ndone\n".encode())
        remote.chmod(0o600)
        data, rc = results.synchronize(self.home, self.run, "sync")
        self.assertEqual(rc, 5)
        self.assertEqual(data["error"]["code"], "CONFLICT")
        self.assertEqual(data["run"]["execution"], "SUCCEEDED")

    def test_artifact_policy_and_mutation(self):
        self.preview()
        self.assertEqual(self.apply()[1], 0)
        row = self.wait()
        path = Path(row["verified"]["cwd"]) / "out/report.txt"
        sub, _ = ledger.read_run(self.home, self.run)

        def pull(name):
            return controller._exchange(
                self.home,
                controller.target(self.home, "demo"),
                sub["binding"],
                sub["runner"],
                "pull",
                results.request(sub, "artifact", name, 0),
                snapshot=True,
            )

        for name in ("../main.py", "not.txt", "/etc/passwd"):
            with self.assertRaisesRegex(Problem, "ARTIFACT_DENIED"):
                pull(name)
        path.write_bytes(b"x" * 4097)
        with self.assertRaisesRegex(Problem, "ARTIFACT_LIMIT"):
            pull(path.name)
        path.unlink()
        path.symlink_to(self.entry)
        with self.assertRaises(Problem):
            pull(path.name)
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises(Problem):
            pull(path.name)
        path.unlink()
        path.write_bytes(b"abc")
        path.chmod(0o600)
        self.command("artifacts", self.run)
        path.write_bytes(b"xyz")
        result, rc = results.synchronize(self.home, self.run, "artifacts")
        self.assertEqual(rc, 5)
        self.assertEqual(result["error"]["code"], "ARTIFACT_CHANGED")
        self.assertEqual(
            (results.location(self.home, sub) / "artifacts/report.txt").read_bytes(), b"abc"
        )

    def test_interrupted_corrupt_and_conflicting_upload(self):
        self.entry.write_bytes(b"#" * 20000)
        self.preview()
        ledger.consume(self.home, self.plan, self.digest)
        sub, _ = ledger.read_run(self.home, self.run)
        host = controller.target(self.home, "demo")

        def rpc(op, p):
            return controller._exchange(
                self.home, host, sub["binding"], sub["runner"], op, p, snapshot=True
            )

        raw = source.select(self.repo, ["main.py", "helper.py"], ["message.txt"])[1]

        def put(offset, data):
            return rpc(
                "put", dict(submission=sub, descriptor=self.d, block=wire.block(offset, data))
            )

        published = self.root / ("source-" + self.d["snapshot"])
        self.assertFalse(put(0, raw[:16384])["ready"])
        self.assertFalse(published.exists())
        with self.assertRaises(Problem):
            rpc("submit", sub)
        with self.assertRaisesRegex(Problem, "INPUT_CHANGED"):
            put(16384, b"x" * len(raw[16384:]))
        self.assertFalse(published.exists())
        self.assertFalse((self.root / self.attempt).exists())
        published.write_bytes(b"wrong")
        published.chmod(0o600)
        self.preview()
        self.assertEqual(self.apply()[1], 5)
        self.assertEqual(published.read_bytes(), b"wrong")
        self.assertFalse((self.root / self.attempt).exists())

    def test_modified_work_never_launches(self):
        self.preview()
        work = Path(self.plan["spec"]["cwd"])

        def drift(argv, payload, **kw):
            if wire.parse(payload)["operation"] == "submit":
                (work / "extra.py").touch()
            return self.local(argv, payload)

        self.network.side_effect = drift
        result, rc = self.apply()
        self.assertEqual(rc, 5)
        self.assertEqual(result["error"]["code"], "INPUT_CHANGED")
        self.assertFalse((self.root / self.attempt).exists())
        self.assertTrue(self.apply()[0]["repeated"])

    def test_unsafe_source_and_replaced_trust(self):
        (self.repo / "escape").symlink_to(self.home)
        with self.assertRaises(Problem):
            source.select(self.repo, [], ["escape/test.py"])
        self.entry.unlink()
        os.mkfifo(self.entry)
        with self.assertRaises(Problem):
            self.preview()
        self.entry.unlink()
        self.entry.write_bytes(b"pass")
        self.preview()
        self.key.write_bytes(b"new")
        with self.assertRaisesRegex(Problem, "PREVIEW_CHANGED"):
            self.apply()
        self.network.assert_not_called()
