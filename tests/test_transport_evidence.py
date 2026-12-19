"""Bounded SSH evidence with local children, disposable inventories and no network."""

import base64
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from test_production import CPU

from labmoor import cli, state, transport
from labmoor.execution import bundle, codec, ledger, runtime
from labmoor.private import Problem, decode, encode, write
from labmoor.scheduling import authority, queue, recovery
from labmoor.snapshot import policy, wire

bounded = transport.bounded
capture = transport.capture
run_client = transport._run


def child(program):
    return [sys.executable, "-I", "-S", "-B", "-c", "import sys;" + program]


class CaptureTests(unittest.TestCase):
    def test_preserve_raw_noise_and_legacy_api(self):
        args = child(
            "sys.stdin.buffer.read();sys.stdout.buffer.write(b'good');sys.stderr.buffer.write(b'private')"
        )
        result = capture(args, b"input")
        self.assertEqual(
            (result.stdout, result.stderr, result.returncode), (b"good", b"private", 0)
        )
        self.assertNotIn("private", repr(result))
        with self.assertRaisesRegex(Problem, "UNEXPECTED_STDERR"):
            result.checked()
        self.assertEqual(bounded(args, b"input"), b"good")

    def test_error_streams_and_exit(self):
        result = capture(child("sys.stdout.write('out');sys.stderr.write('err');sys.exit(17)"), b"")
        self.assertEqual((result.stdout, result.stderr, result.returncode), (b"out", b"err", 17))
        with self.assertRaisesRegex(Problem, "PROBE_UNAVAILABLE"):
            result.checked()

    def test_exact_independent_limits(self):
        result = capture(child("sys.stdout.write('o'*65536);sys.stderr.write('e'*8192)"), b"")
        self.assertEqual(result.outcome, "UNEXPECTED_STDERR")
        self.assertEqual((len(result.stdout), len(result.stderr)), (65536, 8192))
        self.assertFalse(result.stdout_overflow or result.stderr_overflow)

    def test_independent_overflow(self):
        for name, size in (("stdout", 65536), ("stderr", 8192)):
            result = capture(child(f"sys.{name}.buffer.write(b'x'*{size + 1})"), b"")
            self.assertEqual(result.outcome, "OUTPUT_LIMIT")
            self.assertEqual(result.stdout_overflow, name == "stdout")
            self.assertEqual(result.stderr_overflow, name == "stderr")
            self.assertEqual(len(getattr(result, name)), size)
            self.assertIsNotNone(result.returncode)

    def test_timeout_reaps_only_owned_client(self):
        with patch.object(transport.subprocess, "Popen", wraps=subprocess.Popen) as start:
            result = capture(child("import time;time.sleep(15)"), b"", timeout=0.2)
        self.assertEqual(result.outcome, "SSH_TIMEOUT")
        self.assertIsNotNone(result.returncode)
        self.assertEqual(start.call_count, 1)
        self.assertFalse(start.call_args.kwargs["shell"])

    def test_missing_windows_client_environment_never_quarantines_a_host(self):
        with (
            patch.object(transport.os, "name", "nt"),
            patch.dict(os.environ, {}, clear=True),
            patch.object(transport.subprocess, "Popen") as start,
        ):
            result = capture(["ssh"], b"")
        start.assert_not_called()
        self.assertEqual(result.outcome, "SSH_UNAVAILABLE")
        self.assertIsNone(result.returncode)

    def test_start_failure_is_not_an_empty_response(self):
        with patch.object(transport.subprocess, "Popen", side_effect=OSError):
            result = capture(["missing"], b"")
        self.assertEqual(result.outcome, "SSH_UNAVAILABLE")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (None, None, None))

    def test_missing_pipe_is_not_success(self):
        class Broken(io.BytesIO):
            def read(self, *args):
                raise OSError

        with patch.object(transport.subprocess, "Popen") as start:
            proc = start.return_value
            proc.stdout, proc.stderr, proc.stdin = io.BytesIO(b"ok"), Broken(), io.BytesIO()
            proc.returncode = 0
            result = capture(["local"], b"")
        self.assertEqual(result.outcome, "INCOMPLETE_RESPONSE")
        self.assertIsNone(result.stderr)
        with self.assertRaisesRegex(Problem, "INCOMPLETE_RESPONSE"):
            result.checked()

    def test_evidence_scope_is_single_use_and_resets(self):
        args = child("sys.stdout.write('ok')")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            with transport.recording(home, dict(operation="test")):
                self.assertEqual(bounded(args, b""), b"ok")
                with self.assertRaisesRegex(Problem, "TRANSPORT_CONFLICT"):
                    bounded(args, b"")
            self.assertEqual(bounded(args, b""), b"ok")
            self.assertEqual(len(list((home / "transport").iterdir())), 1)


