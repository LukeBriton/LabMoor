"""Local queue tests. Disposable Git projects and synthetic observations only."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from labmoor import cli, inventory, operation, state, transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem, encode, write
from labmoor.scheduling import planner, queue, spec, store
from labmoor.snapshot import policy

NOW = datetime(2026, 1, 10, 12, tzinfo=UTC)
GPU1 = "GPU-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
GPU2 = "GPU-bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
GPU3 = "GPU-cccccccc-cccc-cccc-cccc-cccccccccccc"
MODEL = dict(kind="model", id="weights", version="v1", sha256="4" * 64)
DATA = dict(kind="dataset", id="images", version="v2", sha256="5" * 64)


def stamp(seconds=0):
    return (NOW + timedelta(seconds=seconds)).isoformat()


def node(name="alpha", gpu=GPU1, **changes):
    return dict(
        dict(
            host=name,
            profile=("a" if name == "alpha" else "b") * 64,
            observed_at=stamp(),
            trusted=True,
            authorized=True,
            isolated=False,
            reachable=True,
            cpu=8,
            memory_mib=16384,
            gpus=[dict(uuid=gpu, free_mib=8192)],
        ),
        **changes,
    )


def request(**changes):
    obj = dict(
        project="project",
        tracked=["main.py"],
        untracked=[],
        entry="main.py",
        argv=["a"],
        hosts=["alpha", "beta"],
        cpu=4,
        memory_mib=8192,
        gpu_count=1,
        min_free_mib=4096,
        max_attempts=2,
    )
    obj.update(changes)
    spec.declaration(obj)
    return obj


def decide(job, *nodes, holds=None):
    return planner.evaluate(job, {n["host"]: n for n in nodes}, stamp(), holds or [])


class Ranking(unittest.TestCase):
    def test_order_and_ties(self):
        a, b = node(), node("beta", GPU2)
        job = request()
        self.assertEqual(decide(job, b, a), decide(job, a, b))
        self.assertEqual(decide(job, a, b)["selected"]["host"], "alpha")
        b["gpus"][0]["free_mib"] += 1
        self.assertEqual(decide(job, a, b)["selected"]["host"], "beta")
        job["preferred_hosts"] = ["alpha"]
        self.assertEqual(decide(job, a, b)["selected"]["host"], "alpha")
        a["reachable"] = False
        self.assertEqual(decide(job, a, b)["selected"]["host"], "beta")

    def test_waiting_reasons(self):
        for changes, code in [
            (dict(cpu=None), "CPU_UNKNOWN"),
            (dict(memory_mib=None), "MEMORY_UNKNOWN"),
            (dict(observed_at=None), "OBSERVATION_MISSING"),
            (dict(observed_at=stamp(-60)), "STALE"),
            (dict(reachable=False), "UNREACHABLE"),
            (dict(reachable=None), "NETWORK_UNKNOWN"),
            (dict(gpus=None), "GPU_UNKNOWN"),
            (dict(gpus=[dict(uuid=GPU1, free_mib=None)]), "VRAM_UNKNOWN"),
            (dict(gpus=[dict(uuid=GPU1, free_mib=4095)]), "VRAM_LOW"),
        ]:
            with self.subTest(code):
                row = decide(request(), node(**changes))["candidates"][0]
                self.assertEqual(row["status"], "WAITING")
                self.assertIn(code, row["waiting"])

    def test_blocked_reasons(self):
        for changes, code in [
            (dict(cpu=3), "CPU_CAPACITY"),
            (dict(memory_mib=1), "MEMORY_CAPACITY"),
            (dict(authorized=False), "NOT_AUTHORIZED"),
            (dict(isolated=True), "ISOLATED"),
            (dict(trusted=None), "TRUST_UNVERIFIED"),
            (dict(gpus=[]), "GPU_COUNT"),
            (dict(observed_at=stamp(1)), "OBSERVATION_FUTURE"),
        ]:
            with self.subTest(code):
                result = decide(request(hosts=["alpha"]), node(**changes))
                self.assertIsNone(result["selected"])
                self.assertIn(code, result["candidates"][0]["blocked"])
        self.assertIsNone(decide(request())["selected"])

    def test_env_and_resources_do_not_unlock_frozen_runners(self):
        job = request(environment="e" * 64, resources=[MODEL, DATA])
        obs = node()

        def blocked():
            return decide(job, obs)["candidates"][0]["blocked"]

        self.assertIn("ENV_UNVERIFIED", blocked())
        self.assertIn("RESOURCE_MISSING/dataset/images", blocked())
        obs.update(
            environment=dict(fingerprint="1" * 64, verified=True),
            resources=[dict(MODEL, version="v2"), DATA],
        )
        self.assertIn("ENV_MISMATCH", blocked())
        self.assertIn("RESOURCE_MISMATCH/model/weights", blocked())
        obs["environment"]["fingerprint"] = job["environment"]
        obs["resources"] = [DATA, MODEL]
        self.assertFalse(blocked())
        limits = planner.capabilities(job, True)
        for thing in ("ENVIRONMENT", "GPU", "RESOURCE"):
            self.assertIn(thing + "_BINDING_UNSUPPORTED", limits)

    def test_pinned_set_and_best_effort(self):
        cards = [dict(uuid=k, free_mib=8192) for k in (GPU3, GPU1, GPU2)]
        job = request(gpu_count=2)
        obs = node(gpus=cards)
        first = decide(job, obs)["selected"]
        self.assertEqual(first["devices"], [GPU1.lower(), GPU2.lower()])
        holds = [dict(host="alpha", run_id="r", cpu=5, memory_mib=8193, devices=[GPU2.lower()])]
        row = decide(job, obs, holds=holds)["candidates"][0]
        self.assertIn("CPU_RESERVED", row["waiting"])
        self.assertIn("MEMORY_RESERVED", row["waiting"])
        self.assertEqual(row["target"]["devices"], [GPU1.lower(), GPU3.lower()])
        pinned = planner.candidate(job, "alpha", obs, stamp(), holds, first)
        self.assertIn("GPU_RESERVED", pinned["waiting"])
        missing = decide(request(hosts=["alpha"], gpu_uuids=[GPU2]), node())
        self.assertIn("GPU_NOT_FOUND", missing["candidates"][0]["blocked"])

    def test_bounds(self):
        for overrides in [
            dict(gpu_count=True),
            dict(max_attempts=0),
            dict(max_attempts=17),
            dict(memory_mib=0),
            dict(cpu=0),
            dict(max_age_seconds=301),
            dict(hosts=["a", "a"]),
            dict(argv=["token=private"]),
            dict(resources=[DATA, DATA]),
            dict(hosts=["a"] * 33),
            dict(extra=1),
            dict(gpu_count=2, gpu_uuids=[GPU1, GPU1.upper()]),
            dict(argv=["a"] * 65),
        ]:
            with self.subTest(overrides), self.assertRaises(Problem):
                request(**overrides)


class LocalQueue(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        self.home = self.base / "store"
        self.repo = self.base / "项目 space"
        self.repo.mkdir()
        self.file = self.base / "request.toml"
        self.obs = self.base / "sample.json"
        self.file.write_text(
            """project="项目 space"
