"""Reproduce the ambiguous Batch IV refusal. Temporary fixtures only."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import check_physical_read as fixtures  # noqa: E402
import physical_read as p  # noqa: E402


class Stop(unittest.TestCase):
    def setUp(self):
        self.field = fixtures.Field()
        self.field.setUp()
        self.addCleanup(self.field.doCleanups)

    def refused(self):
        original = p.status
        inspected = []

        def trace(fd, name):
            inspected.append(name)
            return original(fd, name)

        with (
            patch.object(p, "status", trace),
            patch.object(p.Observation, "inspect") as deep,
            patch.object(os, "scandir") as scan,
            self.assertRaises(p.Refusal) as halted,
        ):
            self.field.sample()
        packet = p.encode(dict(refused=halted.exception.args[0])) + b"\n"
        self.assertEqual(packet, b'{"refused":"physical"}\n')
        self.assertNotIn("conda-meta", inspected)
        self.assertNotIn("history", inspected)
        deep.assert_not_called()
        scan.assert_not_called()

    def test_missing_suffix(self):
        self.field.scope["logical"] = "miniconda3/envs/absent"
        self.refused()

    def test_nested_link(self):
        self.field.root.with_name("indirect").symlink_to("sample")
        self.field.scope["logical"] = "miniconda3/envs/indirect"
        self.refused()

    def test_no_search(self):
        self.field.root.chmod(0o400)
        self.addCleanup(self.field.root.chmod, 0o700)
        self.refused()

    def test_writable_by_others(self):
        self.field.root.chmod(0o702)
        self.addCleanup(self.field.root.chmod, 0o700)
        self.refused()

    def test_mount_below_first(self):
        inode = self.field.root.stat().st_ino
        self.field.mount.side_effect = lambda fd: 11 if os.fstat(fd).st_ino == inode else 10
        self.refused()


if __name__ == "__main__":
    unittest.main()
