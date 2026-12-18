"""Production queue boundary with temporary inventory and no network client."""

import io
import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from test_dispatch import BOOT, RULE, Base

from labmoor import cli, inventory, state, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger, runtime
from labmoor.private import Problem, write
from labmoor.scheduling import authority, dispatch, production, queue, recovery, store
from labmoor.snapshot import policy, results, wire


class CPU(Base):
    def setUp(self):
        super().setUp()
        self.keyfile = self.base / "identity"
        self.keyfile.touch()
        self.trust = self.base / "known_hosts"
        self.trust.write_bytes(b"local substitute")
        self.host = inventory.Host(
            "demo",
            "demo",
            "demo",
            "example.invalid",
            22,
            "user",
            str(self.keyfile),
            str(self.trust),
            "native",
        )
        inventory.save(self.home, self.host, self.host.profile)
        self.scope = dict(system=True, gpu=False, envs=[])
        self.permit = state.authorize(
            self.home, self.host, self.scope, state.binding(self.host, self.scope)
        )
        self.enterContext(patch.object(transport, "client", return_value=Path("/fake/ssh")))
        self.client = self.enterContext(
            patch.object(transport, "bounded", side_effect=self.transport)
        )
        self.cap = dict(
            host="demo",
            profile=self.host.profile,
            uid=1001,
            remote_home="/home/demo",
            executable="/usr/bin/python3.12",
            executable_sha256="b" * 64,
            boot=BOOT,
            artifacts=RULE,
            connections=32,
            runner=authority.RUNNER,
        )
        self.file = self.base / "cpu.json"
        self.cache = state.record_path(self.home, self.host, "cache")
        self.stdout = b""
        self.artifact = b"result"
        self.corrupt = False
        self.sample()
        body = queue.preview(self.home, self.path)
        self.plan = body["plan"]
        self.key = body["plan_digest"]
        self.run = queue.enqueue(self.home, self.plan["plan_id"], self.key)["run_id"]

    def sample(self, at=None, cpu=4):
        write(
            self.cache,
            dict(
                version=1,
                host="demo",
                binding=self.permit["binding"],
                scope=state.scope_info(self.scope),
                ttl=300,
                observed_at=at or codec.now(),
                failure=None,
                data=dict(
                    version=1, os="Linux", arch="x86_64", cpu=cpu, memory_mib=4096, environments=[]
                ),
            ),
        )

    def grant(self):
        write(self.file, self.cap)
        return authority.authorize(self.home, self.run, self.file)

    def prepare(self):
        self.review = production.prepare(self.home, self.run)
        self.digest = self.review["plan_digest"]
        self.attempt = self.review["plan"]["attempt_id"]

    def ready(self):
        self.grant()
        self.prepare()

    def apply(self):
        return production.apply(self.home, self.run, self.digest)

    def operation(self, name):
        return recovery.execute(self.home, self.run, self.attempt, name)

    def held(self):
        with store.transaction(self.home) as db:
            return len(store.reservations(db, "p01-cache"))

    def transport(self, args, raw, *, request_limit):
        self.assertEqual(
            args, [*transport.client_args(self.host), bundle.command(authority.RUNNER)]
        )
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertLessEqual(len(raw), request_limit)
        msg = wire.parse(raw)
        op = msg["operation"]
        self.peer.ops.append(op)
        sub, s = ledger.read_run(self.home, self.run)
        self.assertTrue(s["queue_cpu"])
        req = msg["payload"]
        if op == "hello":
            data = dict(version=policy.VERSION, runner=sub["runner"], boot=self.peer.boot, uid=1001)
        elif op == "put":
            self.assertEqual(self.show()["phase"], "PREPARING")
            self.assertEqual(req["submission"], sub)
            d = req["descriptor"]
            end = req["block"]["offset"] + req["block"]["length"]
            data = dict(
                **codec.reference(sub),
                snapshot=d["snapshot"],
                boot=BOOT,
                end=end,
                ready=end == d["manifest"]["bytes"],
            )
            self.peer.after_put()
        elif op == "submit":
            self.assertEqual(self.show()["phase"], "IN_FLIGHT")
            self.assertEqual(req, sub)
            self.peer.answer = self.peer.receipt(sub, s["workflow"])
            if self.peer.exit is not None:
                self.peer.answer["events"][-1]["payload"]["stdout_bytes"] = len(self.stdout)
            data = self.peer.answer
            if self.peer.lose:
                raise TimeoutError
        elif op in ("reconcile", "cancel"):
            self.assertEqual(req, codec.reference(sub))
            if op == "cancel":
                self.assertEqual(s["control"], "CANCEL_REQUESTED")
                self.peer.answer["cancel_pending"] = True
            data = self.peer.answer
            if data is None:
                return wire.frame(msg["request_id"], op, {}, reply=True, error="MISSING_RECEIPT")
        elif op == "pull":
            name = req["name"]
            artifact = req["kind"] == "artifact"
            content = self.artifact if artifact else self.stdout if name == "stdout" else b""
            offset = req["offset"]
            gen = "a" * 64 if artifact else s["verified"][name]
            end = offset + policy.BLOCK
            data = dict(
                **req,
                boot=BOOT,
                generation=gen,
                size=len(content),
                sha256=policy.hash_bytes(content),
                prefix="0" * 64 if self.corrupt else policy.hash_bytes(content[:end]),
                block=wire.block(offset, content[offset:end]),
            )
        else:
            raise AssertionError(op)
        return wire.frame(msg["request_id"], op, data, reply=True)