tracked=["main.py"]
untracked=["新.txt"]
entry="main.py"
argv=["data; echo", "引号 '", "v1"]
hosts=["beta","alpha"]
cpu=4
memory_mib=8192
gpu_count=1
min_free_mib=4096
max_attempts=2
""",
            encoding="utf8",
        )
        self.entry = self.repo / "main.py"
        self.entry.write_bytes(b"raise AssertionError\n")
        (self.repo / "新.txt").write_bytes(b"original")
        for args in [("init", "-q"), ("add", "main.py")]:
            subprocess.run(
                ["git", "-c", "core.autocrlf=false", *args],
                cwd=self.repo,
                capture_output=True,
                timeout=10,
                check=True,
            )
        self.write(node(), node("beta", GPU2))
        self.clock = self.enterContext(patch.object(codec, "now", return_value=stamp()))
        self.confirm = self.enterContext(patch.object(operation, "confirm"))
        self.enterContext(patch.object(transport, "bounded", side_effect=AssertionError("no SSH")))
        self.enterContext(
            patch.object(transport, "inspect_host", side_effect=AssertionError("no probe"))
        )

    def write(self, *nodes):
        self.obs.write_bytes(encode(dict(version=1, source="synthetic", nodes=nodes)))

    def plan(self):
        return queue.preview(self.home, self.file, self.obs)

    def enqueue(self, body):
        return queue.enqueue(self.home, body["plan"]["plan_id"], body["plan_digest"])

    def reserve(self, body, n=1):
        return queue.reserve(self.home, body["plan"]["run_id"], n, body["plan_digest"])

    def cli(self, *args, expected=0):
        output = io.StringIO()
        with redirect_stdout(output):
            rc = cli.main(["--home", str(self.home), "queue", *map(str, args), "--json"])
        self.assertEqual(rc, expected, output.getvalue())
        return json.loads(output.getvalue())

    def test_cli_and_restart(self):
        result = self.cli("plan", self.file, "--observations", self.obs)
        self.assertEqual(result["queue_version"], 1)
        key = result["plan"]["plan_id"]
        self.assertEqual(self.cli("explain", key), result)
        self.assertFalse(result["plan"]["dispatch_eligible"])
        item = self.cli("enqueue", key, "--confirm", result["plan_digest"])
        run = item["run_id"]
        self.assertEqual(item["status"], "ELIGIBLE")
        self.assertEqual(self.cli("list")["items"][0]["run_id"], run)
        self.assertEqual(self.cli("show", run), item)
        src = Path(__file__).resolve().parents[1] / "src"
        code = (
            "import sys;sys.path.insert(0,sys.argv.pop(1));"
            "from labmoor.cli import main;sys.exit(main())"
        )
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                code,
                str(src),
                "--home",
                str(self.home),
                "queue",
                "show",
                run,
                "--json",
            ],
            capture_output=True,
            timeout=30,
            check=True,
        )
        restored = json.loads(proc.stdout)
        self.assertEqual(restored["frozen_input"], item["frozen_input"])
        self.assertFalse(restored["dispatch_eligible"])
        self.assertEqual(self.cli("cancel", run)["status"], "CANCELLED")
        self.assertEqual(
            self.cli(
                "reserve", run, "--number", "1", "--confirm", result["plan_digest"], expected=3
            )["error"]["code"],
            "ATTEMPT_CONFLICT",
        )
        self.assertEqual(ledger.runs(self.home), [])

    def test_tty_and_digest(self):
        body = self.plan()
        key = body["plan"]["plan_id"]
        with self.assertRaisesRegex(Problem, "APPROVAL_MISMATCH"):
            queue.enqueue(self.home, key, "0" * 64)
        self.confirm.side_effect = Problem("OPERATION_DECLINED", 3)
        with self.assertRaisesRegex(Problem, "OPERATION_DECLINED"):
            self.enqueue(body)
        self.assertFalse(queue.listing(self.home)["items"])
        self.assertFalse((self.home / "snapshots").exists())
        self.clock.return_value = stamp(300)
        with self.assertRaisesRegex(Problem, "APPROVAL_EXPIRED"):
            self.enqueue(body)

    def test_edit_during_approval(self):
        body = self.plan()
        self.confirm.side_effect = lambda *_: self.entry.write_bytes(b"change")
        with self.assertRaisesRegex(Problem, "PREVIEW_CHANGED"):
            self.enqueue(body)
        self.assertEqual(queue.listing(self.home)["items"], [])

    def test_freeze_survives_edit_delete_and_detects_corruption(self):
        body = self.plan()
        item = self.enqueue(body)
        run = item["run_id"]
        self.entry.unlink()
        self.file.unlink()
        self.assertEqual(self.enqueue(body), item)
        self.assertEqual(queue.reconcile(self.home, run)["status"], "ELIGIBLE")
        info = item["frozen_input"]["source"]
        self.assertEqual(item["frozen_input"]["job"]["argv"][0], "data; echo")
        frozen = self.home / "snapshots" / info["snapshot"]
        self.assertEqual(
            policy.unpack(info["manifest"], frozen.read_bytes())["新.txt"], b"original"
        )
        frozen.write_bytes(b"corrupt")
        with self.assertRaisesRegex(Problem, "INPUT_CHANGED"):
            self.reserve(body)
        self.assertEqual(queue.show(self.home, run)["attempts_used"], 0)

    def test_wait_recovers_no_reroute(self):
        self.write(node(reachable=False))
        body = self.plan()
        item = self.enqueue(body)
        self.assertEqual(item["status"], "WAITING")
        self.clock.return_value = stamp(1)
        self.write(
            node(observed_at=stamp(1), gpus=[dict(uuid=GPU1, free_mib=1)]), node("beta", GPU2)
        )
        waited = self.reserve(body)
        self.assertEqual(waited["attempts_used"], 0)
        self.assertIn("VRAM_LOW", waited["waiting"])
        self.assertEqual(waited["target"]["host"], "alpha")
        self.write(node(observed_at=stamp(2)))
        self.clock.return_value = stamp(2)
        self.assertEqual(self.reserve(body)["phase"], "RESERVED")

    def test_stale_and_expired(self):
        body = self.plan()
        item = self.enqueue(body)
        self.clock.return_value = stamp(60)
        self.assertEqual(queue.show(self.home, item["run_id"])["status"], "WAITING")
        self.assertIn("STALE", self.reserve(body)["waiting"])
        self.clock.return_value = stamp(300)
        self.assertEqual(queue.show(self.home, item["run_id"])["status"], "EXPIRED")
        with self.assertRaisesRegex(Problem, "APPROVAL_EXPIRED"):
            self.reserve(body)

    def test_changed_gpu_or_profile(self):
        body = self.plan()
        self.enqueue(body)
        for replacement, code in [
            (node(gpu=GPU3), "GPU_IDENTITY_CHANGED"),
            (node(profile="f" * 64), "TARGET_CHANGED"),
            (node(isolated=True), "ISOLATED"),
        ]:
            self.write(replacement, node("beta", GPU2))
            item = self.reserve(body)
            self.assertEqual(item["status"], "BLOCKED")
            self.assertIn(code, item["last_check"]["blocked"])
            self.assertEqual(item["attempts_used"], 0)
            self.assertEqual(item["target"]["host"], "alpha")

    def test_duplicate_and_concurrent_approval(self):
        body = self.plan()
        gate = Barrier(2)
        self.confirm.side_effect = lambda *_: gate.wait(timeout=20)
        with ThreadPoolExecutor(2) as pool:
            one, two = list(pool.map(self.enqueue, [body, body]))
            self.assertEqual(one, two)
            a, b = list(pool.map(self.reserve, [body, body]))
            self.assertEqual(a, b)
        self.assertEqual(len(queue.listing(self.home)["items"]), 1)
        self.assertEqual(a["attempts_used"], 1)
        with store.transaction(self.home) as db:
            ops = [row[0] for row in db.execute("SELECT operation FROM audit")]
            self.assertEqual(ops.count("queue/enqueue"), 1)
            self.assertEqual(ops.count("queue/reserve"), 1)

    def test_concurrent_cooperative_claims(self):
        one, two = self.plan(), self.plan()
        self.enqueue(one)
        self.enqueue(two)
        with ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(self.reserve, [one, two]))
        self.assertEqual(sorted(r["status"] for r in rows), ["RESERVED", "WAITING"])
        waiting = next(r for r in rows if r["status"] == "WAITING")
        self.assertIn("GPU_RESERVED", waiting["waiting"])
        self.assertEqual(self.plan()["plan"]["selected"]["host"], "beta")

    def test_budget_and_late_attempt(self):
        body = self.plan()
        run = self.enqueue(body)["run_id"]
        old = self.reserve(body)["attempts"][0]
        queue.manage(self.home, run, "release", old["attempt_id"])
        self.assertEqual(self.reserve(body)["attempts_used"], 1)
        two = self.reserve(body, 2)["attempts"][-1]
        self.assertNotEqual(old["attempt_id"], two["attempt_id"])
        self.assertEqual(old["input_digest"], two["input_digest"])
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            queue.manage(self.home, run, "release", old["attempt_id"])
        closed = queue.manage(self.home, run, "release", two["attempt_id"])
        self.assertEqual(closed["phase"], "EXHAUSTED")
        with self.assertRaisesRegex(Problem, "ATTEMPT_LIMIT"):
            self.reserve(body, 3)

    def test_unknown_never_moves_or_releases(self):
        body = self.plan()
        run = self.enqueue(body)["run_id"]
        attempt = self.reserve(body)["attempts"][0]["attempt_id"]
        item = queue.manage(self.home, run, "hold", attempt)
        self.write(node("beta", GPU2))
        self.clock.return_value = stamp(3600)
        reconciled = queue.reconcile(self.home, run)
        self.assertEqual(reconciled["attempts"], item["attempts"])
        self.assertEqual(reconciled["phase"], "AMBIGUOUS")
        self.assertFalse(reconciled["approval_in_window"])
        self.assertEqual(item["phase"], "AMBIGUOUS")
        self.assertEqual(item["target"]["host"], "alpha")
        with self.assertRaisesRegex(Problem, "RECONCILE_FIRST"):
            self.reserve(body, 2)
        for action in ("release", "cancel"):
            with self.assertRaisesRegex(Problem, "RECONCILE_FIRST"):
                queue.manage(self.home, run, action, attempt)
        with store.transaction(self.home) as db:
            self.assertEqual(store.reservations(db, "synthetic")[0]["host"], "alpha")

    def test_reject_cache_impersonation_and_no_candidate(self):
        for nodes in [
            [node(), node()],
            [node(gpus=[dict(uuid=GPU1, free_mib=-1)])],
            [node(authorized=1)],
            [node(observed_at="2026-01-01")],
        ]:
            self.write(*nodes)
            with self.assertRaises(Problem):
                self.plan()
        self.obs.write_bytes(encode(dict(version=1, source="p01-cache", nodes=[])))
        with self.assertRaises(Problem):
            self.plan()
        self.write(node(authorized=False))
        with self.assertRaisesRegex(Problem, "NO_CANDIDATE"):
            self.enqueue(self.plan())

    def test_reject_approval_and_state_tampering(self):
        body = self.plan()
        run = self.enqueue(body)["run_id"]
        with store.transaction(self.home) as db:
            db.execute("UPDATE queue_runs SET body=?", (b"{}",))
        with self.assertRaisesRegex(Problem, "QUEUE_CORRUPT"):
            queue.show(self.home, run)
        with store.transaction(self.home) as db:
            db.execute("UPDATE queue_plans SET body=?", (b"{}",))
        with self.assertRaisesRegex(Problem, "PLAN_CORRUPT"):
            queue.explain(self.home, body["plan"]["plan_id"])

    def test_real_cache_adapter_offline_and_quarantine(self):
        key = self.base / "key"
        trust = self.base / "trust"
        key.touch()
        trust.write_bytes(b"synthetic")
        h = inventory.Host(
            "alpha", "alpha", "alpha", "example.invalid", 22, "user", str(key), str(trust), "native"
        )
        inventory.save(self.home, h, h.profile)
        scope = dict(system=True, gpu=False, envs=[])
        grant = state.authorize(self.home, h, scope, state.binding(h, scope))
        write(
            state.record_path(self.home, h, "cache"),
            dict(
                version=1,
                host="alpha",
                binding=grant["binding"],
                scope=state.scope_info(scope),
                ttl=300,
                observed_at=stamp(),
                failure=None,
                data=dict(
                    version=1, os="Linux", arch="x86_64", cpu=8, memory_mib=16384, environments=[]
                ),
            ),
        )
        self.file.write_text(
            self.file.read_text(encoding="utf8")
            .replace("gpu_count=1", "gpu_count=0")
            .replace("min_free_mib=4096", "min_free_mib=0"),
            encoding="utf8",
        )
        with (
            patch.object(transport, "client", return_value=Path("/usr/bin/ssh")),
            patch.object(state, "now", return_value=NOW),
        ):
            body = queue.preview(self.home, self.file)
            self.assertEqual(body["plan"]["selected"]["host"], "alpha")
            self.assertEqual(body["plan"]["observation_source"], "p01-cache")
            self.enqueue(body)
            (self.home / "managed").mkdir()
            (self.home / "managed" / "unverified-alpha.json").touch()
            self.assertIn("ISOLATED", self.reserve(body)["last_check"]["blocked"])
            (self.home / "managed" / "unverified-alpha.json").unlink()
            trust.write_bytes(b"changed")
            self.assertIn("IDENTITY_INVALIDATED", self.reserve(body)["last_check"]["blocked"])

    def test_no_observation_rollback_after_missing_or_newer_check(self):
        body = self.plan()
        key = self.enqueue(body)["run_id"]
        self.clock.return_value = stamp(30)
        self.write(node(observed_at=stamp(25)))
        queue.reconcile(self.home, key)
        self.write(node(observed_at=None))
        self.assertEqual(queue.reconcile(self.home, key)["status"], "WAITING")
        self.write(node(observed_at=stamp(20)))
        self.assertIn("OBSERVATION_ROLLBACK", self.reserve(body)["blocked"])
        self.write(node(observed_at=stamp(30)))
        self.assertEqual(self.reserve(body)["phase"], "RESERVED")

    def test_blocked_samples_advance_order(self):
        body = self.plan()
        run = self.enqueue(body)["run_id"]
        self.clock.return_value = stamp(50)
        for i, change in enumerate([dict(gpu=GPU3), dict(cpu=1), dict(memory_mib=1)], 1):
            tick = 10 * i
            self.write(node(observed_at=stamp(tick), **change))
            check = queue.reconcile(self.home, run)
            self.assertEqual(check["status"], "BLOCKED")
            self.write(node(observed_at=stamp(tick - 1)))
            refused = self.reserve(body)
            self.assertEqual(refused["attempts_used"], 0)
            self.assertIn("OBSERVATION_ROLLBACK", refused["blocked"])
        self.write(node(observed_at=stamp(31)))
        self.assertEqual(self.reserve(body)["phase"], "RESERVED")

    def test_conflicting_same_second_needs_new_evidence(self):
        body = self.plan()
        run = self.enqueue(body)["run_id"]
        self.clock.return_value = stamp(12)
        self.write(node(observed_at=stamp(10), cpu=1))
        queue.reconcile(self.home, run)
        self.write(node(observed_at=stamp(10)))
        self.assertIn("OBSERVATION_CONFLICT", self.reserve(body)["blocked"])
        self.write(node(observed_at=None))
        self.assertEqual(queue.reconcile(self.home, run)["status"], "WAITING")
        self.write(node(observed_at=stamp(10)))
        self.assertIn("OBSERVATION_CONFLICT", self.reserve(body)["blocked"])
        self.write(node(observed_at=stamp(11)))
        self.assertEqual(self.reserve(body)["phase"], "RESERVED")

    def test_untrusted_samples_cannot_advance_order(self):
        body = self.plan()
        run = self.enqueue(body)["run_id"]
        self.clock.return_value = stamp(30)
        for change in [
            dict(trusted=False),
            dict(isolated=True),
            dict(authorized=False),
            dict(profile="c" * 64),
            dict(observed_at=stamp(31)),
        ]:
            self.write(node(**dict({"observed_at": stamp(25)}, **change)), node("beta", GPU2))
            item = queue.reconcile(self.home, run)
            self.assertEqual(item["status"], "BLOCKED")
            self.assertEqual(item["target"], body["plan"]["selected"])
            self.assertEqual(item["last_check"]["latest_observation"], stamp())
        self.write(node(observed_at=stamp(29), cpu=-1))
        with self.assertRaises(Problem):
            queue.reconcile(self.home, run)
        self.write(node(observed_at=stamp(1)))
        self.assertEqual(self.reserve(body)["phase"], "RESERVED")

    def test_enqueue_rechecks_order_across_confirmation(self):
        body = self.plan()
        self.clock.return_value = stamp(30)
        self.write(node(observed_at=stamp(21)))
        self.confirm.side_effect = lambda *_: self.write(node(observed_at=stamp(20)))
        with self.assertRaisesRegex(Problem, "REPLAN_REQUIRED"):
            self.enqueue(body)
        self.confirm.side_effect = None
        self.write(node(observed_at=stamp(22), gpu=GPU3))
        with self.assertRaisesRegex(Problem, "REPLAN_REQUIRED"):
            self.enqueue(body)
        self.write(node(observed_at=stamp(21)))
        with self.assertRaisesRegex(Problem, "REPLAN_REQUIRED"):
            self.enqueue(body)
        self.assertFalse(queue.listing(self.home)["items"])

    def test_alias_capacity_and_reservation_sources(self):
        self.assertEqual(spec.capacity_group("NODE.invalid"), spec.capacity_group("node.invalid"))
        self.assertEqual(spec.capacity_group("::ffff:192.0.2.1"), spec.capacity_group("192.0.2.1"))
        with self.assertRaises(Problem):
            request(hosts=["alpha", "ALPHA"])
        self.write(node(cpu=4), node("beta", GPU2, profile="a" * 64, cpu=4))
        body = self.plan()
        self.enqueue(body)
        self.reserve(body)
        rows = self.plan()["plan"]["candidates"]
        self.assertTrue(all("CPU_RESERVED" in r["waiting"] for r in rows))
        with store.transaction(self.home) as db:
            self.assertFalse(store.reservations(db, "p01-cache"))
            held = store.reservations(db, "synthetic")
        other = node("beta", GPU1.upper())
        row = planner.candidate(request(), "beta", other, stamp(), held)
        self.assertIn("GPU_RESERVED", row["waiting"])

    def test_host_change_during_confirmation_requires_new_plan(self):
        body = self.plan()
        self.confirm.side_effect = lambda *_: self.write(node("beta", GPU2))
        with self.assertRaisesRegex(Problem, "REPLAN_REQUIRED"):
            self.enqueue(body)
        self.assertEqual(queue.listing(self.home)["items"], [])
        self.assertEqual(self.plan()["plan"]["selected"]["host"], "beta")

    def test_failed_freeze_does_not_consume_approval(self):
        body = self.plan()
        with (
            patch.object(policy, "publish", side_effect=OSError("full")),
            self.assertRaises(OSError),
        ):
            self.enqueue(body)
        self.assertFalse(queue.listing(self.home)["items"])
        self.assertEqual(self.enqueue(body)["phase"], "QUEUED")

    def test_mutated_manifest_and_argv(self):
        body = self.plan()
        self.file.write_text(
            self.file.read_text(encoding="utf8").replace("v1", "v2"), encoding="utf8"
        )
        with self.assertRaisesRegex(Problem, "PREVIEW_CHANGED"):
            self.enqueue(body)
        self.confirm.assert_not_called()

    def test_explicit_unverified_environment_is_rejected(self):
        with self.file.open("a", encoding="utf8") as out:
            out.write('environment="' + "e" * 64 + '"\n')
        self.write(node(environment=dict(fingerprint="e" * 64, verified=False)))
        body = self.plan()
        self.assertIn("ENV_UNVERIFIED", body["plan"]["candidates"][0]["blocked"])
        self.assertIsNone(body["plan"]["selected"])
        self.assertIn("ENVIRONMENT_BINDING_UNSUPPORTED", body["plan"]["dispatch_blocks"])

    def test_cli_budget_and_plain_text(self):
        body = self.plan()
        run = self.enqueue(body)["run_id"]
        item = self.cli("reserve", run, "--confirm", body["plan_digest"], "--number", "1")
        self.assertEqual(item["phase"], "RESERVED")
        self.assertFalse(item["dispatch_eligible"])
        attempt = item["attempts"][0]["attempt_id"]
        self.assertEqual(self.cli("release", run, "--attempt", attempt)["phase"], "QUEUED")
        self.assertEqual(self.cli("reconcile", run)["attempts_used"], 1)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(
                cli.main(["--home", str(self.home), "queue", "explain", body["plan"]["plan_id"]]), 0
            )
        self.assertIn("Selected alpha", out.getvalue())
        self.assertIn("SYNTHETIC_ONLY", out.getvalue())


if __name__ == "__main__":
    unittest.main()
