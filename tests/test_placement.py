"""Placement approvals over synthetic nodes and private temporary P01 caches."""

import os
import shlex
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import test_queue as local
from test_production import CPU
from test_queue import GPU1, GPU2, GPU3, node, stamp

from labmoor import inventory, state, transport
from labmoor.execution import bundle, codec, ledger, runtime
from labmoor.private import Problem, digest, encode, write
from labmoor.scheduling import authority, placement, production, queue, recovery, store
from labmoor.snapshot import policy


def fleet(at=0):
    return [
        node(name, uuid, profile=p * 64, observed_at=stamp(at))
        for name, uuid, p in (("alpha", GPU1, "a"), ("beta", GPU2, "b"), ("gamma", GPU3, "c"))
    ]


class Synthetic(unittest.TestCase):
    def setUp(self):
        self.q = q = local.LocalQueue()
        self.addCleanup(q.doCleanups)
        q.setUp()
        self.home = q.home
        q.file.write_text(
            q.file.read_text("utf8").replace('"beta","alpha"', '"beta","alpha","gamma"'),
            encoding="utf8",
        )
        q.write(*fleet())
        self.body = q.plan()
        self.run = q.enqueue(self.body)["run_id"]

    def preview(self, host="beta"):
        return placement.preview(self.home, self.run, host)

    def approve(self, proposal):
        return placement.approve(self.home, self.run, proposal["plan_digest"])

    def test_cli_revision_survives_deleted_source_and_preserves_history(self):
        q = self.q
        q.entry.unlink()
        q.file.unlink()
        old = self.body["plan"]
        for n, host in enumerate(["beta", "gamma", "alpha"], 1):
            review = q.cli("replan", self.run, "--host", host)
            plan = review["plan"]
            self.assertEqual(plan["input"], old["input"])
            self.assertEqual(plan["revision"], n)
            self.assertEqual(plan["selected"]["host"], host)
            self.assertEqual(q.cli("show", self.run)["target"], plan["prior_target"])
            result = q.cli("revise", self.run, "--confirm", review["plan_digest"])
            self.assertEqual(result["attempts_used"], 0)
            self.assertEqual(
                result["placement_history"][-1]["approval"]["plan_digest"], plan["prior_plan"]
            )
            self.assertEqual(result["target"]["host"], host)
            self.assertEqual(result["run_id"], self.run)
            self.assertFalse(result["dispatch_eligible"])
            with self.assertRaises(Problem):
                self.approve(review)
            with self.assertRaisesRegex(Problem, "NOT_ENQUEUE_PLAN"):
                q.enqueue(review)
        self.assertEqual(q.enqueue(self.body)["plan_id"], plan["plan_id"])
        self.assertEqual(len(queue.listing(self.home)["items"]), 1)
        self.assertEqual(queue.explain(self.home, old["plan_id"]), self.body)

    def test_no_silent_fallback_or_unlisted_target(self):
        a, b, c = fleet(1)
        self.q.clock.return_value = stamp(1)
        self.q.write(dict(a, reachable=False), b, dict(c, cpu=12))
        self.assertEqual(queue.reconcile(self.home, self.run)["target"]["host"], "alpha")
        with self.assertRaisesRegex(Problem, "HOST_NOT_DECLARED"):
            self.preview("other")
        with self.assertRaises(Problem):
            self.preview("alpha")
        review = self.preview()
        self.assertEqual(review["plan"]["candidates"][0]["host"], "gamma")
        self.assertEqual(self.approve(review)["target"]["host"], "beta")

    def test_recomputed_item_does_not_allow_rewritten_history(self):
        self.approve(self.preview())
        with store.transaction(self.home) as db:
            _, item = store.load(db, self.run)
            item["placement_history"][0]["attempts_used"] = 2
            db.execute(
                "UPDATE queue_runs SET digest=?,body=? WHERE id=?",
                (digest(item), encode(item), self.run),
            )
        with self.assertRaisesRegex(Problem, "QUEUE_CORRUPT"):
            queue.show(self.home, self.run)

    def test_invalid_claim_and_expiry(self):
        for key in (self.body["plan_digest"], "0" * 64):
            with self.assertRaises(Problem):
                placement.approve(self.home, self.run, key)
        p = self.preview()
        self.q.clock.return_value = stamp(60)
        with self.assertRaisesRegex(Problem, "APPROVAL_EXPIRED"):
            self.approve(p)
        with self.assertRaisesRegex(Problem, "STALE"):
            self.preview()
        self.assertEqual(queue.show(self.home, self.run)["target"]["host"], "alpha")

    def test_no_revision_of_reserved_or_ambiguous_attempt(self):
        old = self.q.reserve(self.body)["attempts"][0]
        for state_name in ("RESERVED", "AMBIGUOUS"):
            with self.assertRaisesRegex(Problem, "PLACEMENT_LOCKED"):
                self.preview()
            self.assertEqual(queue.show(self.home, self.run)["phase"], state_name)
            if state_name == "RESERVED":
                queue.manage(self.home, self.run, "hold", old["attempt_id"])
        with store.transaction(self.home) as db:
            self.assertEqual(store.reservations(db, "synthetic")[0]["devices"], [GPU1.lower()])

    def test_release_revision_does_not_restore_attempts(self):
        old = self.q.reserve(self.body)["attempts"][0]
        queue.manage(self.home, self.run, "release", old["attempt_id"])
        p = self.preview()
        self.approve(p)
        with self.assertRaisesRegex(Problem, "APPROVAL_MISMATCH"):
            self.q.reserve(self.body, 2)
        new = self.q.reserve(p, 2)
        first, last = new["attempts"]
        self.assertEqual(first["target"], old["target"])
        self.assertEqual(first["state"], "RELEASED")
        self.assertEqual(last["target"]["devices"], [GPU2.lower()])
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            queue.manage(self.home, self.run, "release", old["attempt_id"])
        self.assertEqual(
            queue.manage(self.home, self.run, "release", last["attempt_id"])["phase"], "EXHAUSTED"
        )
        with self.assertRaises(Problem):
            self.preview("gamma")

    def test_updated_sample_during_confirmation_invalidates_digest(self):
        proposal = self.preview()
        self.q.clock.return_value = stamp(8)
        self.q.confirm.side_effect = lambda *_: self.q.write(*fleet(8))
        with self.assertRaisesRegex(Problem, "PREVIEW_CHANGED"):
            self.approve(proposal)
        self.q.confirm.side_effect = None
        self.q.write(*fleet(7))
        with self.assertRaises(Problem):
            self.preview()
        self.assertEqual(queue.show(self.home, self.run)["target"]["host"], "alpha")

    def test_conflicting_sample_and_missing_device_require_new_evidence(self):
        a, b, c = fleet()
        self.q.write(a, dict(b, cpu=6), c)
        with self.assertRaises(Problem):
            self.preview()
        self.q.write(a, b, c)
        with self.assertRaises(Problem):
            self.preview()
        self.q.clock.return_value = stamp(2)
        a, b, c = fleet(1)
        self.q.write(a, dict(b, gpus=[]), c)
        with self.assertRaises(Problem):
            self.preview()
        self.q.write(*fleet(2))
        self.assertEqual(self.approve(self.preview())["target"]["host"], "beta")

    def test_changed_snapshot_and_actor_fail_closed(self):
        p = self.preview()
        with patch.object(ledger, "actor", return_value="0" * 64):
            with self.assertRaisesRegex(Problem, "OPERATOR_MISMATCH"):
                self.approve(p)
        path = self.home / "snapshots" / p["plan"]["input"]["source"]["snapshot"]
        path.write_bytes(b"different")
        with self.assertRaises(Problem):
            self.approve(p)

    def test_concurrent_approvals_one_revision(self):
        previews = [self.preview(host) for host in ("beta", "gamma")]
        barrier = Barrier(2)
        self.q.confirm.side_effect = lambda *_: barrier.wait(timeout=15)

        def commit(p):
            try:
                return self.approve(p)["plan_id"]
            except Problem:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(commit, previews))
        self.assertEqual(outcomes.count(None), 1)
        result = queue.show(self.home, self.run)
        self.assertIn(result["plan_id"], outcomes)
        self.assertEqual(len(result["placement_history"]), 1)

    def test_resource_drift_and_competing_claim_before_approval(self):
        p = self.preview()
        other = self.q.plan()
        second = self.q.enqueue(other)["run_id"]
        proposal = placement.preview(self.home, second, "beta")
        placement.approve(self.home, second, proposal["plan_digest"])
        self.q.confirm.side_effect = lambda *_: self.q.reserve(proposal)
        with self.assertRaisesRegex(Problem, "PREVIEW_CHANGED"):
            self.approve(p)
        self.assertEqual(queue.show(self.home, self.run)["attempts_used"], 0)

    def test_gpu_replacement_requires_explicit_revision(self):
        self.q.clock.return_value = stamp(1)
        a, b, c = fleet(1)
        replacement = "GPU-dddddddd-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        a["gpus"][0]["uuid"] = replacement
        self.q.write(a, b, c)
        self.assertIn("GPU_IDENTITY_CHANGED", self.q.reserve(self.body)["blocked"])
        p = self.preview("alpha")
        self.assertEqual(self.approve(p)["target"]["devices"], [replacement.lower()])
        self.assertEqual(self.q.reserve(p)["phase"], "RESERVED")

    def test_gpu_cross_host_conflict_blocks_reservation(self):
        a, b, c = fleet()
        b["gpus"][0]["uuid"] = GPU1.upper()
        self.q.write(a, b, c)
        self.assertEqual(self.q.plan()["plan"]["selected"]["host"], "gamma")
        self.assertIn("GPU_IDENTITY_CONFLICT", self.q.reserve(self.body)["blocked"])
        self.assertEqual(queue.show(self.home, self.run)["attempts_used"], 0)

    def test_two_named_gpus_and_disappearance(self):
        self.q.file.write_text(
            self.q.file.read_text("utf8").replace("gpu_count=1", "gpu_count=2")
            + f'gpu_uuids=["{GPU2.upper()}","{GPU1}"]\n',
            encoding="utf8",
        )
        a, b, c = fleet()
        a["gpus"] += b["gpus"]
        self.q.write(a, c)
        p = self.q.plan()
        self.assertEqual(p["plan"]["selected"]["devices"], [GPU1.lower(), GPU2.lower()])
        self.q.enqueue(p)
        self.assertEqual(self.q.reserve(p)["phase"], "RESERVED")
        p2 = self.q.plan()
        self.q.enqueue(p2)
        self.assertIn("GPU_RESERVED", self.q.reserve(p2)["waiting"])
        self.q.clock.return_value = stamp(1)
        self.q.write(dict(a, observed_at=stamp(1), gpus=[a["gpus"][0]]), c)
        self.assertIn("GPU_IDENTITY_CHANGED", self.q.reserve(p2)["blocked"])

    def test_impossible_gpu_inputs(self):
        for value in ("0", "GPU-123", "MIG-" + GPU1, "gpu0"):
            with self.assertRaises(Problem):
                local.request(gpu_uuids=[value])
        for v in (True, -1, 2**32 + 1):
            self.q.write(node(gpus=[dict(uuid=GPU1, free_mib=v)]))
            with self.assertRaises(Problem):
                self.preview()


