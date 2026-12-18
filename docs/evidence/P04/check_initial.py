"""Reproduce ambiguous P01 results on Linux without SSH or package imports."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
import field_check  # noqa: E402

from labmoor import _probe  # noqa: E402
from labmoor.private import Problem  # noqa: E402


class Initial(unittest.TestCase):
    def test_unavailable_is_not_an_absence_proof(self):
        self.assertNotEqual(os.getuid(), 0)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp):
            scope = dict(system=False, gpu=False, envs=["sample"])
            root = Path(tmp) / "sample"
            folder = root / "conda-meta"
            marker = folder / "history"

            def probe():
                return json.dumps(_probe.inspect(scope)).encode("ascii") + b"\n"

            def rejected(value):
                data = json.loads(value)
                self.assertEqual(set(data["environments"][0].values()), {None})
                with self.assertRaises(Problem):
                    field_check.initial(value, scope, os.uname().machine)

            absent = probe()
            rejected(absent)
            folder.mkdir(parents=True)
            self.assertEqual(probe(), absent)
            private = Path(tmp) / "untouched"
            private.write_bytes(b"private")
            marker.symlink_to(private)
            self.assertEqual(probe(), absent)
            marker.unlink()
            marker.write_bytes(b"present")
            positive = field_check.initial(probe(), scope, os.uname().machine)
            self.assertEqual(positive["environments"][0]["kind"], "conda")
            folder.chmod(0)
            try:
                self.assertEqual(probe(), absent)
            finally:
                folder.chmod(0o700)
            alias = Path(tmp) / "alias"
            alias.symlink_to(root)
            scope["envs"] = ["alias"]
            self.assertEqual(probe(), absent)
            self.assertEqual(private.read_bytes(), b"private")

    def test_mismatched_architecture_is_independent(self):
        data = dict(
            version=1,
            os="Linux",
            arch="x86_64",
            environments=[
                dict(kind="conda", python=None, torch=None, torch_cuda=None, cuda_runtime=None)
            ],
        )
        with self.assertRaises(Problem):
            field_check.initial(
                json.dumps(data).encode() + b"\n",
                dict(system=False, gpu=False, envs=["sample"]),
                "aarch64",
            )


if __name__ == "__main__":
    unittest.main()
