"""T0/T2 fixture transport, and a T1 local v2 pipe with no SSH client."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from labmoor import operation, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger
from labmoor.private import Problem, encode
from labmoor.scheduling import dispatch, queue, store
from labmoor.snapshot import policy, results, wire

BOOT = "ec1533cd-c11b-44a3-93d6-88b3756a710a"
RULE = dict(paths=["result.txt"], count=1, file_bytes=4096, total_bytes=4096)


class Peer:
    """Return valid v2 frames. Never run the supplied bytes."""

    def __init__(self, case):
        self.case = case
        self.ops = []
        self.boot = BOOT
        self.exit = 0
        self.lose = False
        self.after_put = lambda: None
        self.before_submit = lambda: None

    def frame(self, raw):
        msg = wire.parse(raw)
        op = msg["operation"]
        self.ops.append(op)
        view = queue.show(self.case.home, self.case.run)
        if op in ("put", "submit"):
            phase = "PREPARING" if op == "put" else "IN_FLIGHT"
            self.case.assertEqual(view["phase"], phase)
        sent, state = ledger.read_run(self.case.home, self.case.run)
        self.case.assertTrue(state["local_fixture"])
        body = msg["payload"]
        if op == "hello":
            answer = dict(
                boot=self.boot,
                uid=sent["spec"]["uid"],
                runner=sent["runner"],
                version=policy.VERSION,
            )
        elif op == "put":
            self.case.assertEqual(body["submission"], sent)
            d = body["descriptor"]
            end = body["block"]["length"] + body["block"]["offset"]
            answer = dict(
                **codec.reference(sent),
                snapshot=d["snapshot"],
                end=end,
                ready=end == d["manifest"]["bytes"],
                boot=self.boot,
            )
            self.after_put()
        elif op == "submit":
            self.before_submit()
            self.case.assertEqual(body, sent)
            answer = self.receipt(sent, state["workflow"])
            self.answer = answer
            if self.lose:
                raise TimeoutError
        elif op == "reconcile":
            self.case.assertEqual(body, codec.reference(sent))
            answer = self.answer
        else:
            raise AssertionError(op)
        return wire.frame(msg["request_id"], op, answer, reply=True)

    def receipt(self, sub, d):
        events = []

        def add(kind, **kw):
            events.append(evidence.event(sub, events, kind, **kw))

        spec = sub["spec"]
        add(
            "accepted",
            boot=self.boot,
            uid=spec["uid"],
            entry_sha256=spec["entry_sha256"],
            executable_sha256=spec["executable_sha256"],
        )
        add("supervisor", uid=spec["uid"], pid=30, start=100)
        add("started", uid=spec["uid"], pid=31, start=105)
        if self.exit is not None:
            add(
                "exited",
                code=self.exit,
                stdout_bytes=0,
                stderr_bytes=0,
                stdout_truncated=False,
                stderr_truncated=False,
            )
        proof = dict(
            **codec.reference(sub),
            snapshot=d["snapshot"],
            entry=d["entry"],
            input_digest=sub["input_digest"],
            cwd=spec["cwd"],
            at=codec.now(),
            executable_sha256=spec["executable_sha256"],
            work="1" * 64,
            out="2" * 64,
            stdout="3" * 64,
            stderr="4" * 64,
        )
        return dict(
            events=events,
            live=self.exit is None,
            cancel_pending=False,
            boot=self.boot,
            verified=proof,
        )


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "home"
        self.source = self.base / "source"
        self.source.mkdir()
        self.entry = self.source / "main.py"
        self.entry.write_text(
            "from pathlib import Path\nimport sys\n"
            "Path('out/result.txt').write_text('approved '+sys.argv[1])\n",
            encoding="utf8",
        )
        for args in [["init", "-q"], ["add", "main.py"]]:
            subprocess.run(
                ["git", *args], cwd=self.source, check=True, timeout=10, capture_output=True
            )
        self.path = self.base / "queue.toml"
        self.path.write_text(
            """project="source"