class Production(CPU):
    def setUp(self):
        super().setUp()
        self.original = self.host
        self.other = self.add_node("other", 2)
        self.third = self.add_node("third", 1)
        text = self.path.read_text("utf8")
        self.path.write_text(
            text.replace('"demo","other"', '"demo","other","third"'), encoding="utf8"
        )
        self.create()
        self.enterContext(
            patch.object(transport, "inspect_host", side_effect=AssertionError("probe"))
        )

    def add_node(self, name, cpu, address=None):
        key = self.base / (name + ".key")
        trust = self.base / (name + ".hosts")
        key.touch()
        trust.write_bytes(b"test public reference")
        h = replace(
            self.original,
            id=name,
            name=name,
            alias=name,
            address=address or name + ".invalid",
            identity_file=str(key),
            known_hosts=str(trust),
        )
        inventory.save(self.home, h, h.profile)
        self.cache_sample(h, cpu)
        return h

    def cache_sample(self, h, cpu=2, gpu=None, at=None):
        scope = dict(system=True, gpu=gpu is not None, envs=[])
        grant = state.authorize(self.home, h, scope, state.binding(h, scope))
        data = dict(version=1, os="Linux", arch="x86_64", cpu=cpu, memory_mib=4096, environments=[])
        if gpu is not None:
            tools = [
                dict(operation=op, available=True, exit=0, duration_ms=10, category="OK", nvml=None)
                for op in ("devices", "capability")
            ]
            data.update(
                version=2,
                driver_cuda="12.1",
                toolkit=None,
                tools=tools,
                gpus=[
                    dict(
                        uuid=k,
                        free_mib=v,
                        total_mib=8192,
                        model="Test",
                        driver="540.1",
                        utilization=0,
                    )
                    for k, v in gpu
                ],
            )
        write(
            state.record_path(self.home, h, "cache"),
            dict(
                version=1,
                host=h.id,
                binding=grant["binding"],
                scope=state.scope_info(scope),
                ttl=300,
                observed_at=at or codec.now(),
                failure=None,
                data=data,
            ),
        )

    def create(self):
        body = queue.preview(self.home, self.path)
        self.plan = body["plan"]
        self.key = body["plan_digest"]
        self.run = queue.enqueue(self.home, self.plan["plan_id"], self.key)["run_id"]

    def revise(self, target):
        change = placement.preview(self.home, self.run, target.id)
        return placement.approve(self.home, self.run, change["plan_digest"])

    def select(self, target):
        self.host = target
        self.cap.update(host=target.id, profile=target.profile)

    def test_three_p01_hosts_independent_scope_and_ranking(self):
        self.assertEqual([r["host"] for r in self.plan["candidates"]], ["demo", "other", "third"])
        self.assertEqual(len({r["target"]["binding"] for r in self.plan["candidates"]}), 3)
        state.record_path(self.home, self.other, "permit").unlink()
        state.record_path(self.home, self.original, "unverified").touch()
        self.create()
        self.assertEqual(self.show()["target"]["host"], "third")
        with self.assertRaises(Problem):
            self.revise(self.other)
        self.assertFalse(self.client.called)

    def test_replacement_invalidates_grant_preview_and_keeps_cap(self):
        self.cap["connections"] = 7
        self.ready()
        prior = self.digest
        self.path.unlink()
        self.entry.unlink()
        result = self.revise(self.other)
        self.assertEqual(result["frozen_input"], self.plan["input"])
        old = result["placement_history"][0]
        self.assertEqual(old["preview"], self.review["plan"])
        self.assertEqual(old["grants"][0]["contract"]["connections"], 7)
        with self.assertRaisesRegex(Problem, "NOT_AUTHORIZED"):
            self.prepare()
        with self.assertRaisesRegex(Problem, "TARGET_CHANGED"):
            self.grant()
        self.select(self.other)
        self.cap["connections"] = 8
        with self.assertRaisesRegex(Problem, "CONNECTION_LIMIT"):
            self.grant()
        self.cap["connections"] = 7
        self.ready()
        with self.assertRaisesRegex(Problem, "APPROVAL_MISMATCH"):
            production.apply(self.home, self.run, prior)
        self.assertFalse(self.client.called)
        self.assertEqual(self.apply()["phase"], "SUCCEEDED")
        sub, _ = ledger.read_run(self.home, self.run)
        self.assertEqual(sub["spec"]["host"], "other")
        self.assertEqual(recovery.status(self.home, self.run)["connections_charged"], 3)

    def test_changed_credential_and_quarantine_before_revision(self):
        for change in ("key", "quarantine"):
            p = placement.preview(self.home, self.run, "other")
            if change == "key":
                Path(self.other.identity_file).write_bytes(b"test")
            else:
                state.record_path(self.home, self.other, "unverified").touch()
            with self.assertRaises(Problem):
                placement.approve(self.home, self.run, p["plan_digest"])
        self.assertEqual(self.show()["target"]["host"], "demo")
        self.assertFalse(self.client.called)

    def test_revision_wins_race_with_execution_approval(self):
        self.ready()

        def shift(*_):
            self.confirm.side_effect = None
            self.revise(self.other)

        self.confirm.side_effect = shift
        with self.assertRaises(Problem):
            self.apply()
        self.assertFalse(self.client.called)
        self.assertEqual(self.show()["attempts_used"], 0)

    def test_ambiguous_submit_never_moves_or_releases(self):
        self.ready()
        p = placement.preview(self.home, self.run, "other")
        self.peer.lose = True
        with self.assertRaises(TimeoutError):
            self.apply()
        state.record_path(self.home, self.host, "permit").unlink()
        with self.assertRaises(Problem):
            self.operation("reconcile")
        with self.assertRaisesRegex(Problem, "PLACEMENT_LOCKED"):
            placement.approve(self.home, self.run, p["plan_digest"])
        with self.assertRaisesRegex(Problem, "PLACEMENT_LOCKED"):
            self.revise(self.third)
        self.assertEqual(self.held(), 1)
        self.assertEqual(self.peer.ops, ["hello", "put", "submit"])
        self.assertEqual(self.show()["phase"], "IN_FLIGHT")

    def test_intent_and_aborted_upload_stay_bound(self):
        self.ready()

        def interrupt():
            with self.assertRaisesRegex(Problem, "PLACEMENT_LOCKED"):
                self.revise(self.other)
            recovery.abort(self.home, self.run, self.attempt)

        self.peer.after_put = interrupt
        with self.assertRaises(Problem):
            self.apply()
        self.assertEqual(self.show()["phase"], "QUEUED")
        with self.assertRaisesRegex(Problem, "PLACEMENT_LOCKED"):
            self.revise(self.other)
        self.assertEqual(self.peer.ops, ["hello", "put"])

    def test_verified_failure_new_attempt_rejects_late_result(self):
        self.revise(self.other)
        self.select(self.other)
        self.ready()
        self.peer.exit = 1
        self.assertEqual(self.apply()["phase"], "QUEUED")
        old = ledger.read_run(self.home, self.run)[0]
        late = self.peer.answer
        with self.assertRaisesRegex(Problem, "PLACEMENT_LOCKED"):
            self.revise(self.third)
        self.peer.exit = None
        self.prepare()
        self.assertEqual(self.apply()["phase"], "IN_FLIGHT")
        with self.assertRaises(Problem):
            production.accept(self.home, old, late, "reconcile")
        self.assertEqual(self.held(), 1)
        self.assertEqual(self.show()["attempts_used"], 2)
        self.assertEqual(recovery.status(self.home, self.run)["connections_charged"], 6)
        self.assertEqual(
            recovery.history(self.home, self.run, old["attempt_id"])["submission"], old
        )

    def test_device_p01_conflict_alias_and_no_cpu_promotion(self):
        self.path.write_text(
            self.path.read_text("utf8").replace("gpu_count=0", "gpu_count=1"), encoding="utf8"
        )
        self.cache_sample(self.other, gpu=[(GPU1, 7000)])
        self.cache_sample(self.third, gpu=[(GPU1.upper(), 7000)])
        p = queue.preview(self.home, self.path)["plan"]
        self.assertFalse(p["selected"])
        self.assertIn(
            "GPU_NOT_AUTHORIZED", next(r for r in p["candidates"] if r["host"] == "demo")["blocked"]
        )
        self.cache_sample(self.third, gpu=[(GPU3, None)])
        self.create()
        self.assertEqual(self.show()["target"]["devices"], [GPU1.lower()])
        self.assertIn("GPU_BINDING_UNSUPPORTED", self.plan["dispatch_blocks"])
        self.select(self.other)
        with self.assertRaisesRegex(Problem, "UNSUPPORTED_BINDING"):
            self.grant()
        with self.assertRaisesRegex(Problem, "UNSUPPORTED_BINDING"):
            self.prepare()
        with self.assertRaisesRegex(Problem, "UNSUPPORTED_BINDING"):
            production.apply(self.home, self.run, self.key)
        self.assertFalse(self.client.called)
        self.assertEqual(self.held(), 0)

    def test_disagreeing_alias_observations_do_not_compete_by_rank(self):
        alias = self.add_node("alias", 1, self.other.address)
        at = codec.now()
        self.cache_sample(self.other, 1, [(GPU2, 6000)], at)
        self.cache_sample(alias, 1, [(GPU2, 7000)], at)
        self.path.write_text(
            self.path.read_text("utf8")
            .replace("gpu_count=0", "gpu_count=1")
            .replace('"demo","other","third"', '"other","alias"'),
            encoding="utf8",
        )
        plan = queue.preview(self.home, self.path)["plan"]
        self.assertIsNone(plan["selected"])
        for row in plan["candidates"]:
            self.assertIn("GPU_IDENTITY_CONFLICT", row["blocked"])
        self.assertFalse(self.client.called)

    def test_alias_holds_share_capacity_and_gpu(self):
        alias = self.add_node("alias", 1, self.other.address)
        for h in (self.other, alias):
            self.cache_sample(h, 1, [(GPU2, 6000)])
        self.path.write_text(
            self.path.read_text("utf8")
            .replace("gpu_count=0", "gpu_count=1")
            .replace('"demo","other","third"', '"other","alias"'),
            encoding="utf8",
        )
        self.create()
        queue.reserve(self.home, self.run, 1, self.key)
        other = queue.preview(self.home, self.path)["plan"]
        for r in other["candidates"]:
            self.assertIn("GPU_RESERVED", r["waiting"])
            self.assertIn("CPU_RESERVED", r["waiting"])
        self.assertFalse(self.client.called)

    def test_p01_duplicate_and_oversized_memory_refused(self):
        self.path.write_text(
            self.path.read_text("utf8").replace("gpu_count=0", "gpu_count=1"), encoding="utf8"
        )
        for cards in ([(GPU2, 1), (GPU2.upper(), 2)], [(GPU2, 9000)]):
            self.cache_sample(self.other, gpu=cards)
            body = queue.preview(self.home, self.path)["plan"]
            self.assertFalse(body["selected"])
            row = next(r for r in body["candidates"] if r["host"] == "other")
            self.assertEqual(row["status"], "BLOCKED")
        self.assertFalse(self.client.called)

    @unittest.skipUnless(
        sys.platform == "linux" and os.getuid() != 0, "ordinary Linux placement pipe"
    )
    def test_revised_target_real_runner(self):
        self.entry.unlink()
        self.revise(self.other)
        self.select(self.other)
        remote = self.base / "remote"
        remote.mkdir(mode=0o700)

        def pipe(command, raw):
            proc = subprocess.run(
                shlex.split(command)[1:],
                input=raw,
                timeout=12,
                capture_output=True,
                check=True,
                env=dict(HOME=str(remote), LC_ALL="C.UTF-8"),
            )
            self.assertFalse(proc.stderr)
            return proc.stdout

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
            self.assertEqual(
                args, [*transport.client_args(self.other), bundle.command(authority.RUNNER)]
            )
            return pipe(args[-1], raw)

        self.client.side_effect = link
        self.ready()
        self.apply()
        time.sleep(2)
        self.assertEqual(self.operation("reconcile")["phase"], "SUCCEEDED")
        data = self.operation("artifacts")["run"]["artifacts"]["result.txt"]
        self.assertEqual(Path(data["path"]).read_bytes(), b"approved a;b")
