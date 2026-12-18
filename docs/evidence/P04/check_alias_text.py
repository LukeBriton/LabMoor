"""Link-only operation on temporary fixtures. Never resolve the target."""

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
import alias_text as a  # noqa: E402


class Link(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.alias = self.home / a.ALIAS
        s = self.home.stat()
        who = [os.getuid(), temp.name]
        self.req = dict(
            login=a.digest(who), home=a.digest([*who, s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)])
        )

    def test_link_never_opened_or_followed(self):
        text = "/outside/a; $x ' not a command"
        self.alias.symlink_to(text)
        original = os.open
        status = os.stat

        def guard(name, flags, **kw):
            self.assertIn(name, self.home.parts)
            self.assertEqual(flags, os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY)
            return original(name, flags, **kw)

        def nofollow(name, **kw):
            self.assertIn(name, (*self.home.parts, a.ALIAS))
            self.assertFalse(kw["follow_symlinks"])
            return status(name, **kw)

        with (
            patch.object(os, "open", side_effect=guard),
            patch.object(os, "stat", side_effect=nofollow),
        ):
            data = a.inspect(self.req, str(self.home))
        self.assertEqual(data["text"], text)

    def test_replacement(self):
        self.alias.symlink_to("/first")
        original = os.readlink

        def change(*args, **kwargs):
            result = original(*args, **kwargs)
            self.alias.rename(self.home / "old")
            self.alias.symlink_to("/second")
            return result

        with patch.object(os, "readlink", side_effect=change), self.assertRaises(ValueError):
            a.inspect(self.req, str(self.home))

    def test_refusals(self):
        self.alias.touch()
        with self.assertRaises(ValueError):
            a.inspect(self.req, str(self.home))
        for k in self.req:
            with (
                patch.object(os, "readlink", side_effect=AssertionError),
                self.assertRaises(ValueError),
            ):
                a.inspect(dict(self.req, **{k: "0" * 64}), str(self.home))
        self.alias.unlink()
        self.alias.symlink_to("abc\n")
        with self.assertRaises(ValueError):
            a.inspect(self.req, str(self.home))

    def test_command(self):
        self.alias.symlink_to("unopened")
        source = Path(a.__file__).read_bytes().decode("ascii")
        cmd = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(source)
        packet = a.encode(self.req)
        for data in (packet, packet + b"\n", a.encode(dict(self.req, path="..")), b"x" * 257):
            child = subprocess.run(
                ["/bin/sh", "-c", cmd],
                capture_output=True,
                input=data,
                timeout=20,
                env={"HOME": str(self.home)},
            )
            self.assertFalse(child.stderr)
            if data != packet:
                self.assertEqual((child.returncode, child.stdout), (2, b""))
                continue
            self.assertEqual(child.returncode, 0)
            now = int(time.time())
            obj = a.verify(child.stdout, self.req, os.getuid(), now)
            self.assertEqual(obj["text"], "unopened")
            for bad in (
                child.stdout + b"\n",
                a.encode(dict(obj, observed=0)) + b"\n",
                a.encode(dict(obj, text="x")) + b"\n",
            ):
                with self.assertRaises(ValueError):
                    a.verify(bad, self.req, os.getuid(), now)


if __name__ == "__main__":
    unittest.main()
