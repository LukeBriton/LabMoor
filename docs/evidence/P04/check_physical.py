"""Synthetic compatibility candidate. No connection or inventory access."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import check_conda_read  # noqa: E402
import conda_read  # noqa: E402
import path_diagnosis as diag  # noqa: E402
import physical_prefix  # noqa: E402


class Physical(unittest.TestCase):
    def setUp(self):
        fixture = check_conda_read.ReadOnly()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.physical = fixture.home / "miniconda3"
        self.prefix = fixture.env
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.alias = self.home / "miniconda3"
        self.alias.symlink_to(self.physical)
        self.scope = dict(
            logical=fixture.rel,
            physical_base=str(self.physical),
            home=diag.digest(diag.identity(self.home.stat())),
            transitions=[],
        )
        self.approved = diag.digest(self.scope)
        self.mnt = patch.object(diag, "mount_id", return_value=12)
        self.mount = self.mnt.start()
        self.addCleanup(self.mnt.stop)
        self.fd = os.open(self.home, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.addCleanup(os.close, self.fd)

    def sample(self, chain=None):
        return physical_prefix.observe(self.fd, self.scope, self.approved, expected_chain=chain)

    def test_old_refusal_and_separate_read(self):
        with self.assertRaises(ValueError):
            conda_read.observe(self.fd, self.scope["logical"])
        with patch.object(os, "scandir", side_effect=AssertionError):
            first = self.sample()
        self.assertIsNone(first["facts"])
        result = self.sample(first["chain"])
        self.assertEqual(result["facts"]["counts"], dict(conda=2, dist=1))
        self.assertEqual(result["facts"]["hardlinked_files"], 2)
        self.assertNotIn(str(self.physical), str(result))

    def test_identity_and_approval_drift(self):
        first = self.sample()
        with patch.object(conda_read.Observation, "inspect", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                self.sample("a" * 64)
            self.alias.rename(self.home / "prior")
            self.alias.symlink_to(self.physical)
            with self.assertRaises(ValueError):
                self.sample(first["chain"])
            self.scope["logical"] = "miniconda3/envs/different"
            with self.assertRaises(ValueError):
                self.sample()

    def test_no_unapproved_or_nested_target(self):
        self.alias.unlink()
        self.alias.symlink_to("/unapproved")
        with patch.object(diag, "pin", side_effect=AssertionError), self.assertRaises(ValueError):
            self.sample()
        self.alias.unlink()
        extra = self.physical.parent / "extra"
        extra.symlink_to(self.physical)
        self.alias.symlink_to(extra)
        self.scope["physical_base"] = str(extra)
        self.approved = diag.digest(self.scope)
        with self.assertRaises(ValueError):
            self.sample()

    def test_no_implicit_normalization(self):
        for value in ("/", "../base", "/tmp/../any", "/tmp//base", "/tmp/base/", "/tmp/x\n"):
            scope = dict(self.scope, physical_base=value)
            with self.assertRaises(ValueError):
                physical_prefix.components(scope, diag.digest(scope))

    def test_mount_boundary(self):
        self.mount.side_effect = [12, 13]
        with self.assertRaises(ValueError):
            self.sample()

    def test_wrong_home_before_link_access(self):
        self.scope["home"] = "0" * 64
        self.approved = diag.digest(self.scope)
        with (
            patch.object(os, "readlink", side_effect=AssertionError),
            self.assertRaises(ValueError),
        ):
            self.sample()

    def test_no_relative_alias(self):
        self.alias.unlink()
        self.alias.symlink_to(os.path.relpath(self.physical, self.home))
        with patch.object(diag, "pin", side_effect=AssertionError), self.assertRaises(ValueError):
            self.sample()

    def test_only_search_on_traversed_component(self):
        self.physical.chmod(0o100)
        try:
            chain = self.sample()["chain"]
            self.assertEqual(self.sample(chain)["facts"]["counts"]["conda"], 2)
        finally:
            self.physical.chmod(0o700)

    def test_deny_metadata_without_read(self):
        path = self.prefix / "conda-meta"
        path.chmod(0o100)
        try:
            chain = self.sample()["chain"]
            with self.assertRaises(conda_read.Unsupported):
                self.sample(chain)
        finally:
            path.chmod(0o700)

    def test_mid_read_retarget(self):
        def replace(*args):
            self.alias.unlink()
            self.alias.symlink_to("/outside")
            return {}

        first = self.sample()
        with patch.object(conda_read.Observation, "inspect", side_effect=replace):
            with self.assertRaises(ValueError):
                self.sample(first["chain"])


if __name__ == "__main__":
    unittest.main()
