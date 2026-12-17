"""G2 qualification with synthetic G1 evidence and disposable Linux directories."""

import hashlib
import json
import os
import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/evidence/P02"
EXE = "/usr/bin/python3.12"


@unittest.skipUnless(
    sys.platform == "linux"
    and os.getuid() != 0
    and sys.version_info[:2] == (3, 12)
    and Path(EXE).is_file()
    and (DOCS / "cleanup.py").is_file(),
    "Unprivileged local Linux 3.12 qualification fixture",
)
class Cleanup(unittest.TestCase):
    def setUp(self):
        fixture = runpy.run_path(str(ROOT / "tests/test_residual.py"))["Inventory"]()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.home = fixture.home
        self.probe = runpy.run_path(str(DOCS / "residual.py"))
        self.helper = runpy.run_path(str(DOCS / "cleanup.py"))
        with patch.dict(os.environ, HOME=str(self.home)):
            self.report = dict(ok=False, stage="input", objects={}, hashes={}, processes={})
            self.probe["inventory"](fixture.request, self.report)
            self.report["ok"] = True
        self.assertTrue(self.report["ok"])
        paths = {"home": Path(".")}
        for label, parent, name in self.helper["layout"](self.probe, fixture.request):
            paths[label] = paths[parent] / name
        del paths["home"]
        self.names = {k: p.as_posix() for k, p in paths.items()}
        self.data = dict(request=fixture.request, report=self.report, paths=self.names)
        self.result = dict(ok=False, removed=[], observed={})
        self.raw = self.probe["encode"](self.data) + b"\n"
        self.cmd = self.helper["command"](
            (DOCS / "residual.py").read_bytes(),
            (DOCS / "cleanup.py").read_bytes(),
            hashlib.sha256(self.raw).hexdigest(),
        )
        self.other = self.home / "other owner's 文件"
        self.other.write_bytes(b"untouched")

    def invoke(self, raw=None):
        run = subprocess.run(
            ["/bin/sh", "-c", self.cmd],
            input=self.raw if raw is None else raw,
            env=dict(HOME=str(self.home), LC_ALL="C.UTF-8"),
            capture_output=True,
            timeout=20,
            check=True,
        )
        self.assertEqual(run.stderr, b"")
        self.assertLessEqual(len(run.stdout), 8192)
        report = json.loads(run.stdout)
        self.assertEqual(run.stdout, self.probe["encode"](report) + b"\n")
        self.assertEqual(self.other.read_bytes(), b"untouched")
        return report

    def unchanged(self):
        return [(p, self.probe["snapshot"](p.lstat())) for p in sorted(self.home.rglob("*"))]

    def reject(self, raw=None):
        prior = self.unchanged()
        result = self.invoke(raw)
        self.assertFalse(result["ok"])
        self.assertEqual(result["removed"], [])
        self.assertEqual(self.unchanged(), prior)

    def test_exact_command_and_final_absence(self):
        result = self.invoke()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stage"], "complete")
        self.assertEqual(result["removed"], list(reversed(self.names)))
        self.assertEqual(result["observed"], dict.fromkeys(self.names, "absent"))
        self.assertEqual(list(self.home.iterdir()), [self.other])
        self.reject()  # A consumed inventory cannot remove anything again.

    def test_input_pin(self):
        self.reject(self.raw.replace(b'"account"', b'"unknown"'))
        self.reject(self.raw + b"\n")

    def test_same_content_replaced_inode(self):
        p = self.home / self.names["script"]
        tmp = self.home / "replacement"
        tmp.write_bytes(p.read_bytes())
        tmp.chmod(0o600)
        tmp.replace(p)
        self.reject()

    def test_receipt_claim_drift(self):
        p = self.home / self.names["cancel-receipt"]
        body = json.loads(p.read_bytes())
        body["claim"] = "2" * 64
        p.write_bytes(self.probe["encode"](body))
        self.reject()

    def test_extra_member(self):
        (self.home / self.names["lost-ack"] / "extra").touch()
        self.reject()

    def test_link_substitution(self):
        p = self.home / self.names["cancel-stderr"]
        p.unlink()
        p.symlink_to(self.other)
        self.reject()

    def test_unresolved_process(self):
        with (
            patch.dict(os.environ, HOME=str(self.home)),
            patch.dict(self.probe["inventory"].__globals__, process=lambda saved: "present"),
            self.assertRaises(ValueError),
        ):
            self.helper["clean"](self.probe, self.data, self.result)
        self.assertFalse(self.result["removed"])

    def test_wrong_account_and_paths(self):
        for field in ("account", "paths"):
            with self.subTest(field=field):
                data = self.data.copy()
                if field == "account":
                    data["request"] = dict(data["request"], account="0" * 64)
                else:
                    data["paths"] = dict(self.names, marker="../outside")
                with patch.dict(os.environ, HOME=str(self.home)), self.assertRaises(ValueError):
                    self.helper["clean"](self.probe, data, self.result)
                self.assertFalse(self.result["removed"])

    def test_unexpected_member_during_removal(self):
        unlink = os.unlink
        extra = self.home / self.names["cancel"] / "new"

        def interfere(name, *, dir_fd):
            unlink(name, dir_fd=dir_fd)
            extra.touch()

        with (
            patch.dict(os.environ, HOME=str(self.home)),
            patch.object(os, "unlink", side_effect=interfere),
            self.assertRaises(ValueError),
        ):
            self.helper["clean"](self.probe, self.data, self.result)
        self.assertEqual(self.result["removed"], ["marker"])
        self.assertTrue(extra.is_file())

    def test_partial_failure(self):
        unlink = os.unlink
        calls = []

        def fail_second(name, *, dir_fd):
            calls.append(name)
            if len(calls) == 2:
                raise PermissionError
            return unlink(name, dir_fd=dir_fd)

        with (
            patch.dict(os.environ, HOME=str(self.home)),
            patch.object(os, "unlink", side_effect=fail_second),
            self.assertRaises(PermissionError),
        ):
            self.helper["clean"](self.probe, self.data, self.result)
        self.assertEqual(calls, ["cancel", "stderr"])
        self.assertEqual(self.result["removed"], ["marker"])
        self.assertEqual(self.result["stage"], "remove-cancel-stderr")
        expected = dict.fromkeys(self.names, "matched")
        expected["marker"] = "absent"
        self.assertEqual(self.result["observed"], expected)
        self.assertEqual(self.other.read_bytes(), b"untouched")


if __name__ == "__main__":
    unittest.main()