class Evidence(CPU):
    def setUp(self):
        super().setUp()
        # Keep the production byte facade and actual child/pipe logic.
        self.client.side_effect = bounded
        self.noise = None
        self.failure = None
        self.bad = None
        self.link = self.enterContext(patch.object(transport, "_run", side_effect=self.local))

    def local(self, args, payload, timeout, *, request_limit):
        if request_limit == 4096:
            self.assertEqual(decode(payload), self.scope)
            op = "system"
            reply = encode(decode(self.cache.read_bytes())["data"]) + b"\n"
        else:
            op = wire.parse(payload)["operation"]
            if op == "hello" and not self.show()["attempts"]:
                reply = wire.frame(
                    wire.parse(payload)["request_id"],
                    op,
                    dict(
                        version=policy.VERSION,
                        runner=authority.RUNNER,
                        boot=self.peer.boot,
                        uid=1001,
                    ),
                    reply=True,
                )
            else:
                reply = self.transport(args, payload, request_limit=request_limit)
        if op == self.bad:
            reply = reply[:-1]
        err = b"sensitive text" if op == self.noise else b""
        rc = 255 if op == self.failure else 0
        args = child(
            f"sys.stdin.buffer.read();sys.stdout.buffer.write({reply!r});"
            f"sys.stderr.buffer.write({err!r});sys.exit({rc})"
        )
        return run_client(args, payload, timeout, request_limit=request_limit)

    def command(self, *args, expected=0):
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = cli.main(["--home", str(self.home), *args, "--json"])
        self.assertNotIn("sensitive text", stream.getvalue())
        self.assertNotIn(base64.b64encode(b"sensitive text").decode(), stream.getvalue())
        self.assertEqual(code, expected, stream.getvalue())
        return json.loads(stream.getvalue())

    def records(self):
        records = []
        for path in (self.home / "transport").glob("*.json"):
            data = decode(path.read_bytes())
            for name in ("stdout", "stderr"):
                stream = data[name]
                raw = base64.b64decode(stream["base64"], validate=True)
                self.assertEqual(stream["bytes"], len(raw))
                self.assertEqual(stream["sha256"], policy.hash_bytes(raw))
            records.append(data)
        return sorted(records, key=lambda row: row["context"].get("ordinal", 0))

    def test_cli_exact_charges_and_terminal_echo(self):
        self.cap["connections"] = 11
        self.ready()
        self.command("cpu", "apply", self.run, "--confirm", self.digest)
        self.assertEqual(self.show()["phase"], "SUCCEEDED")
        for op in ("reconcile", "sync", "artifacts"):
            self.command("cpu", op, self.run, "--attempt", self.attempt)
        records = self.records()
        self.assertEqual([r["context"]["ordinal"] for r in records], list(range(1, 12)))
        self.assertEqual(
            [r["context"]["operation"] for r in records],
            "hello put submit hello reconcile hello pull pull hello pull pull".split(),
        )
        for row, call in zip(records, self.link.call_args_list, strict=True):
            self.assertEqual(row["stdin_sha256"], policy.hash_bytes(call.args[1]))
            self.assertEqual(row["context"]["attempt_id"], self.attempt)
            self.assertEqual(
                (row["outcome"], row["exit_status"], row["stderr"]["bytes"]), ("OK", 0, 0)
            )
            self.assertTrue(row["launched"] and row["client_pid"] > 0 and row["stdin_complete"])
        self.assertEqual(self.held(), 0)
        self.assertEqual(recovery.status(self.home, self.run)["connections_charged"], 11)
        self.assertEqual(self.link.call_count, 11)

    def test_noise_before_submit_holds_preparation(self):
        self.ready()
        self.noise = "put"
        result = self.command("cpu", "apply", self.run, "--confirm", self.digest, expected=5)
        self.assertEqual(result["error"]["code"], "UNEXPECTED_STDERR")
        self.assertEqual(self.show()["phase"], "PREPARING")
        record = self.records()[-1]
        self.assertEqual((record["outcome"], record["exit_status"]), ("UNEXPECTED_STDERR", 0))
        self.assertEqual(base64.b64decode(record["stderr"]["base64"]), b"sensitive text")
        self.assertEqual(self.held(), 1)
        self.assertEqual(self.peer.ops, ["hello", "put"])

    def test_noise_after_submit_requires_original_recovery(self):
        self.ready()
        self.noise = "submit"
        with self.assertRaisesRegex(Problem, "UNEXPECTED_STDERR"):
            self.apply()
        self.assertEqual(self.apply()["phase"], "IN_FLIGHT")
        self.assertEqual(self.held(), 1)
        self.noise = None
        self.assertEqual(self.operation("reconcile")["phase"], "SUCCEEDED")
        self.assertEqual(self.peer.ops.count("submit"), 1)
        self.assertEqual(len(self.records()), 5)

    def test_malformed_reply_charged_before_decode(self):
        self.ready()
        self.bad = "submit"
        with self.assertRaisesRegex(Problem, "INVALID_MESSAGE"):
            self.apply()
        self.assertEqual(self.show()["phase"], "IN_FLIGHT")
        self.assertEqual(self.records()[-1]["outcome"], "OK")
        self.assertEqual(recovery.status(self.home, self.run)["connections_charged"], 3)

    def test_exhausted_recovery_no_partial_or_extension(self):
        self.cap["connections"] = 4
        self.ready()
        self.noise = "submit"
        with self.assertRaises(Problem):
            self.apply()
        self.grant()
        with self.assertRaisesRegex(Problem, "CONNECTION_LIMIT"):
            self.operation("reconcile")
        self.cap["connections"] = 5
        with self.assertRaisesRegex(Problem, "REPLAN_REQUIRED"):
            self.grant()
        self.assertEqual(len(self.records()), 3)
        self.assertEqual(self.show()["phase"], "IN_FLIGHT")
        self.assertEqual(self.held(), 1)

    def test_trust_failure_quarantines_with_evidence(self):
        self.ready()
        self.failure = "hello"
        with self.assertRaisesRegex(Problem, "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"):
            self.apply()
        self.assertTrue(state.record_path(self.home, self.host, "unverified").exists())
        self.assertEqual(self.records()[0]["exit_status"], 255)
        self.assertEqual(self.link.call_count, 1)

    def test_recording_failure_does_not_submit(self):
        self.ready()
        with patch.object(transport, "_save", side_effect=OSError):
            with self.assertRaisesRegex(Problem, "TRANSPORT_EVIDENCE"):
                self.apply()
        self.assertEqual(self.peer.ops, ["hello"])
        self.assertEqual(recovery.status(self.home, self.run)["connections_charged"], 1)

    def test_endpoint_replaced_during_handshake_approval(self):
        def change(*_):
            changed = replace(self.host, address="changed.invalid")
            write(self.home / "inventory.json", dict(version=1, hosts=[asdict(changed)]))

        self.confirm.side_effect = change
        self.command(
            "runner", "inspect", "--host", "demo", "--snapshot", "--record-transport", expected=3
        )
        self.assertFalse(self.link.called)

    def test_inspection_and_system_probe_share_transport(self):
        self.command("runner", "inspect", "--host", "demo", "--snapshot", "--record-transport")
        with patch.object(transport, "client", return_value=Path(sys.executable)):
            self.command("doctor", "--host", "demo", "--refresh", "--record-transport")
        self.assertEqual(
            sorted(r["context"]["operation"] for r in self.records()), ["hello", "system"]
        )
        self.assertEqual(self.link.call_count, 2)

    def test_reconcile_conflicting_terminal_fact_rejected(self):
        self.ready()
        self.apply()
        self.peer.answer["events"][-1]["event_id"] = codec.identifier()
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            self.operation("reconcile")
        self.assertEqual(ledger.view(self.home, self.run)["execution"], "SUCCEEDED")
        self.assertEqual(self.peer.ops.count("submit"), 1)
        self.assertEqual(self.held(), 0)

    @unittest.skipUnless(
        sys.platform == "linux" and os.getuid() != 0, "ordinary Linux evidence pipe"
    )
    def test_real_cli_recorded_v2_pipe(self):
        self.entry.write_bytes(
            b'from pathlib import Path\nPath("out/result.txt").write_bytes(b"ok\\n")\nprint("ok")\n'
        )
        subprocess.run(
            ["git", "add", "main.py"], cwd=self.source, check=True, capture_output=True, timeout=10
        )
        declaration = self.path.read_text(encoding="utf8")
        self.path.write_text(
            declaration.replace('"demo","other"', '"demo"')
            .replace('argv=["a;b"]', "argv=[]")
            .replace("max_attempts=2", "max_attempts=1")
            .replace("memory_mib=100", "memory_mib=128")
            .replace("max_age_seconds=120", "max_age_seconds=300"),
            encoding="utf8",
        )
        body = queue.preview(self.home, self.path)
        self.assertEqual(
            body["plan"]["input"]["source"]["snapshot"],
            "114bb3a431de63c0687c70658acb8092e08b6eb2029d60718d58089c8141a95d",
        )
        self.run = queue.enqueue(self.home, body["plan"]["plan_id"], body["plan_digest"])["run_id"]
        remote = self.base / "pipe"
        remote.mkdir(mode=0o700)
        install, archive = bundle.installation(snapshot=True)
        result = subprocess.run(
            shlex.split(install)[1:],
            input=archive,
            timeout=12,
            env=dict(HOME=str(remote), LC_ALL="C.UTF-8"),
            capture_output=True,
            check=True,
        )
        self.assertEqual(result.stdout.decode().strip(), authority.RUNNER)
        exe = Path("/usr/bin/python3").resolve()
        self.cap.update(
            remote_home=str(remote),
            uid=os.getuid(),
            boot=runtime.boot(),
            executable=str(exe),
            executable_sha256=policy.hash_bytes(exe.read_bytes()),
            connections=13,
        )
        popen = subprocess.Popen

        def pipe(args, **opts):
            self.assertEqual(
                args, [*transport.client_args(self.host), bundle.command(authority.RUNNER)]
            )
            opts["env"]["HOME"] = str(remote)
            return popen(shlex.split(args[-1])[1:], **opts)

        self.link.side_effect = run_client
        write(self.file, self.cap)
        self.command("cpu", "authorize", self.run, str(self.file))
        plan = self.command("cpu", "plan", self.run)
        attempt = plan["plan"]["attempt_id"]
        self.entry.unlink()
        with patch.object(transport.subprocess, "Popen", side_effect=pipe):
            self.command("cpu", "apply", self.run, "--confirm", plan["plan_digest"])
            for _ in range(2):
                time.sleep(1)
                reply = self.command("cpu", "reconcile", self.run, "--attempt", attempt)
                if reply["phase"] == "SUCCEEDED":
                    break
            self.assertEqual(reply["phase"], "SUCCEEDED")
            streams = self.command("cpu", "sync", self.run, "--attempt", attempt)["run"]["streams"]
            artifacts = self.command("cpu", "artifacts", self.run, "--attempt", attempt)["run"][
                "artifacts"
            ]
        for part in (streams["stdout"], artifacts["result.txt"]):
            self.assertEqual(Path(part["path"]).read_bytes(), b"ok\n")
        self.assertEqual(Path(streams["stderr"]["path"]).read_bytes(), b"")
        records = self.records()
        self.assertIn(len(records), (11, 13))
        self.assertEqual(len(records), recovery.status(self.home, self.run)["connections_charged"])
        self.assertTrue(
            all(
                r["outcome"] == "OK"
                and r["exit_status"] == 0
                and r["stderr"]["bytes"] == 0
                and r["command_bytes"] == 781
                for r in records
            )
        )
        self.assertEqual([r["context"]["operation"] for r in records].count("submit"), 1)
