"""Offline Gate C handshake vectors. No real inventory, terminal confirmation or SSH."""

import hashlib
import os
import runpy
import subprocess
import unittest
from pathlib import Path

from labmoor.execution import bundle, codec

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "docs/evidence/P02/hello_audit.py"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@unittest.skipIf((ROOT / "PKG-INFO").exists() and not AUDIT.exists(), "No records in sdist")
class HelloEvidence(unittest.TestCase):
    def setUp(self):
        self.checks = runpy.run_path(str(AUDIT))
        self.key = "46c715dd-8f40-4277-85d0-c3ab1f0a37a3"
        self.boot = "d902b22c-b744-49e1-9166-86539783b2fc"
        self.request = codec.frame(self.key, "hello", {})
        self.package = bundle.build()
        self.command = bundle.command(self.package["runner"])

    def test_frame(self):
        self.assertEqual(self.package["bytes"], 34612)
        self.assertEqual(len(self.request), 127)
        check = self.checks["check_request"]
        self.assertEqual(check(self.request), self.key)
        for raw in (
            self.request + b"\n",
            self.request[:-1],
            self.request.replace(b"hello", b"other"),
            self.request.replace(b'"protocol_version":1', b'"protocol_version":2'),
            self.request.replace(b"8f40-4277", b"8f40-1277"),
            codec.frame(self.key, "hello", {"extra": 1}),
        ):
            with self.assertRaises(ValueError):
                check(raw)

    def test_launch(self):
        argv = ["ssh", "example.invalid", self.command]
        self.assertEqual(len(argv[-1].encode()), 781)
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ProgramData") if k in os.environ}
        env.update(LC_ALL="C", SSH_ASKPASS_REQUIRE="never")
        digest = sha(self.checks["encode"](argv))
        line = subprocess.list2cmdline(argv)
        check = self.checks["check_launch"]
        check(argv, digest, (None, line, None, env))
        for args in (
            (None, line + " ", None, env),
            ("other", line, None, env),
            (None, line, None, env | {"EXTRA": "1"}),
        ):
            with self.assertRaises(ValueError):
                check(argv, digest, args)
        with self.assertRaises(ValueError):
            check(argv, "0" * 64, (None, line, None, env))

    def test_private_identity_and_response(self):
        payload = dict(
            uid=1001, boot=self.boot, version=self.package["version"], runner=self.package["runner"]
        )
        reply = codec.frame(self.key, "hello", payload, reply=True)
        dispatch = dict(
            request_id=self.key,
            size=len(self.request),
            request_sha256=sha(self.request),
            command_sha256=sha(self.command.encode()),
        )
        process = dict(
            started=True, exit_code=0, elapsed_ns=123, size=len(reply), response_sha256=sha(reply)
        )
        output = dict(ok=True, schema_version=1, **payload)
        verify = self.checks["verify_result"]
        verify(dispatch, process, output, 1001, self.boot)
        for first, second, third in (
            ({"request_id": self.boot}, {}, {}),
            ({"command_sha256": "0" * 64}, {}, {}),
            ({}, {"exit_code": 255}, {}),
            ({}, {"started": False}, {}),
            ({}, {"response_sha256": sha(reply.replace(b"hello", b"other"))}, {}),
            ({}, {"response_sha256": sha(reply.replace(b"null", b'"UNKNOWN"'))}, {}),
            (
                {},
                {"response_sha256": sha(codec.frame(self.boot, "hello", payload, reply=True))},
                {},
            ),
            ({}, {}, {"uid": 1002}),
            ({}, {}, {"boot": self.key}),
            ({}, {}, {"version": "p02.0"}),
            ({}, {}, {"runner": "0" * 64}),
        ):
            with self.assertRaises(ValueError):
                verify(dispatch | first, process | second, output | third, 1001, self.boot)
