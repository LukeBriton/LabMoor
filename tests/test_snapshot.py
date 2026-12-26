"""Cross-platform policy, freeze and crash recovery with disposable Git projects."""

import errno
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from labmoor import cli, inventory, operation, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger, runtime
from labmoor.private import Problem, encode
from labmoor.snapshot import planning, policy, results, source, wire

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
H = policy.hash_bytes
BOOT = codec.identifier()
FULL = OSError(errno.ENOSPC, "full")


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.home = base / "store"
        self.home.mkdir()
        self.repo = base / "项目 space"
        self.repo.mkdir()
        self.remote = base / "remote"
        self.remote.mkdir(mode=0o700)
        self.root = self.remote / runtime.ROOT
        self.job = base / "job.toml"
        self.key = base / "key"
        self.key.touch()
        trust = base / "trust"
        trust.write_bytes(b"synthetic")
        host = inventory.Host(
            "demo",
            "demo",
            "demo",
            "example.invalid",
            22,
            "demo",
            str(self.key),
            str(trust),
            "native",
        )
        inventory.save(self.home, host, host.profile)
        self.confirm = self.enterContext(patch.object(operation, "confirm"))
        self.network = self.enterContext(
            patch.object(transport, "bounded", side_effect=AssertionError("unexpected SSH"))
        )
        self.git("init", "-q")
        self.entry = self.repo / "main.py"
        self.entry.write_bytes(b"old\n")
        (self.repo / "helper.py").write_bytes(
            (EXAMPLES / "snapshot-project/helper.py").read_bytes()
        )
        (self.repo / "gone.txt").touch()
        (self.repo / ".gitignore").write_bytes(b"ignored.txt\n")
        self.git("add", "main.py", "helper.py", "gone.txt")
        (self.repo / "gone.txt").unlink()
        self.entry.write_bytes((EXAMPLES / "snapshot-project/main.py").read_bytes())
        (self.repo / "message.txt").write_bytes("水\r\n".encode())
        (self.repo / "ignored.txt").write_bytes(b"never upload")
        self.declaration()

    def git(self, *args):
        subprocess.run(
            ["git", "-c", "core.autocrlf=false", *args],
            cwd=self.repo,
            capture_output=True,
            check=True,
            timeout=10,
        )

    def declaration(self):
        linux = sys.platform == "linux"
        exe = Path("/usr/bin/python3").resolve() if linux else None
        config = (EXAMPLES / "snapshot.toml").read_text("utf8")
        config = (
            config.replace(r"D:\Experiments\demo", str(self.repo))
            .replace("/home/demo", str(self.remote) if linux else "/home/demo")
            .replace('"10"', '"1"')
        )
        if exe:
            config = (
                config.replace("1001", str(os.getuid()))
                .replace("/usr/bin/python3.12", str(exe))
                .replace("0" * 64, H(exe.read_bytes()))
            )
        self.job.write_text(config, encoding="utf8")

    def preview(self):
        result = planning.plan(self.home, self.job)
        self.plan = result["plan"]
        self.digest = result["plan_digest"]
        self.run = self.plan["run_id"]
        self.d = self.plan["descriptor"]
        self.attempt = self.plan["attempt_id"]
        self.frozen = self.home / "snapshots" / self.d["snapshot"]

    def apply(self):
        return controller.apply(self.home, self.plan["plan_id"], self.digest)

    def command(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            rc = cli.main(["--home", str(self.home), *args, "--json"])
        data = json.loads(output.getvalue())
        self.assertEqual(rc, 0, data)
        self.assertTrue(data["ok"])
        return data


class Selection(Fixture):
    def test_git_provenance_and_vector(self):
        self.entry.write_bytes(b"print(1)\r\n")
        index = self.repo / ".git/index"
        before = index.read_bytes(), index.stat().st_mtime_ns
        info, raw = source.select(
            self.repo, ["main.py", "gone.txt"], ["message.txt", "ignored.txt"]
        )
        self.assertEqual(before, (index.read_bytes(), index.stat().st_mtime_ns))
        self.assertEqual(raw, "print(1)\r\n水\r\n".encode())
        self.assertEqual(info["provenance"]["deleted"], ["gone.txt"])
        self.assertEqual(info["exclusions"]["ignored_or_unlisted"], ["ignored.txt"])
        self.assertEqual(
            info["snapshot"], "f8db8a073f3f58657d5aa386434e0b69c0ca6e90257ec554477aa4af3cd285ee"
        )
        self.git("add", "message.txt")
        self.assertEqual(
            source.select(self.repo, ["message.txt", "main.py"], [])[0]["snapshot"],
            info["snapshot"],
        )

    def test_unicode_and_secret(self):
        (self.repo / "例 子.txt").write_bytes(b"\xef\xbb\xbfhello")
        info, raw = source.select(self.repo, [], ["例 子.txt"])
        self.assertEqual(raw, b"\xef\xbb\xbfhello")
        self.assertEqual(info["manifest"]["files"][0]["path"], "例 子.txt")
        for secret in (
            b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----",
            b'{"api_key":"synthetic"}',
            b"sk-proj-abcdefgh",
            b"Authorization: Bearer sample",
        ):
            self.entry.write_bytes(secret)
            with self.assertRaisesRegex(Problem, "SENSITIVE_CONTENT"):
                self.preview()
        self.network.assert_not_called()

    def test_paths(self):
        for path in (
            "../a.py",
            "/a.py",
            r"C:\a.py",
            r"a\b.py",
            "a./b.py",
            "a /b.py",
            "aux.py",
            "Lpt9.md",
            "NUL .txt",
            "a.txt ",
            "x:y.py",
            "x//y.py",
            "x/\n.py",
            "e\u0301.txt",
            ".env",
            "auth.json",
            "id_ed25519.txt",
            ".ssh/key.txt",
            "models/m.py",
            "data/m.py",
            "runs/m.json",
            "weights/a.pt",
            "env/a.py",
            "checkpoints/a.txt",
            "file.zip",
            "x.safetensors",
            "payload.exe",
            "out/a.txt",
        ):
            with self.subTest(path=path), self.assertRaises(Problem):
                policy.names([path])
        for paths in (
            ["A.py", "a.py"],
            ["A/a.py", "a/b.py"],
            ["a.py", "a.py/b.txt"],
            ["a.py"] * 65,
        ):
            with self.assertRaises(Problem):
                policy.names(paths)

    def test_hardlink_missing_and_file_budget(self):
        os.link(self.entry, self.repo / "other.py")
        with self.assertRaisesRegex(Problem, "UNSAFE_PATH"):
            self.preview()
        (self.repo / "other.py").unlink()
        self.entry.write_bytes(b"x" * (policy.FILE + 1))
        with self.assertRaisesRegex(Problem, "FILE_LIMIT"):
            self.preview()
        (self.repo / "message.txt").unlink()
        with self.assertRaisesRegex(Problem, "MISSING_SOURCE"):
            source.select(self.repo, [], ["message.txt"])
        for i in range(5):
            (self.repo / f"f{i}.py").write_bytes(b"x" * policy.FILE)
        with self.assertRaisesRegex(Problem, "SOURCE_LIMIT"):
            source.select(self.repo, [], [f"f{i}.py" for i in range(5)])

    def test_reparse_and_concurrent_change(self):
        st = self.entry.stat()
        from types import SimpleNamespace

        link = SimpleNamespace(st_mode=st.st_mode, st_nlink=1, st_file_attributes=1024)
        with patch.object(Path, "lstat", return_value=link), self.assertRaises(Problem):
            policy.plain(self.entry)
        original = policy.plain

        def change(path, **kw):
            value = original(path, **kw)
            if path == self.entry:
                self.entry.write_bytes(b"drift")
            return value

        with (
            patch.object(policy, "plain", change),
            self.assertRaisesRegex(Problem, "INPUT_CHANGED"),
        ):
            policy.stable(self.entry, policy.FILE)

    def test_mutation_during_review_and_interrupted_freeze(self):
        self.preview()
        self.confirm.side_effect = lambda *_: self.entry.write_bytes(b"new")
        with self.assertRaisesRegex(Problem, "PREVIEW_CHANGED"):
            self.apply()
        self.confirm.side_effect = None
        self.preview()
        with patch.object(policy.os, "fsync", side_effect=FULL), self.assertRaises(OSError):
            self.apply()
        self.assertFalse(self.frozen.exists())
        self.assertFalse(ledger.runs(self.home))
        self.network.assert_not_called()

    def test_immutable_and_repeat_unknown(self):
        self.preview()
        self.network.side_effect = Problem("SSH_TIMEOUT", 4)
        result, status = self.apply()
        self.assertEqual(status, 4)
        self.assertEqual(result["run"]["execution"], "UNKNOWN")
        original = self.frozen.read_bytes()
        self.entry.write_bytes(b"changed")
        self.assertEqual(
            policy.unpack(self.d["manifest"], original)["main.py"],
            (EXAMPLES / "snapshot-project/main.py").read_bytes(),
        )
        self.assertTrue(self.apply()[0]["repeated"])
        self.network.assert_called_once()
        self.assertEqual(self.command("summary", self.run)["run"]["snapshot"], self.d["snapshot"])
        self.assertEqual(self.command("runs", "list")["runs"][0]["run_id"], self.run)

    def test_no_implicit_consent_or_connection(self):
        r = self.command("plan", "--snapshot", str(self.job))
        self.assertEqual(r["plan"]["connections"], 3)
        self.assertEqual(self.command("runner", "bundle", "--snapshot")["version"], "p03.1")
        self.assertFalse(self.command("runs", "list")["runs"])
        self.confirm.assert_not_called()
        self.network.assert_not_called()

    def test_v1_history_and_unknown_schema(self):
        self.assertEqual(len(bundle.archive()), 34612)
        self.assertEqual(
            H(bundle.archive()), "8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"
        )
        prior = []
        for terminal in (False, True):
            p = controller.plan(self.home, EXAMPLES / "existing-run.toml")
            key, _ = ledger.consume(self.home, p["plan"], p["plan_digest"])
            sub, _ = ledger.read_run(self.home, key)
            if terminal:
                spec = sub["spec"]
                events = []
                for kind, fields in [
                    (
                        "accepted",
                        dict(
                            boot=BOOT,
                            uid=spec["uid"],
                            executable_sha256=spec["executable_sha256"],
                            entry_sha256=spec["entry_sha256"],
                        ),
                    ),
                    ("supervisor", dict(uid=spec["uid"], pid=10, start=1)),
                    ("started", dict(uid=spec["uid"], pid=11, start=2)),
                    (
                        "exited",
                        dict(
                            code=0,
                            stdout_bytes=0,
                            stderr_bytes=0,
                            stdout_truncated=False,
                            stderr_truncated=False,
                        ),
                    ),
                ]:
                    events.append(evidence.event(sub, events, kind, **fields))
                ledger.record(
                    self.home,
                    key,
                    "reconcile",
                    dict(events=events, boot=BOOT, live=False, cancel_pending=False),
                )
            prior.append((p, ledger.view(self.home, key, events=True)))
        self.preview()
        ledger.consume(self.home, self.plan, self.digest)
        for plan, old in prior:
            self.assertEqual(ledger.view(self.home, old["run_id"], events=True), old)
            self.assertTrue(
                controller.apply(self.home, plan["plan"]["plan_id"], plan["plan_digest"])[0][
                    "repeated"
                ]
            )
        with ledger.transaction(self.home) as db:
            db.execute("PRAGMA user_version=2")
        with self.assertRaisesRegex(Problem, "LEDGER_VERSION"):
            ledger.runs(self.home)


class Durable(Fixture):
    def setUp(self):
        super().setUp()
        self.preview()
        ledger.consume(self.home, self.plan, self.digest)
        self.sub, state = ledger.read_run(self.home, self.run)
        proof = dict(
            **codec.reference(self.sub),
            at=codec.now(),
            snapshot=self.d["snapshot"],
            entry=self.d["entry"],
            input_digest=self.sub["input_digest"],
            cwd=self.sub["spec"]["cwd"],
            executable_sha256=self.sub["spec"]["executable_sha256"],
            work=H(b"w"),
            out=H(b"o"),
            stdout=H(b"1"),
            stderr=H(b"2"),
        )
        state.update(verified=proof, execution="SUCCEEDED")
        self.state = state
        self.save()
        self.cache = results.location(self.home, self.sub)
        self.file = self.cache / "stdout"

    def save(self):
        with ledger.transaction(self.home) as db:
            db.execute("UPDATE runs SET state=? WHERE id=?", (encode(self.state), self.run))

    def part(self, raw, offset=0, name="stdout", kind="log"):
        req = results.request(self.sub, kind, name, offset)
        chunk = raw[offset : offset + policy.BLOCK]
        return dict(
            **req,
            boot=BOOT,
            generation=H(b"1" if name == "stdout" else b"2"),
            size=len(raw),
            prefix=H(raw[: offset + len(chunk)]),
            sha256=H(raw),
            block=wire.block(offset, chunk),
        )

    def commit(self, part):
        return results.commit_log(self.home, self.run, "stdout", part)

    def test_proof_mismatch_and_protected_input(self):
        self.state["verified"]["snapshot"] = H(b"other")
        self.save()
        with self.assertRaisesRegex(Problem, "INPUT_CHANGED"):
            ledger.view(self.home, self.run)
        with self.assertRaisesRegex(Problem, "PROTECTED_FILE"):
            source.select(self.repo, ["main.py"], [], protected=(self.entry,))

    def test_artifact_seal_and_offline_integrity(self):
        p = self.d["artifacts"]

        def fetch(req):
            raw = b"xyz" if req["offset"] else b"abc"
            return {**self.part(raw, req["offset"], req["name"], "artifact"), **req}

        with self.assertRaisesRegex(Problem, "ARTIFACT_CHANGED"):
            results.retrieve(self.home, self.sub, p, "report.txt", fetch)
        self.assertFalse((self.cache / "artifacts/report.txt").exists())
        self.commit(self.part(b"hello"))
        self.file.write_bytes(b"other")
        summary = results.summary(self.home, self.run)["run"]
        self.assertEqual(summary["streams"]["stdout"]["status"], "LOCAL_UNVERIFIED")
        self.assertEqual(summary["execution"], "SUCCEEDED")

    def test_split_duplicate_and_torn_write(self):
        raw = b"x" * (policy.BLOCK - 1) + "水".encode()
        self.file.write_bytes(raw[:19])
        self.assertFalse(self.commit(self.part(raw)))
        with self.assertRaisesRegex(Problem, "GAP"):
            self.commit(self.part(raw))
        self.assertTrue(self.commit(self.part(raw, policy.BLOCK)))
        self.assertTrue(self.commit(self.part(raw, len(raw))))
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertFalse(ledger.view(self.home, self.run)["logs_synced"])

    def test_disk_full_and_cursor_rollback(self):
        raw = b"hello"
        with patch.object(results.os, "fsync", side_effect=FULL), self.assertRaises(OSError):
            self.commit(self.part(raw))
        with (
            patch.object(ledger, "audit", side_effect=sqlite3.OperationalError()),
            self.assertRaises(Problem),
        ):
            self.commit(self.part(raw))
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(ledger.view(self.home, self.run)["streams"], {})
        self.commit(self.part(raw))
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(ledger.view(self.home, self.run)["streams"]["stdout"]["offset"], 5)

    def test_corruption_truncation_generation_and_gaps(self):
        part = self.part(b"hello")
        for field in ("prefix", "sha256", "generation"):
            with self.assertRaises(Problem):
                self.commit(dict(part, **{field: H(b"bad")}))
        for change in (dict(offset=1), dict(length=0), dict(sha256=H(b"bad")), dict(base64="!")):
            with self.assertRaises(Problem):
                self.commit(dict(part, block={**part["block"], **change}))
        self.commit(part)
        for raw in (b"short", b"gone", b"jello!"):
            with self.assertRaises(Problem):
                self.commit(self.part(raw, 5))
        self.file.write_bytes(b"hell")
        with self.assertRaisesRegex(Problem, "GAP"):
            self.commit(self.part(b"hello", 5))
        results.failure(self.home, self.run, "sync", "stdout", "GAP")
        row = ledger.view(self.home, self.run)
        self.assertEqual(row["streams"]["stdout"]["status"], "GAP")
        self.assertFalse(row["logs_synced"])
        self.assertEqual(row["execution"], "SUCCEEDED")

    def test_terminal_output_loss_is_independent(self):
        self.state.update(
            output=dict(
                stdout_bytes=1, stderr_bytes=0, stdout_truncated=True, stderr_truncated=False
            )
        )
        self.save()
        self.commit(self.part(b"x"))
        results.commit_log(self.home, self.run, "stderr", self.part(b"", name="stderr"))
        row = ledger.view(self.home, self.run)
        self.assertTrue(row["streams"]["stdout"]["saved_complete"])
        self.assertFalse(row["logs_synced"])
        self.assertEqual(row["execution"], "SUCCEEDED")

    def test_artifact_mutation_and_limits(self):
        p = dict(paths=["report.txt"], count=1, file_bytes=32768, total_bytes=20000)
        for change in (
            dict(count=0),
            dict(file_bytes=policy.FILE + 1),
            dict(total_bytes=0),
            dict(paths=["../report.txt"]),
            dict(paths=["model.pt"]),
        ):
            with self.assertRaises(Problem):
                policy.policy({**p, **change})

        def fetch(req):
            raw = (b"y" if req["offset"] else b"x") * 18000
            return {**self.part(raw, req["offset"], req["name"], "artifact"), **req}

        for name in ("report.txt", "unexpected.txt"):
            with self.assertRaises(Problem):
                results.retrieve(self.home, self.sub, p, name, fetch)
        self.assertFalse((self.cache / "artifacts/report.txt").exists())
        self.assertFalse(ledger.view(self.home, self.run)["artifacts"])

    def test_wire_version_and_bounds(self):
        key = codec.identifier()
        for raw in (
            codec.frame(key, "hello", {}),
            b"x" * 65537,
            wire.frame(key, "hello", {}).replace(b'"payload":{}', b'"payload":1'),
        ):
            with self.assertRaises(Problem):
                wire.parse(raw)
        with self.assertRaises(Problem):
            wire.frame(
                key,
                "put",
                dict(submission=self.sub, descriptor=self.d, block=wire.block(0, b"x" * 65536)),
            )