class Approvals(CPU):
    def test_wait_renew_no_source_or_attempt(self):
        original = self.show()["approval"]
        self.ready()
        old = self.digest
        self.entry.unlink()
        self.path.unlink()
        later = datetime.fromisoformat(codec.now()) + timedelta(minutes=12)
        with (
            patch.object(codec, "now", return_value=later.isoformat()),
            patch.object(state, "now", return_value=later),
            patch.object(ledger, "now", return_value=later.isoformat()),
        ):
            with self.assertRaisesRegex(Problem, "APPROVAL_EXPIRED"):
                self.apply()
            with self.assertRaisesRegex(Problem, "RESOURCE_RECHECK"):
                self.prepare()
            self.sample()
            self.prepare()
            self.assertNotEqual(old, self.digest)
            self.assertEqual(self.show()["attempts_used"], 0)
            self.assertFalse(self.client.called)
            self.confirm.side_effect = Problem("OPERATION_DECLINED")
            with self.assertRaises(Problem):
                self.apply()
            self.assertEqual(self.show()["attempts_used"], 0)
            self.confirm.side_effect = None
            self.assertEqual(self.apply()["phase"], "SUCCEEDED")
        self.assertEqual(original, self.show()["approval"])
        self.assertEqual(self.peer.ops, ["hello", "put", "submit"])

    def test_grant_separate_and_immutable(self):
        with self.assertRaisesRegex(Problem, "NOT_AUTHORIZED"):
            self.prepare()
        self.ready()
        first = self.digest
        authority.revoke(self.home, self.run)
        self.cap["connections"] += 1
        with self.assertRaisesRegex(Problem, "REPLAN_REQUIRED"):
            self.grant()
        self.cap["connections"] -= 1
        self.grant()
        with self.assertRaises(Problem):
            production.apply(self.home, self.run, first)
        self.assertEqual(len(recovery.status(self.home, self.run)["grants"]), 2)
        self.assertFalse(self.client.called)

    def test_no_fixture_promotion(self):
        self.start()
        with self.assertRaisesRegex(Problem, "UNSUPPORTED_BINDING"):
            self.grant()
        with self.assertRaises(Problem):
            self.prepare()
        self.assertFalse(self.client.called)

    def test_no_gpu_environment_or_resources(self):
        for field, value in (("gpu_count", 1), ("environment", "a" * 64), ("resources", [{}])):
            job = dict(self.plan["input"]["job"], **{field: value})
            with self.assertRaisesRegex(Problem, "UNSUPPORTED_BINDING"):
                authority.production(dict(self.plan, input=dict(self.plan["input"], job=job)))

    def test_cache_authority_and_trust(self):
        self.grant()
        permit = state.record_path(self.home, self.host, "permit")
        permit.unlink()
        with self.assertRaisesRegex(Problem, "NOT_AUTHORIZED"):
            self.prepare()
        state.authorize(self.home, self.host, self.scope, self.permit["binding"])
        self.prepare()
        self.trust.write_bytes(b"changed")
        with self.assertRaises(Problem):
            self.apply()
        self.assertFalse(self.client.called)

    def test_credential_change_across_confirmation(self):
        self.ready()
        self.confirm.side_effect = lambda *_: self.keyfile.write_bytes(b"new dummy reference")
        with self.assertRaisesRegex(Problem, "TARGET_CHANGED"):
            self.apply()
        self.assertFalse(self.client.called)
        self.assertEqual(self.show()["attempts_used"], 0)

    def test_reject_corrupt_snapshot(self):
        self.ready()
        (self.home / "snapshots" / self.plan["input"]["source"]["snapshot"]).write_bytes(b"bad")
        with self.assertRaises(Problem):
            self.apply()
        self.assertFalse(self.client.called)

    def test_changed_evidence_during_approval(self):
        self.ready()
        self.confirm.side_effect = lambda *_: self.sample(cpu=8)
        with self.assertRaisesRegex(Problem, "RESOURCE_RECHECK"):
            self.apply()
        self.assertEqual(self.show()["attempts_used"], 0)
        self.assertFalse(self.client.called)

    def test_existing_reservation(self):
        self.reserve(1)
        attempt = self.attempt
        self.ready()
        self.assertEqual(self.attempt, attempt)
        self.apply()
        self.assertEqual(self.show()["attempts_used"], 1)

    def test_budget_survives_reauthorization(self):
        self.cap["connections"] = 3
        self.ready()
        self.apply()
        self.grant()
        with self.assertRaisesRegex(Problem, "CONNECTION_LIMIT"):
            self.operation("sync")
        self.assertEqual(self.client.call_count, 3)

    def test_capability_expired_not_extended_by_sample(self):
        self.grant()
        later = datetime.fromisoformat(codec.now()) + timedelta(hours=2)
        with (
            patch.object(codec, "now", return_value=later.isoformat()),
            patch.object(state, "now", return_value=later),
        ):
            self.sample()
            with self.assertRaisesRegex(Problem, "NOT_AUTHORIZED"):
                self.prepare()
        self.assertFalse(self.client.called)

    def test_capability_rejects_credential_and_wrong_target(self):
        with self.assertRaisesRegex(Problem, "PROTECTED_FILE"):
            authority.authorize(self.home, self.run, self.keyfile)
        self.cap["host"] = "other"
        with self.assertRaisesRegex(Problem, "TARGET_CHANGED"):
            self.grant()
        self.assertFalse(self.client.called)

    def test_legacy_v1_row_preserved(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "existing-run.toml"
        body = controller.plan(self.home, path)
        old, _ = ledger.consume(self.home, body["plan"], body["plan_digest"])
        before = ledger.read_run(self.home, old)
        self.ready()
        self.apply()
        self.assertEqual(before, ledger.read_run(self.home, old))
        self.assertEqual(len(ledger.runs(self.home)), 2)
        with self.assertRaises(Problem):
            production.prepare(self.home, old)
        self.assertEqual(self.client.call_count, 3)

    def test_cli_path(self):
        def call(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                rc = cli.main(["--home", str(self.home), "cpu", *args, "--json"])
            self.assertEqual(rc, 0, output.getvalue())
            return json.loads(output.getvalue())

        write(self.file, self.cap)
        call("authorize", self.run, str(self.file))
        body = call("plan", self.run)
        call("apply", self.run, "--confirm", body["plan_digest"])
        self.assertEqual(call("status", self.run)["connections_charged"], 3)
        self.assertFalse(call("residuals", self.run)["observed"])
        attempt = body["plan"]["attempt_id"]
        self.assertEqual(call("history", self.run, "--attempt", attempt)["plan"], body["plan"])


class Boundaries(CPU):
    def setUp(self):
        super().setUp()
        self.ready()

    def test_torn_grant_detected_in_both_views(self):
        self.apply()
        with store.transaction(self.home) as db:
            plan, item = store.load(db, self.run)
            item["grants"].clear()
            store.save(db, plan, item, "test")
        for read in (ledger.view, recovery.status):
            with self.assertRaisesRegex(Problem, "QUEUE_LEDGER_CONFLICT"):
                read(self.home, self.run)

    def test_expired_process_evidence(self):
        self.peer.exit = None
        self.apply()
        later = datetime.fromisoformat(codec.now()) + timedelta(seconds=61)
        with (
            patch.object(codec, "now", return_value=later.isoformat()),
            patch.object(ledger, "now", return_value=later.isoformat()),
        ):
            with self.assertRaisesRegex(Problem, "RECONCILE_FIRST"):
                self.operation("cancel")
            record = recovery.status(self.home, self.run)["execution_record"]
            self.assertEqual((record["execution"], record["observation"]), ("RUNNING", "STALE"))
        self.assertEqual(self.client.call_count, 3)

    def test_wrong_attempt_event_and_missing_terminal_proof(self):
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        saved = self.peer.answer
        self.peer.answer = dict(saved, verified=None)
        with self.assertRaises(Problem):
            self.operation("reconcile")
        self.peer.answer = saved
        saved["events"][-1]["attempt_id"] = codec.identifier()
        with self.assertRaisesRegex(Problem, "CONFLICT"):
            self.operation("reconcile")
        self.assertEqual(self.held(), 1)
        record = recovery.status(self.home, self.run)["execution_record"]
        self.assertEqual(len(record["operation_approvals"]), 2)

    def test_revoke_during_transfer(self):
        self.peer.after_put = lambda: authority.revoke(self.home, self.run)
        with self.assertRaisesRegex(Problem, "NOT_AUTHORIZED"):
            self.apply()
        self.assertEqual(self.peer.ops, ["hello", "put"])
        self.assertEqual(self.held(), 1)
        with self.assertRaisesRegex(Problem, "FIXTURE_REQUIRED"):
            dispatch.abort_unsent(self.home, self.run, self.attempt)
        recovery.abort(self.home, self.run, self.attempt)
        self.assertEqual(self.held(), 0)
        self.assertEqual(self.show()["attempts"][-1]["state"], "NOT_SENT")
        self.assertFalse(recovery.residuals(self.home, self.run)["cleanup_authorized"])

    def test_abort_during_put(self):
        self.peer.after_put = lambda: recovery.abort(self.home, self.run, self.attempt)
        with self.assertRaises(Problem):
            self.apply()
        self.assertEqual(self.peer.ops, ["hello", "put"])
        self.assertEqual(self.show()["phase"], "QUEUED")

    def test_drift_during_put_blocks_submit(self):
        self.peer.after_put = lambda: self.sample(cpu=None)
        with self.assertRaisesRegex(Problem, "RESOURCE_RECHECK"):
            self.apply()
        self.assertEqual(self.show()["phase"], "PREPARING")
        self.assertEqual(self.held(), 1)

    def test_durable_crash_before_hello(self):
        with patch.object(controller, "_hello", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
        self.assertEqual(self.apply()["phase"], "PREPARING")
        self.assertFalse(self.client.called)
        self.assertEqual(recovery.status(self.home, self.run)["connections_charged"], 1)
        with self.assertRaises(Problem):
            self.prepare()

    def test_crash_at_submit_fence(self):
        real = controller._exchange

        def crash(*args, **kw):
            if args[4] == "submit":
                raise KeyboardInterrupt
            return real(*args, **kw)

        with patch.object(controller, "_exchange", side_effect=crash):
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
        self.assertEqual(self.apply()["phase"], "IN_FLIGHT")
        self.assertEqual(self.peer.ops, ["hello", "put"])
        with self.assertRaises(Problem):
            recovery.abort(self.home, self.run, self.attempt)
        with self.assertRaises(Problem):
            self.prepare()
        self.assertEqual(self.held(), 1)

    def test_concurrent_apply(self):
        barrier = Barrier(2, timeout=10)
        self.confirm.side_effect = lambda *_: barrier.wait()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: self.apply(), range(2)))
        self.assertEqual(self.peer.ops, ["hello", "put", "submit"])
        self.assertEqual(self.show()["phase"], "SUCCEEDED")

    def test_lost_missing_late_duplicate(self):
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        saved, self.peer.answer = self.peer.answer, None
        with self.assertRaisesRegex(Problem, "MISSING_RECEIPT"):
            self.operation("reconcile")
        self.assertEqual(self.held(), 1)
        self.grant()
        with self.assertRaisesRegex(Problem, "RECONCILE_FIRST"):
            self.prepare()
        self.peer.answer = saved
        self.assertEqual(self.operation("reconcile")["phase"], "SUCCEEDED")
        sub, _ = ledger.read_run(self.home, self.run)
        production.accept(self.home, sub, saved, "reconcile")
        with self.assertRaises(Problem):
            production.accept(self.home, sub, dict(saved, live=True), "reconcile")
        self.assertEqual(self.held(), 0)
        self.assertEqual(self.peer.ops.count("submit"), 1)

    def test_reconcile_original_host_boot_only(self):
        self.peer.exit = None
        self.apply()
        self.peer.boot = codec.identifier()
        with self.assertRaisesRegex(Problem, "BOOT_CHANGED"):
            self.operation("reconcile")
        self.trust.write_bytes(b"drift")
        with self.assertRaises(Problem):
            self.operation("reconcile")
        self.assertEqual(self.peer.ops, ["hello", "put", "submit", "hello"])
        self.assertEqual(self.held(), 1)

    def test_legacy_and_fixture_cannot_drive_cpu(self):
        self.peer.exit = None
        self.apply()
        for fn, args in (
            (controller.query, (self.run, "cancel")),
            (controller.apply, (self.review["plan"]["plan_id"], self.digest)),
            (ledger.failure, (self.run, "cancel", "TIMEOUT")),
            (results.synchronize, (self.run, "sync")),
            (dispatch.reconcile, (self.run, self.attempt, self.fixture)),
            (dispatch.apply, (self.run, self.attempt, self.digest, self.fixture)),
        ):
            with self.assertRaises(Problem):
                fn(self.home, *args)
        self.assertEqual(self.client.call_count, 3)
        self.assertEqual(ledger.view(self.home, self.run)["execution"], "RUNNING")

    def test_cancel_request_is_not_exit(self):
        self.peer.exit = None
        self.apply()
        self.operation("cancel")
        self.assertEqual(self.held(), 1)
        self.assertEqual(ledger.view(self.home, self.run)["control"], "CANCEL_REQUESTED")
        with self.assertRaisesRegex(Problem, "RECONCILE_FIRST"):
            self.operation("cancel")
        sub, _ = ledger.read_run(self.home, self.run)
        events = self.peer.answer["events"]
        for kind, kw in (
            ("cancel_requested", {}),
            ("signal_requested", dict(signal=15)),
            ("signal_sent", dict(signal=15)),
            (
                "exited",
                dict(
                    code=-15,
                    stdout_bytes=0,
                    stderr_bytes=0,
                    stdout_truncated=False,
                    stderr_truncated=False,
                ),
            ),
        ):
            events.append(evidence.event(sub, events, kind, **kw))
        self.peer.answer["live"] = False
        self.assertEqual(self.operation("reconcile")["phase"], "CANCELLED")
        self.assertEqual(self.held(), 0)

    def test_contradictory_events_keep_reservation(self):
        self.peer.exit = None
        self.apply()
        self.peer.answer["events"][2]["payload"]["pid"] += 1
        with self.assertRaisesRegex(Problem, "CONFLICT"):
            self.operation("reconcile")
        with self.assertRaisesRegex(Problem, "RECONCILE_FIRST"):
            self.operation("cancel")
        self.assertEqual(self.held(), 1)

    def test_retry_history_and_exhaustion(self):
        self.peer.exit = 1
        self.assertEqual(self.apply()["phase"], "QUEUED")
        prior = self.attempt
        old = recovery.history(self.home, self.run, prior)
        self.prepare()
        self.assertNotEqual(prior, self.attempt)
        self.assertEqual(self.apply()["phase"], "EXHAUSTED")
        self.assertEqual(recovery.history(self.home, self.run, prior), old)
        with self.assertRaises(Problem):
            self.prepare()
        with self.assertRaises(Problem):
            recovery.execute(self.home, self.run, prior, "artifacts")
        self.assertEqual(self.peer.ops.count("submit"), 2)
        self.assertEqual(self.held(), 0)

    def test_stream_continuation_and_corruption(self):
        self.stdout = b"x" * (policy.BLOCK + 2)
        self.apply()
        self.assertFalse(self.operation("sync")["run"]["logs_synced"])
        view = self.operation("sync")["run"]
        self.assertTrue(view["logs_synced"])
        path = Path(view["streams"]["stdout"]["path"])
        self.assertEqual(path.read_bytes(), self.stdout)
        path.write_bytes(b"bad")
        with self.assertRaises(Problem):
            self.operation("sync")
        self.assertFalse(ledger.view(self.home, self.run)["logs_synced"])
        self.assertEqual(self.show()["phase"], "SUCCEEDED")

    def test_repeated_artifacts_and_damage(self):
        self.apply()
        self.corrupt = True
        with self.assertRaises(Problem):
            self.operation("artifacts")
        self.assertFalse((self.home / "results").exists())
        self.corrupt = False
        for _ in range(2):
            view = self.operation("artifacts")["run"]
        self.artifact = b"changed"
        with self.assertRaisesRegex(Problem, "ARTIFACT_CHANGED"):
            self.operation("artifacts")
        self.assertEqual(Path(view["artifacts"]["result.txt"]["path"]).read_bytes(), b"result")
        self.assertEqual(self.show()["phase"], "SUCCEEDED")


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0, "ordinary Linux CPU pipe")
class LocalPipe(CPU):
    def test_real_v2_restart_and_recovery(self):
        remote = self.base / "remote"
        remote.mkdir(mode=0o700)

        def pipe(command, raw):
            argv = shlex.split(command)
            self.assertEqual(argv.pop(0), "exec")
            p = subprocess.run(
                argv,
                input=raw,
                timeout=12,
                capture_output=True,
                check=True,
                env=dict(HOME=str(remote), LC_ALL="C.UTF-8"),
            )
            self.assertFalse(p.stderr)
            return p.stdout

        install, archive = bundle.installation(snapshot=True)
        self.assertEqual(pipe(install, archive).decode().strip(), authority.RUNNER)
        exe = Path("/usr/bin/python3").resolve()
        self.cap.update(
            remote_home=str(remote),
            uid=os.getuid(),
            boot=runtime.boot(),
            executable=str(exe),
            executable_sha256=policy.hash_bytes(exe.read_bytes()),
        )

        def link(args, raw, **kwargs):
            self.assertEqual(args[-1], bundle.command(authority.RUNNER))
            reply = pipe(args[-1], raw)
            if wire.parse(raw)["operation"] == "submit":
                raise TimeoutError
            return reply

        self.client.side_effect = link
        self.ready()
        with self.assertRaises(TimeoutError):
            self.apply()
        check = """
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from labmoor.scheduling import recovery
assert recovery.status(Path(sys.argv[2]),sys.argv[3])["queue"]["phase"]=="IN_FLIGHT"
"""
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                check,
                str(Path(production.__file__).resolve().parents[2]),
                str(self.home),
                self.run,
            ],
            timeout=15,
            check=True,
        )
        for _ in range(8):
            if self.operation("reconcile")["phase"] == "SUCCEEDED":
                break
            time.sleep(0.1)
        self.assertEqual(self.show()["phase"], "SUCCEEDED")
        self.assertTrue(self.operation("sync")["run"]["logs_synced"])
        result = self.operation("artifacts")["run"]["artifacts"]["result.txt"]
        self.assertEqual(Path(result["path"]).read_bytes(), b"approved a;b")
