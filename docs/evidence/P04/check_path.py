"""Ordinary-user Linux fixtures. No SSH, host inventory or real environments."""

import errno
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
import path_diagnosis as diag  # noqa: E402
import path_result  # noqa: E402

from labmoor import _probe  # noqa: E402
from labmoor.private import Problem  # noqa: E402


class Diagnosis(unittest.TestCase):
    def setUp(self):
        self.assertNotEqual(os.getuid(), 0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.rel = "miniconda3/envs/fixture"
        self.prefix = self.base / self.rel
        self.meta = self.prefix / "conda-meta"
        self.marker = self.meta / "history"
        self.meta.mkdir(parents=True)
        self.marker.touch()
        s = self.base.stat()
        anchor = [os.getuid(), str(self.base)]
        self.req = dict(
            login=diag.digest(anchor),
            home=diag.digest([*anchor, s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)]),
            prefix=self.rel,
        )

    def run_case(self, reason, index, *, mount=lambda fd: 7):
        with (
            patch.object(diag, "mount_id", side_effect=mount),
            patch.object(os, "scandir", side_effect=AssertionError),
            patch.object(os, "listdir", side_effect=AssertionError),
            patch.object(os, "readlink", side_effect=AssertionError),
        ):
            result = diag.inspect(self.req, str(self.base))
        self.assertEqual((result["reason"], result["index"]), (reason, index))
        result.update(
            request=diag.digest(self.req), observed=int(time.time()), cpu_us=1, peak_kib=1
        )
        self.verify(result)
        return result

    def verify(self, result):
        return path_result.validate(
            diag.encode(result) + b"\n",
            diag.encode(self.req),
            len(self.base.parts) - 1,
            int(time.time()),
        )

    def test_normal_and_gate(self):
        result = self.run_case("NORMAL", 5)
        parents = [self.prefix.parent.parent, self.prefix.parent, self.prefix]
        self.assertEqual(
            result["prefix"], diag.digest([self.rel, [diag.identity(p.stat()) for p in parents]])
        )
        for bad in [
            dict(index=4),
            dict(error=13),
            dict(prefix=None),
            dict(request="0" * 64),
            dict(checks=[]),
            dict(observed=0),
            dict(peak_kib=1 << 21),
            dict(reason="SYMLINK"),
        ]:
            with self.assertRaises(Problem):
                self.verify({**result, **bad})
        result["checks"][2]["read"] = False
        with self.assertRaises(Problem):
            self.verify(result)

    def test_home_mismatch(self):
        for key in ("home", "login"):
            with patch.dict(self.req, {key: "f" * 64}):
                self.run_case("HOME_MISMATCH", 0)

    def test_prefix_missing_and_wrong_kind(self):
        self.req["prefix"] = "miniconda3/envs/absent"
        self.run_case("MISSING_PREFIX", 3)
        (self.base / self.req["prefix"]).touch()
        self.run_case("NOT_DIRECTORY", 3)

    def test_links_stop_before_target(self):
        first = self.prefix.parent / "link"
        first.symlink_to(self.prefix)
        self.req["prefix"] = "miniconda3/envs/link"
        self.run_case("SYMLINK", 3)
        self.req["prefix"] = self.rel
        self.marker.unlink()
        self.marker.symlink_to("missing")
        self.run_case("SYMLINK", 5)

    def test_metadata_and_history(self):
        self.marker.unlink()
        self.run_case("MISSING_HISTORY", 5)
        os.mkfifo(self.marker)
        self.run_case("HISTORY_NOT_REGULAR", 5)
        self.marker.unlink()
        self.meta.rmdir()
        self.run_case("MISSING_METADATA", 4)
        self.meta.touch()
        self.run_case("NOT_DIRECTORY", 4)

    def test_traverse_without_read(self):
        self.prefix.chmod(0o100)
        try:
            self.assertTrue(self.marker.is_file())
            self.assertFalse(_probe.conda_marker(str(self.base), self.rel))
            result = self.run_case("READ_DENIED", 3)
            self.assertIs(result["checks"][-1]["search"], True)
            self.assertIs(result["checks"][-1]["read"], False)
        finally:
            self.prefix.chmod(0o700)

    def test_no_traversal(self):
        for mode in (0o400, 0):
            self.meta.chmod(mode)
            try:
                result = self.run_case("SEARCH_DENIED", 4)
                self.assertIs(result["checks"][-1]["read"], bool(mode))
            finally:
                self.meta.chmod(0o700)

    def test_mount_change(self):
        sequence = iter([1, 2, 1])
        self.run_case("MOUNT_BOUNDARY", 1, mount=lambda fd: next(sequence))
        seq = iter([1] * 6 + [2] + [1] * 5)
        self.run_case("MOUNT_CHANGED", 5, mount=lambda fd: next(seq))
        self.run_case("MOUNT_UNKNOWN", 0, mount=OSError(errno.ENOENT, "unavailable"))

    def test_fdinfo_parser(self):
        sample = self.base / "fdinfo"
        real_open = os.open

        def provide(path, flags):
            self.assertEqual(path, f"/proc/{os.getpid()}/fdinfo/91")
            self.assertEqual(flags, os.O_RDONLY | os.O_NOFOLLOW)
            return real_open(sample, flags)

        line = b"mnt_id:\t817\n"
        for value in [line, line * 2, b"", b"mnt_id: 2x\n", line + b"a" * 4096]:
            sample.write_bytes(b"pos:\t0\n" + value)
            with patch.object(os, "open", side_effect=provide):
                if value == line:
                    self.assertEqual(diag.mount_id(91), 817)
                else:
                    with self.assertRaises(OSError):
                        diag.mount_id(91)

    def test_replacement_during_walk(self):
        original = diag.permissions

        def change(parent, name, fd):
            if name == "conda-meta":
                self.marker.rename(self.meta / "old")
                self.marker.touch()
            return original(parent, name, fd)

        with patch.object(diag, "permissions", side_effect=change):
            self.run_case("IDENTITY_CHANGED", 4)

    def test_bounded_error(self):
        with patch.object(diag, "lookup", side_effect=OSError(errno.EIO, "secret")):
            result = self.run_case("OS_ERROR", 2 - len(self.base.parts))
        self.assertEqual(result["error"], errno.EIO)
        self.assertNotIn(b"secret", diag.encode(result))

    def test_no_unapproved_path(self):
        for name in (
            "../any",
            "/root",
            "miniconda3/envs/..",
            self.rel + "/more",
            self.rel + ";cmd",
            self.rel + "\n",
            self.rel + "'",
            self.rel + "\u2603",
        ):
            with self.assertRaises(ValueError):
                diag.request(diag.encode(dict(self.req, prefix=name)))

    def test_exact_shell_command(self):
        raw = Path(diag.__file__).read_bytes()
        self.assertTrue(raw.isascii() and b"\r" not in raw and raw.endswith(b"\n"))
        cmd = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(raw.decode())
        self.assertEqual(
            shlex.split(cmd), ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c", raw.decode()]
        )
        packet = diag.encode(self.req)
        for data in (
            packet,
            packet + b"\n",
            diag.encode(dict(self.req, prefix=self.rel + ";id")),
            b"x" * 1025,
        ):
            proc = subprocess.run(
                ["/bin/sh", "-c", cmd],
                input=data,
                capture_output=True,
                timeout=20,
                env=dict(HOME=str(self.base)),
                shell=False,
            )
            self.assertEqual(proc.stderr, b"")
            if data != packet:
                self.assertEqual((proc.returncode, proc.stdout), (2, b""))
                continue
            self.assertEqual(proc.returncode, 0)
            obj = json.loads(proc.stdout)
            self.assertEqual(self.verify(obj), obj)
            self.assertEqual(diag.encode(obj) + b"\n", proc.stdout)
            if Path(f"/proc/{os.getpid()}/fdinfo").is_dir():
                self.assertEqual(obj["reason"], "NORMAL")
            else:
                self.assertEqual(obj["reason"], "MOUNT_UNKNOWN")


if __name__ == "__main__":
    unittest.main()
