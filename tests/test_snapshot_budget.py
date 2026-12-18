"""Check actual encoded requests, receipts and response limits without any SSH."""

import json
from unittest.mock import patch

from test_snapshot import Fixture

from labmoor.execution import codec, ledger
from labmoor.private import Problem, encode
from labmoor.snapshot import policy, wire, worker


def literal(items):
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))


def proof(sub, d):
    return dict(
        **codec.reference(sub),
        snapshot=d["snapshot"],
        entry=d["entry"],
        input_digest=sub["input_digest"],
        cwd=sub["spec"]["cwd"],
        at=codec.now(),
        executable_sha256=sub["spec"]["executable_sha256"],
        work="a" * 64,
        out="b" * 64,
        stdout="c" * 64,
        stderr="d" * 64,
    )


class Budget(Fixture):
    def test_large_real_preview_and_last_full_block(self):
        # Exactly 64 files, 1 MiB and 16384 canonical manifest bytes.
        letter = "\U00020000"
        entry = letter * 44 + ".py"
        data = b"#" * policy.BLOCK
        names = [entry] + [f"{i:02d}" + "水" * 18 + ".py" for i in range(63)]
        files = [dict(path=name, bytes=len(data), sha256=policy.hash_bytes(data)) for name in names]
        manifest = dict(version=1, files=files, bytes=policy.TOTAL)
        extra = 16384 - len(encode(manifest))
        self.assertGreater(extra, 0)
        for i in range(1, 64):
            n = min(80, extra)
            names[i] = "x" * n + names[i]
            extra -= n
        for name in names:
            (self.repo / name).write_bytes(data)
        self.git("add", "--", *names)
        artifacts = [str(i) + letter * 43 + "abc.txt" for i in range(8)]
        template = (
            self.job.read_text("utf8")
            .replace('entry = "main.py"', f'entry = "{entry}"')
            .replace('["main.py", "helper.py"]', literal(names))
            .replace('["message.txt"]', "[]")
            .replace('["report.txt"]', literal(artifacts))
            .replace("count = 1", "count = 8")
            .replace("file_bytes = 4096", "file_bytes = 262144")
            .replace("total_bytes = 4096", "total_bytes = 1048576")
            .replace("output_bytes = 65536", "output_bytes = 8388608")
            .replace("seconds = 30", "seconds = 86400")
            .replace("grace_seconds = 2", "grace_seconds = 30")
        )
        args = ["\U0001f680" * 512, "水" * 512, 'a"\\'] + ["x"] * 61
        self.job.write_text(template.replace('["1"]', literal(args)), encoding="utf8")
        self.preview()
        # Fill the remainder of the spec with multi-byte JSON escapes and ASCII.
        space = 12288 - len(encode(self.plan["spec"]))
        repeat, remainder = divmod(space, 12)
        self.assertTrue(0 < repeat < 512)
        args[-2] += "\U0001f680" * repeat
        args[-1] += "a" * remainder
        self.job.write_text(template.replace('["1"]', literal(args)), encoding="utf8")
        self.preview()
        self.assertEqual(len(encode(self.plan["spec"])), 12288)
        self.assertEqual(len(encode(self.d["manifest"])), 16384)
        self.assertEqual(self.plan["connections"], 66)
        self.assertGreater(len(encode(self.d)), 21000)
        self.assertLessEqual(len(encode(self.d)), 21504)
        raw = data * len(names)
        # Check requests after a real local freeze and approval consumption.
        self.network.side_effect = Problem("SSH_TIMEOUT", 4)
        self.assertEqual(self.apply()[1], 4)
        self.assertEqual(self.frozen.read_bytes(), raw)
        sub, _ = ledger.read_run(self.home, self.run)
        key = codec.identifier()
        self.assertEqual(len(wire.frame(key, "submit", sub)), 13020)
        self.assertEqual(len(encode(sub)), 12894)
        part = wire.block(len(raw) - len(data), raw[-len(data) :])
        payload = dict(submission=sub, descriptor=self.d, block=part)
        request = wire.frame(key, "put", payload)
        self.assertEqual(wire.parse(request)["payload"], payload)
        self.assertEqual(len(request), 888 + 21848 + 12288 + len(encode(self.d)))
        self.assertEqual(len(request), 56333)
        self.assertLessEqual(len(request), 56528)
        self.assertLessEqual(len(encode(dict(submission=sub, descriptor=self.d))), 34427)
        args[3] += "x"
        self.job.write_text(template.replace('["1"]', literal(args)), encoding="utf8")
        with self.assertRaises(Problem):
            self.preview()
        self.network.assert_called_once()

    def test_full_frame_rejected_before_consumption(self):
        self.entry.write_bytes(b"#" * (policy.BLOCK + 1))
        self.preview()
        # Fault injection only. Current valid field limits never reach the real cap.
        with patch.object(codec, "FRAME_LIMIT", 20000), self.assertRaises(Problem):
            self.apply()
        self.network.assert_not_called()
        self.assertEqual(ledger.runs(self.home), [])
        self.assertIsNone(ledger.preview(self.home, self.plan["plan_id"], self.digest)[2])
        self.network.side_effect = Problem("SSH_TIMEOUT", 4)
        self.assertEqual(self.apply()[1], 4)
        self.assertTrue(self.apply()[0]["repeated"])
        self.network.assert_called_once()

    def test_escaped_proof_and_response_envelopes(self):
        # Each directory component is below Linux NAME_MAX in UTF-8.
        home = "/" + "/".join(["\U0001f680" * 60] * 6)
        self.job.write_text(
            "\n".join(
                f'remote_home = "{home}"' if line.startswith("remote_home") else line
                for line in self.job.read_text("utf8").splitlines()
            ),
            encoding="utf8",
        )
        self.preview()
        ledger.consume(self.home, self.plan, self.digest)
        sub, _ = ledger.read_run(self.home, self.run)
        verified = proof(sub, self.d)
        wire.verify_proof(sub, self.d, verified)
        raw = encode(verified)
        self.assertEqual(len(raw), 5185)
        path = self.home / "verified.json"
        path.write_bytes(raw)
        self.assertEqual(worker.proof_for(self.home), verified)
        path.write_bytes(b"x" * (worker.PROOF_LIMIT + 1))
        with self.assertRaisesRegex(Problem, "FILE_LIMIT"):
            worker.proof_for(self.home)
        # Over-estimate every event by using the largest payload for all 16 slots.
        event = dict(
            schema_version=1,
            event_id=codec.identifier(),
            sequence=16,
            at=codec.now(),
            **codec.reference(sub),
            kind="signal_unverified",
            payload=dict(
                boot=codec.identifier(),
                uid=2**32 - 2,
                executable_sha256="0" * 64,
                entry_sha256="f" * 64,
            ),
        )
        self.assertLess(len(encode(event)), 640)
        events = [event] * 16
        receipt = dict(events=events, submission=sub, claim="0" * 64)
        self.assertLess(len(encode(receipt)), 24000)
        key = codec.identifier()
        result = dict(
            events=events,
            live=False,
            cancel_pending=False,
            boot=codec.identifier(),
            verified=verified,
            log=dict(stream="stdout", offset=8388608, base64="/" * 21848),
        )
        self.assertLess(len(wire.frame(key, "logs", result, reply=True)), 41000)
        data = {"text": ""}
        data["text"] = "a" * (65536 - len(wire.frame(key, "pull", data, reply=True)))
        response = wire.frame(key, "pull", data, reply=True)
        self.assertEqual(len(response), 65536)
        self.assertEqual(wire.parse(response, (key, "pull"))["payload"], data)
        data["text"] += "x"
        with self.assertRaises(Problem):
            wire.frame(key, "pull", data, reply=True)
        with self.assertRaises(Problem):
            wire.parse(response + b"\n", (key, "pull"))
        with self.assertRaises(Problem):
            codec.parse(response, (key, "pull"))
