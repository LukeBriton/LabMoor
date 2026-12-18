"""Offline, unprivileged Linux. No private inventory, actual SSH or operator approval."""

import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests"))

import cleanup_cpu as clean
import field_cpu as field
import residual_cpu as probe
import test_transport_evidence as pipes

from labmoor.execution import ledger


class Check(unittest.TestCase):
    def test_exact(self):
        self.trial(False)

    def test_drift(self):
        self.trial(True)

    def trial(self, drift):
        self.assertEqual(sys.platform, "linux")
        self.assertNotEqual(os.getuid(), 0)
        local = pipes.Evidence("test_real_cli_recorded_v2_pipe")
        self.addCleanup(local.doCleanups)
        local.setUp()
        local.test_real_cli_recorded_v2_pipe()
        home = local.base / "pipe"
        root = home / probe.RUNNER
        binding, _ = probe.identity(home, home.stat())
        install = dict(
            ok=True,
            stage="complete",
            sha256=field.PACKAGE,
            root=probe.entry(root.stat()),
            archive=probe.entry((root / probe.ARCHIVE).stat()),
        )
        sub, state = ledger.read_run(local.home, local.run)
        raw = field.packet(binding, install, sub, state)
        self.assertEqual(json.loads(raw)["directory_links"], [4, 3, 3, 2, 2])
        if root.stat().st_nlink == 1:
            # WSL fixture only. The field builder never substitutes observed link counts.
            raw = field.encode(dict(json.loads(raw), directory_links=[1] * 5)) + b"\n"
        cmd = field.command(raw)
        print(
            "stdin, command, zero template",
            len(raw),
            len(cmd),
            probe.sha((cmd[:-64] + "0" * 64).encode()),
        )

        def inspect(data):
            result = subprocess.run(
                shlex.split(cmd)[1:],
                env=dict(HOME=str(home), LC_ALL="C.UTF-8"),
                input=data,
                capture_output=True,
                check=True,
                timeout=20,
            )
            self.assertFalse(result.stderr)
            self.assertLessEqual(len(result.stdout), 8192)
            record = json.loads(result.stdout)
            self.assertEqual(field.encode(record) + b"\n", result.stdout)
            return record

        time.sleep(2)
        report = inspect(raw)
        self.assertTrue(report["ok"], (report["stage"], report["processes"]))
        self.assertEqual(len(report["objects"]), 16)
        self.assertEqual(len(report["hashes"]), 11)
        request = json.loads(raw)
        dirs, files, paths = clean.layout(vars(probe), request)
        approved = field.encode(dict(request=request, report=report, paths=paths)) + b"\n"
        script = clean.command(
            Path(probe.__file__).read_bytes(),
            Path(clean.__file__).read_bytes(),
            probe.sha(approved),
        )
        self.assertLessEqual(len(approved), 16384)
        self.assertTrue(home.is_relative_to(local.base))
        self.assertEqual(root.parent, home)

        def remove(data):
            result = subprocess.run(
                shlex.split(script)[1:],
                env=dict(HOME=str(home), LC_ALL="C.UTF-8"),
                input=data,
                capture_output=True,
                check=True,
                timeout=20,
            )
            self.assertFalse(result.stderr)
            self.assertLessEqual(len(result.stdout), 8192)
            record = json.loads(result.stdout)
            self.assertEqual(field.encode(record) + b"\n", result.stdout)
            return record

        self.assertEqual(remove(approved[:-1])["removed"], [])
        if drift:
            extra = root / "unapproved"
            extra.touch()
            refusal = remove(approved)
            self.assertFalse(refusal["ok"])
            self.assertEqual(refusal["removed"], [])
            self.assertTrue(extra.exists())
            self.assertEqual(len(list(root.rglob("*"))), 16)
            return
        expected = [label for label, _, _ in files + dirs[::-1]]
        self.assertEqual(len(expected), 16)
        done = remove(approved)
        self.assertTrue(done["ok"], done["stage"])
        self.assertEqual(done["verified"], probe.sha(field.encode(report) + b"\n"))
        self.assertEqual(done["removed"], expected)
        self.assertEqual(done["synced"], expected)
        self.assertEqual(done["observed"], dict.fromkeys(expected, "absent"))
        self.assertFalse(os.path.lexists(root))


if __name__ == "__main__":
    unittest.main()
