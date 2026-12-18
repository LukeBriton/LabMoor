"""Local transport checks, only starts the test interpreter."""

import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from field_capture import collect  # noqa: E402


class Capture(unittest.TestCase):
    def run_child(self, source, timeout=20):
        script = "import sys,time; data=sys.stdin.buffer.read(); " + source
        start = time.monotonic_ns()
        child = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", "-c", script],
            shell=False,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        meta, out, err = collect(child, b"hello", start, timeout)
        self.assertIsNotNone(child.poll())
        self.assertTrue(child.stdin.closed and child.stdout.closed and child.stderr.closed)
        self.assertTrue(meta["both"])
        return meta, out, err

    def test_dual_stream_and_exit(self):
        meta, out, err = self.run_child("sys.stdout.buffer.write(data)")
        self.assertEqual((out, err), (b"hello", b""))
        self.assertTrue(meta["accepted_transport"])
        for code in (0, 7):
            meta, out, err = self.run_child(
                f"sys.stdout.buffer.write(data); sys.stderr.write('noise'); sys.exit({code})"
            )
            self.assertEqual((out, err, meta["exit_code"]), (b"hello", b"noise", code))
            self.assertFalse(meta["accepted_transport"])
        meta, _, _ = self.run_child("sys.exit(255)")
        self.assertFalse(meta["accepted_transport"])

    def test_limits(self):
        for a, b in ((65536, 8192), (65537, 0), (0, 8193)):
            meta, out, err = self.run_child(
                f"sys.stdout.buffer.write(b'a'*{a}); sys.stderr.buffer.write(b'b'*{b})"
            )
            self.assertEqual((len(out), len(err)), (min(65536, a), min(8192, b)))
            self.assertEqual(meta["overflow"], a > 65536 or b > 8192)
            self.assertFalse(meta["accepted_transport"])

    def test_timeout(self):
        meta, _, _ = self.run_child("time.sleep(60)", 0.4)
        self.assertEqual(meta["problem"], "TIMEOUT")
        self.assertFalse(meta["accepted_transport"])


if __name__ == "__main__":
    unittest.main()
