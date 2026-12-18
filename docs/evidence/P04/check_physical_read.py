"""Ordinary-user Linux fixtures. The successful paths inject mount IDs on WSL 1."""

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import check_conda_read  # noqa: E402
import conda_read  # noqa: E402
import physical_read as p  # noqa: E402
import physical_result as result  # noqa: E402


class Field(unittest.TestCase):
    def setUp(self):
        f = check_conda_read.ReadOnly()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.base = f.home
        shutil.copytree(self.base / "miniconda3/envs", self.base / "envs", symlinks=True)
        self.root = self.base / "envs/sample"
        self.bin = self.root / "bin"
        self.meta = self.root / "conda-meta"
        self.site = self.root / "lib/python3.11/site-packages"
        self.entry = self.site / "torch/__init__.py"
        self.dist = self.site / "torch-1.2.dist-info/METADATA"
        os.link(self.dist, self.base / "peer")
        os.link(self.bin / "python3.11", self.base / "binary")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.link = self.home / "miniconda3"
        self.link.symlink_to(self.base)
        self.mnt = patch.object(p, "mount", return_value=10)
        self.mount = self.mnt.start()
        self.addCleanup(self.mnt.stop)
        s = self.home.stat()
        who = [os.getuid(), str(self.home)]
        with conda_read.home_dir(self.home) as fd:
            system = conda_read.system_identity(self.home, fd)
            self.assertEqual(system, p.system_identity(str(self.home), fd))
        self.scope = dict(
            logical=f.rel,
            base=str(self.base),
            boundary="optional-first-only",
            system=system,
            login=p.digest(who),
            alias=p.digest(p.stamp(self.link.lstat())),
            home=p.digest([*who, s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)]),
        )

    def packet(self, step="chain", chain=p.ZERO):
        return p.encode(dict(step=step, chain=chain, scope=self.scope))

    def sample(self, first=None, prior=None):
        step = "compare" if prior else ("observe" if first else "chain")
        data = self.packet(step, first["chain"] if first else p.ZERO)
        req = p.parse(data)
        obj = p.inspect(req, str(self.home))
        utc = int(time.time())
        raw = (
            p.encode(dict(**obj, request=p.digest(req), observed=utc, cpu_us=1, peak_kib=1)) + b"\n"
        )
        return result.validate(raw, data, utc, first, prior)

    def test_independent_observations_and_scope(self):
        with patch.object(os, "scandir", side_effect=AssertionError):
            first = self.sample()
        second = self.sample(first)
        third = self.sample(first, second)
        self.assertEqual(second["facts"], third["facts"])
        facts = second["facts"]
        self.assertEqual(facts["counts"], {"conda": 2, "dist": 1})
        self.assertEqual(facts["hardlinked_files"], 2)
        self.assertEqual(facts["executable"]["hops"], 2)
        self.assertEqual(facts["libpython"], "link-not-followed")
        self.assertEqual(set(facts["modules"]), {"torch"})
        for text in (str(self.home), str(self.base), "private marker", "never return"):
            self.assertNotIn(text, str(third))

    def test_approved_first_mount_optional(self):
        root = os.stat("/").st_ino
        self.mount.side_effect = lambda fd: 1 if os.fstat(fd).st_ino == root else 2
        first = self.sample()
        self.assertTrue(first["boundary"])
        self.mount.side_effect = None
        with self.assertRaisesRegex(p.Refusal, "chain"):
            self.sample(first)

    def test_unapproved_mount_including_files(self):
        first = self.sample()
        for name in (
            self.base,
            self.root,
            self.meta / "history",
            self.site,
            self.bin / "python",
            self.dist,
            self.entry,
            self.root / "lib/libpython3.11.so",
        ):
            ino = name.lstat().st_ino
            self.mount.side_effect = lambda fd: 11 if os.fstat(fd).st_ino == ino else 10
            with self.subTest(name=name.name), self.assertRaises(ValueError):
                self.sample(first)

    def test_mount_drift_at_recheck(self):
        first = self.sample()
        recheck = p.Tree.recheck

        def change(tree, *args):
            self.mount.side_effect = lambda fd: (
                99 if os.fstat(fd).st_ino == self.dist.stat().st_ino else 10
            )
            recheck(tree, *args)

        with patch.object(p.Tree, "recheck", change), self.assertRaisesRegex(p.Refusal, "recheck"):
            self.sample(first)

    def test_only_enumerated_dirs_require_read(self):
        for folder in (self.base, self.root, self.bin, self.site / "torch"):
            folder.chmod(0o100)
            self.addCleanup(folder.chmod, 0o700)
        self.sample(self.sample())
        self.meta.chmod(0o100)
        self.addCleanup(self.meta.chmod, 0o700)
        first = self.sample()
        with self.assertRaisesRegex(p.Refusal, "conda"):
            self.sample(first)
        self.root.chmod(0o400)
        self.addCleanup(self.root.chmod, 0o700)
        with self.assertRaisesRegex(p.Refusal, "physical"):
            self.sample()

    def test_new_alias_or_wrong_identity(self):
        for k in ("system", "login", "home", "alias", "base"):
            with patch.dict(self.scope, {k: "/tmp/wrong" if k == "base" else "1" * 64}):
                with self.assertRaisesRegex(p.Refusal, "login"):
                    self.sample()
        self.link.rename(self.home / "moved")
        self.link.symlink_to(self.base)
        with self.assertRaisesRegex(p.Refusal, "login"):
            self.sample()

    def test_links_at_root_or_under(self):
        first = self.sample()
        self.entry.unlink()
        self.entry.symlink_to(self.dist)
        with self.assertRaisesRegex(p.Refusal, "module"):
            self.sample(first)
        self.root.with_name("extra").symlink_to("sample")
        self.scope["logical"] = "miniconda3/envs/extra"
        with self.assertRaisesRegex(p.Refusal, "physical"):
            self.sample()

    def test_alias_and_file_change_during_observation(self):
        for path in (self.link, self.dist, self.bin / "python", self.site):
            with self.subTest(path=path.name):
                first = self.sample()
                original = p.Observation.inspect

                def change(*args):
                    data = original(*args)
                    if path == self.site:
                        (path / "unexpected").touch()
                    elif path.is_symlink():
                        dest = os.readlink(path)
                        path.rename(path.with_name("saved"))
                        path.symlink_to(dest)
                    else:
                        path.write_bytes(path.read_bytes() + b"!")
                    return data

                with (
                    patch.object(p.Observation, "inspect", change),
                    self.assertRaisesRegex(p.Refusal, "recheck"),
                ):
                    self.sample(first)
                self.scope["alias"] = p.digest(p.stamp(self.link.lstat()))

    def test_interpreter_escape(self):
        name = self.bin / "python"
        for target in ("../python", "/usr/bin/python3", "python3.10", "python"):
            name.unlink()
            name.symlink_to(target)
            with self.assertRaisesRegex(p.Refusal, "interpreter"):
                self.sample(self.sample())

    def test_marker_and_binding(self):
        first = self.sample()
        with self.assertRaisesRegex(p.Refusal, "chain"):
            self.sample(dict(first, chain="1" * 64))
        marker = self.meta / "history"
        marker.unlink()
        marker.symlink_to("python.json")
        with self.assertRaisesRegex(p.Refusal, "marker"):
            self.sample()

    def test_duplicate_conflicting_and_oversized(self):
        for key, version, reason in (("PyTorch", "1.2", "duplicate"), ("TORCH", "1.3", "conflict")):
            (self.meta / "extra.json").write_bytes(p.encode(dict(name=key, version=version)))
            with self.assertRaisesRegex(p.Refusal, reason):
                self.sample(self.sample())
        (self.meta / "extra.json").write_bytes(b'{"name":"x","name":"y"}')
        with self.assertRaisesRegex(p.Refusal, "conda"):
            self.sample(self.sample())
        (self.meta / "extra.json").unlink()
        with self.dist.open("wb") as f:
            f.truncate(2 * p.MIB + 1)
        with self.assertRaisesRegex(p.Refusal, "dist"):
            self.sample(self.sample())

    def test_static_drift_even_when_chain_matches(self):
        first = self.sample()
        second = self.sample(first)
        (self.base / "peer").write_bytes(self.dist.read_bytes() + b"!")
        changed = self.sample(first)
        self.assertNotEqual(second["fingerprint"], changed["fingerprint"])
        with self.assertRaises(ValueError):
            self.sample(first, second)

    def test_response_rejections(self):
        first = self.sample()
        second = self.sample(first)
        packet = self.packet("observe", first["chain"])
        now = second["observed"]
        for fields in (
            dict(cpu_us=True),
            dict(extra=None),
            dict(peak_kib=300000),
            dict(observed=now - 61),
            dict(fingerprint=p.ZERO),
            dict(request=p.ZERO),
            dict(boundary=0),
        ):
            with self.assertRaises(ValueError):
                result.validate(p.encode(dict(second, **fields)) + b"\n", packet, now, first)
        for fields in (
            dict(modules={"outside": p.ZERO}),
            dict(counts={}),
            dict(hardlinked_files=0),
            dict(metadata_bytes=100000000),
            dict(content_bytes=1),
        ):
            with self.assertRaises(ValueError):
                result.facts(dict(second["facts"], **fields))
        for noise in (b" ", b"\n", b"x" * 8193):
            with self.assertRaises(ValueError):
                result.validate(noise + p.encode(second) + b"\n", packet, now, first)

    def test_exact_command_and_denials(self):
        source = Path(p.__file__).read_bytes().decode("ascii")
        cmd = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(source)
        self.assertLess(len(cmd), 24000)
        self.assertEqual(shlex.split(cmd)[-1], source)
        good = self.packet()
        for field, value in (
            ("base", "relative"),
            ("base", "/tmp/../x"),
            ("logical", "miniconda3/envs/.."),
            ("base", "/x/abc;id"),
            ("boundary", "other"),
        ):
            with patch.dict(self.scope, {field: value}), self.assertRaises(ValueError):
                p.parse(self.packet())
        for data in (good + b"\n", b" " * 2049, self.packet("observe"), self.packet("other"), good):
            proc = subprocess.run(
                ["/bin/sh", "-c", cmd],
                input=data,
                env={"HOME": str(self.home)},
                capture_output=True,
                timeout=20,
            )
            self.assertFalse(proc.stderr)
            if data != good:
                self.assertEqual((proc.returncode, proc.stdout), (2, b'{"refused":"input"}\n'))
            elif proc.returncode == 2:
                self.assertFalse(Path(f"/proc/{os.getpid()}/fdinfo").is_dir())
                self.assertEqual(json.loads(proc.stdout), {"refused": "login"})
            else:
                self.assertEqual(proc.returncode, 0)
                result.validate(proc.stdout, good, int(time.time()))


if __name__ == "__main__":
    unittest.main()