tracked=["main.py"]
untracked=[]
entry="main.py"
hosts=["demo","other"]
argv=["a;b"]
cpu=1
memory_mib=100
gpu_count=0
min_free_mib=0
max_attempts=2
max_age_seconds=120
""",
            encoding="utf8",
        )
        self.obs = self.base / "nodes.json"
        self.stamp = codec.now()
        self.node()
        self.confirm = self.enterContext(patch.object(operation, "confirm"))
        self.enterContext(patch.object(transport, "bounded", side_effect=AssertionError("no SSH")))
        self.peer = Peer(self)
        self.fixture = dispatch.Fixture(
            "demo", "a" * 64, "/home/demo", 1001, "/usr/bin/python3.12", "b" * 64, self.peer.frame
        )

    def node(self, **changes):
        node = dict(
            host="demo",
            profile="a" * 64,
            observed_at=self.stamp,
            trusted=True,
            authorized=True,
            isolated=False,
            reachable=True,
            cpu=1,
            memory_mib=4096,
        )
        node.update(changes)
        self.obs.write_bytes(encode(dict(version=1, source="synthetic", nodes=[node])))

    def start(self):
        body = queue.preview(self.home, self.path, self.obs)
        self.plan = body["plan"]
        self.key = body["plan_digest"]
        self.run = queue.enqueue(self.home, self.plan["plan_id"], self.key)["run_id"]
        self.reserve(1)

    def reserve(self, number):
        item = queue.reserve(self.home, self.run, number, self.key)
        self.attempt = item["attempts"][-1]["attempt_id"]

    def prepare(self):
        self.review = dispatch.prepare(self.home, self.run, self.attempt, self.fixture, RULE)
        self.digest = self.review["plan_digest"]

    def apply(self):
        return dispatch.apply(self.home, self.run, self.attempt, self.digest, self.fixture)

    def recover(self):
        return dispatch.reconcile(self.home, self.run, self.attempt, self.fixture)

    def show(self):
        return queue.show(self.home, self.run)


class Boundaries(Base):
    def setUp(self):
        super().setUp()
        self.start()
        self.prepare()

    def test_distinct_approval_and_target(self):
        with self.assertRaisesRegex(Problem, "APPROVAL_MISMATCH"):
            dispatch.apply(self.home, self.run, self.attempt, self.key, self.fixture)
        for changed in [
            replace(self.fixture, host="other"),
            replace(self.fixture, uid=1002),
            replace(self.fixture, executable_sha256="c" * 64),
        ]:
            with self.assertRaises(Problem):
                dispatch.apply(self.home, self.run, self.attempt, self.digest, changed)
        self.confirm.side_effect = Problem("OPERATION_DECLINED", 3)
        with self.assertRaises(Problem):
            self.apply()
        self.assertEqual(self.peer.ops, [])
        self.assertFalse(ledger.runs(self.home))

    def test_rollback_before_intent(self):
        with (
            patch.object(dispatch, "persist", side_effect=OSError("crash")),
            self.assertRaises(OSError),
        ):
            self.apply()
        self.assertFalse(self.peer.ops)
        self.assertFalse(ledger.runs(self.home))
        self.assertEqual(self.show()["phase"], "RESERVED")
        self.assertEqual(self.apply()["phase"], "SUCCEEDED")

    def test_crash_after_intent_before_transport(self):
        with patch.object(dispatch, "_send", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.apply()
        self.assertEqual(self.apply()["phase"], "PREPARING")
        self.assertEqual(self.peer.ops, [])
        self.assertEqual(ledger.view(self.home, self.run)["execution"], "UNKNOWN")
        with self.assertRaises(Problem):
            queue.manage(self.home, self.run, "release", self.attempt)
        item = dispatch.abort_unsent(self.home, self.run, self.attempt)
        self.assertEqual(item["phase"], "QUEUED")
        self.assertEqual(item["attempts_used"], 1)
        self.assertEqual(ledger.view(self.home, self.run)["execution"], "NOT_SENT")

    def test_abort_fences_late_sender(self):
        self.peer.after_put = lambda: dispatch.abort_unsent(self.home, self.run, self.attempt)
        with self.assertRaises(Problem):
            self.apply()
        self.assertNotIn("submit", self.peer.ops)
        self.assertEqual(self.show()["phase"], "QUEUED")

    def test_ambiguous_after_submit_fence(self):
        self.peer.before_submit = lambda: (_ for _ in ()).throw(SystemExit())
        with self.assertRaises(SystemExit):
            self.apply()
        self.assertEqual(self.apply()["phase"], "IN_FLIGHT")
        with self.assertRaises(Problem):
            dispatch.abort_unsent(self.home, self.run, self.attempt)
        with self.assertRaises(Problem):
            self.reserve(2)
        self.assertEqual(self.peer.ops.count("submit"), 1)

    def test_lost_ack_replay_and_recovery(self):
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        self.assertEqual(self.apply()["phase"], "IN_FLIGHT")
        self.node(profile="d" * 64)
        with store.transaction(self.home) as db:
            self.assertEqual(store.reservations(db, "synthetic")[0]["run_id"], self.run)
        with self.assertRaises(Problem):
            dispatch.reconcile(
                self.home, self.run, self.attempt, replace(self.fixture, host="other")
            )
        self.assertEqual(self.recover()["phase"], "SUCCEEDED")
        self.assertEqual(self.recover()["phase"], "SUCCEEDED")
        self.assertEqual(self.peer.ops, ["hello", "put", "submit", "hello", "reconcile"])
        with store.transaction(self.home) as db:
            self.assertFalse(store.reservations(db, "synthetic"))

    def test_concurrent_apply(self):
        gate = Barrier(2)
        self.confirm.side_effect = lambda *_: gate.wait(timeout=15)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: self.apply(), range(2)))
        self.assertEqual(self.peer.ops.count("submit"), 1)
        self.assertEqual(self.show()["phase"], "SUCCEEDED")
        self.assertEqual(len(ledger.runs(self.home)), 1)

    def test_immutable_inputs_and_legacy_isolation(self):
        self.entry.unlink()
        self.path.unlink()
        self.assertEqual(self.apply()["phase"], "SUCCEEDED")
        sub, _ = ledger.read_run(self.home, self.run)
        self.assertEqual(sub["attempt_id"], self.attempt)
        self.assertEqual(sub["spec"]["argv"], ["a;b"])
        self.assertNotEqual(sub["approval_id"], self.show()["approval"]["approval_id"])
        with self.assertRaisesRegex(Problem, "LOCAL_FIXTURE_ONLY"):
            controller.query(self.home, self.run, "reconcile")
        with self.assertRaisesRegex(Problem, "LOCAL_FIXTURE_ONLY"):
            results.synchronize(self.home, self.run, "artifacts")
        with self.assertRaisesRegex(Problem, "LOCAL_FIXTURE_ONLY"):
            controller.apply(self.home, self.review["plan"]["plan_id"], self.digest)

    def test_resource_drift_before_and_after_intent(self):
        self.confirm.side_effect = lambda *_: self.node(cpu=0)
        self.assertEqual(self.apply()["resource_state"], "BLOCKED")
        self.assertFalse(self.peer.ops)
        self.assertFalse(ledger.runs(self.home))

    def test_drift_during_transfer(self):
        self.peer.after_put = lambda: self.node(observed_at=None)
        self.assertEqual(self.apply()["phase"], "PREPARING")
        self.assertNotIn("submit", self.peer.ops)

    def test_history_and_retry_limit(self):
        self.peer.exit = 1
        first = self.apply()
        self.assertEqual(first["phase"], "QUEUED")
        late = self.peer.answer
        old = self.attempt
        old_digest = self.digest
        self.reserve(2)
        self.prepare()
        with self.assertRaises(Problem):
            dispatch.apply(self.home, self.run, self.attempt, old_digest, self.fixture)
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        with self.assertRaises(Problem):
            dispatch._accept(self.home, self.run, old, late)
        with self.assertRaises(Problem):
            dispatch._accept(self.home, self.run, self.attempt, late)
        self.assertEqual(self.recover()["phase"], "EXHAUSTED")
        with self.assertRaisesRegex(Problem, "ATTEMPT_LIMIT"):
            self.reserve(3)
        with store.transaction(self.home) as db:
            self.assertEqual(db.execute("SELECT attempt FROM queue_history").fetchone(), (old,))
        self.assertEqual(ledger.view(self.home, self.run)["attempt_id"], self.attempt)

    def test_reconcile_rejects_boot_and_torn_history(self):
        self.peer.exit = None
        self.assertEqual(self.apply()["phase"], "IN_FLIGHT")
        self.peer.boot = codec.identifier()
        with self.assertRaisesRegex(Problem, "BOOT_CHANGED"):
            self.recover()
        self.peer.boot = BOOT
        self.peer.answer["events"].pop()
        with self.assertRaises(Problem):
            self.recover()
        self.assertEqual(ledger.view(self.home, self.run)["cursor"], 3)

    def test_missing_proof_never_releases(self):
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        self.peer.answer["verified"] = None
        with self.assertRaises(Problem):
            self.recover()
        self.assertEqual(self.show()["phase"], "IN_FLIGHT")

    def test_missing_execution_row_and_queue_corruption(self):
        self.apply()
        with store.transaction(self.home) as db:
            db.execute("DELETE FROM runs")
        with self.assertRaisesRegex(Problem, "QUEUE_LEDGER_CONFLICT"):
            self.apply()
        self.assertEqual(self.peer.ops.count("submit"), 1)

    def test_missing_queue_row_blocks_new_claim(self):
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        with store.transaction(self.home) as db:
            db.execute("DELETE FROM queue_runs")
        with self.assertRaisesRegex(Problem, "QUEUE_LEDGER_CONFLICT"):
            queue.preview(self.home, self.path, self.obs)

    def test_conflicting_seal_blocks_artifact_publication(self):
        self.apply()
        calls = []

        def changed(raw):
            msg = wire.parse(raw)
            if msg["operation"] != "pull":
                return self.peer.frame(raw)
            req = msg["payload"]
            data = b"one"
            content = policy.hash_bytes(data)
            calls.append(req["offset"])
            answer = dict(
                **req,
                boot=BOOT,
                generation=("1" if len(calls) == 1 else "2") * 64,
                prefix=content,
                sha256=content,
                size=len(data),
                block=wire.block(req["offset"], data[req["offset"] :]),
            )
            return wire.frame(msg["request_id"], "pull", answer, reply=True)

        with self.assertRaisesRegex(Problem, "ARTIFACT_CHANGED"):
            dispatch.recover(
                self.home, self.run, self.attempt, replace(self.fixture, exchange=changed)
            )
        self.assertEqual(calls, [0, 3])
        self.assertFalse(ledger.view(self.home, self.run)["artifacts"])
        self.assertFalse((self.home / "results").exists())

    def test_retry_cannot_change_fixture_or_artifacts(self):
        self.peer.exit = 2
        self.apply()
        self.reserve(2)
        with self.assertRaisesRegex(Problem, "TARGET_CHANGED"):
            dispatch.prepare(
                self.home, self.run, self.attempt, replace(self.fixture, uid=987), RULE
            )
        with self.assertRaisesRegex(Problem, "TARGET_CHANGED"):
            dispatch.prepare(self.home, self.run, self.attempt, self.fixture, dict(RULE, paths=[]))
        self.assertEqual(self.peer.ops.count("submit"), 1)

    def test_state_corruption_detected_by_both_readers(self):
        self.apply()
        with store.transaction(self.home) as db:
            _, state = ledger.load(db, self.run)
            state["execution"] = "UNKNOWN"
            db.execute("UPDATE runs SET state=?", (encode(state),))
        for reader in [self.show, lambda: ledger.view(self.home, self.run)]:
            with self.assertRaisesRegex(Problem, "QUEUE_LEDGER_CONFLICT"):
                reader()

    def test_expired_approval_and_preview_replacement(self):
        stale = self.digest
        self.prepare()
        with self.assertRaisesRegex(Problem, "APPROVAL_MISMATCH"):
            dispatch.apply(self.home, self.run, self.attempt, stale, self.fixture)
        with patch.object(codec, "now", return_value=self.plan["expires_at"]):
            with self.assertRaisesRegex(Problem, "APPROVAL_EXPIRED"):
                self.apply()
        self.assertFalse(self.peer.ops)

    def test_concurrent_terminal_reconciliation(self):
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        gate = Barrier(2)

        def race(payload):
            if wire.parse(payload)["operation"] == "reconcile":
                gate.wait(timeout=15)
            return self.peer.frame(payload)

        self.fixture = replace(self.fixture, exchange=race)
        with ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(lambda _: self.recover(), range(2)))
        self.assertEqual([r["phase"] for r in rows], ["SUCCEEDED"] * 2)
        self.assertEqual(self.peer.ops.count("submit"), 1)

    def test_abort_after_hello_prevents_starting_transfer(self):
        def cancel(raw):
            response = self.peer.frame(raw)
            if wire.parse(raw)["operation"] == "hello":
                dispatch.abort_unsent(self.home, self.run, self.attempt)
            return response

        self.fixture = replace(self.fixture, exchange=cancel)
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            self.apply()
        self.assertEqual(self.peer.ops, ["hello"])
        self.assertEqual(self.show()["phase"], "QUEUED")

    def test_ledger_view_checks_attempt_column(self):
        self.apply()
        with store.transaction(self.home) as db:
            db.execute("UPDATE runs SET attempt=?", (codec.identifier(),))
        with self.assertRaises(Problem):
            ledger.view(self.home, self.run)

    def test_ledger_view_checks_archived_attempts(self):
        self.peer.exit = 2
        self.apply()
        self.reserve(2)
        self.prepare()
        self.apply()
        with store.transaction(self.home) as db:
            db.execute("DELETE FROM queue_history")
        with self.assertRaises(Problem):
            ledger.view(self.home, self.run)

    def test_recovery_rechecks_attempt_after_approval(self):
        self.peer.exit = 2
        self.apply()
        ops = self.peer.ops.copy()
        self.confirm.side_effect = lambda *_: self.reserve(2)
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            dispatch.recover(self.home, self.run, self.attempt, self.fixture)
        self.assertEqual(self.peer.ops, ops)

    def test_missing_receipt_keeps_claim(self):
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()

        def missing(raw):
            msg = wire.parse(raw)
            if msg["operation"] != "reconcile":
                return self.peer.frame(raw)
            return wire.frame(
                msg["request_id"], "reconcile", {}, reply=True, error="MISSING_RECEIPT"
            )

        self.fixture = replace(self.fixture, exchange=missing)
        with self.assertRaisesRegex(Problem, "MISSING_RECEIPT"):
            self.recover()
        self.assertEqual(self.apply()["phase"], "IN_FLIGHT")
        self.assertEqual(self.peer.ops.count("submit"), 1)
        with store.transaction(self.home) as db:
            self.assertEqual(len(store.reservations(db, "synthetic")), 1)

    def test_changed_snapshot(self):
        dest = self.home / "snapshots" / self.plan["input"]["source"]["snapshot"]
        dest.write_bytes(b"tampered")
        with self.assertRaises(Problem):
            self.apply()
        self.assertFalse(self.peer.ops)


class Unsupported(Base):
    def test_gpu_environment_and_mapping(self):
        for line in [
            'environment="' + "c" * 64 + '"',
            'resources=[{kind="model",id="m",version="1",sha256="' + "d" * 64 + '"}]',
            "",
        ]:
            original = self.path.read_text()
            self.path.write_text(
                original + line + "\n" if line else original.replace("gpu_count=0", "gpu_count=1")
            )
            self.node(
                environment=dict(verified=True, fingerprint="c" * 64),
                resources=[dict(kind="model", id="m", version="1", sha256="d" * 64)],
                gpus=[dict(uuid="GPU-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", free_mib=4096)],
            )
            # Additional synthetic profiles keep these independent claims separate.
            self.home = self.base / ("db-" + str(len(line)))
            self.start()
            with self.assertRaisesRegex(Problem, "UNSUPPORTED_BINDING"):
                self.prepare()
            self.path.write_text(original)
        self.assertFalse(self.peer.ops)


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0, "ordinary Linux fixture")
class RealPipe(Base):
    def test_v2_lost_ack_restart_and_artifact(self):
        remote = self.base / "fixture"
        remote.mkdir(mode=0o700)
        env = dict(HOME=str(remote), LC_ALL="C.UTF-8")

        def pipe(command, payload):
            args = shlex.split(command)
            self.assertEqual(args.pop(0), "exec")
            proc = subprocess.run(
                args, input=payload, capture_output=True, timeout=12, env=env, check=True
            )
            self.assertFalse(proc.stderr)
            return proc.stdout

        install, archive = bundle.installation(snapshot=True)
        runner = policy.hash_bytes(archive)
        self.assertEqual(pipe(install, archive).decode().strip(), runner)
        exe = Path("/usr/bin/python3").resolve()

        def connect(payload):
            answer = pipe(bundle.command(runner), payload)
            if wire.parse(payload)["operation"] == "submit":
                raise TimeoutError
            return answer

        self.fixture = dispatch.Fixture(
            "demo",
            "a" * 64,
            str(remote),
            os.getuid(),
            str(exe),
            policy.hash_bytes(exe.read_bytes()),
            connect,
        )
        self.start()
        self.prepare()
        self.entry.unlink()
        self.path.unlink()
        with self.assertRaises(TimeoutError):
            self.apply()
        self.assertEqual(self.show()["phase"], "IN_FLIGHT")
        script = """
import json,sys,subprocess,shlex,os,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from labmoor import operation
from labmoor.execution import bundle
from labmoor.scheduling import dispatch
home,run,attempt=sys.argv[2:5]
def rpc(raw):
    return subprocess.run(shlex.split(bundle.command(sys.argv[5]))[1:],input=raw,
                          capture_output=True,check=True,timeout=12,
                          env=dict(HOME=sys.argv[6],LC_ALL='C.UTF-8')).stdout
f=dispatch.Fixture("demo","a"*64,sys.argv[6],os.getuid(),sys.argv[7],sys.argv[8],rpc)
operation.confirm=lambda *_:None
for _ in range(30):
    if dispatch.reconcile(Path(home),run,attempt,f)["phase"]=="SUCCEEDED":
        break
    time.sleep(0.1)
print(json.dumps(dispatch.recover(Path(home),run,attempt,f)))
"""
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                script,
                str(Path(dispatch.__file__).resolve().parents[2]),
                str(self.home),
                self.run,
                self.attempt,
                runner,
                str(remote),
                str(exe),
                self.fixture.executable_sha256,
            ],
            capture_output=True,
            timeout=45,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        view = json.loads(proc.stdout)["run"]
        self.assertEqual(view["execution"], "SUCCEEDED")
        artifact = view["artifacts"]["result.txt"]
        self.assertEqual(artifact["status"], "VERIFIED")
        self.assertEqual(Path(artifact["path"]).read_bytes(), b"approved a;b")
        self.assertEqual(self.apply()["phase"], "SUCCEEDED")
