"""Run explicitly with ordinary Linux system Python. Only temporary fixtures."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
import conda_read as probe  # noqa: E402
import field_check  # noqa: E402

from labmoor import _probe  # noqa: E402
from labmoor.private import Problem  # noqa: E402


class ReadOnly(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.rel = "miniconda3/envs/sample"
        self.env = self.home / self.rel
        self.meta = self.env / "conda-meta"
        self.site = self.env / "lib/python3.11/site-packages"
        self.dist = self.site / "torch-1.2.dist-info"
        self.entry = self.site / "torch/__init__.py"
        self.bin = self.env / "bin"
        for p in (self.meta, self.dist, self.entry.parent, self.bin):
            p.mkdir(parents=True)
        (self.meta / "history").write_bytes(b"never return this")
        self.record("python", "3.11.9")
        self.record("pytorch", "1.2")
        self.file = self.dist / "METADATA"
        self.file.write_bytes(b"Name: torch\nVersion: 1.2\n\nprivate marker")
        self.entry.write_bytes(b"raise SystemExit(4)\n")
        self.exe = self.bin / "python3.11"
        self.exe.write_bytes(b"this is not an interpreter")
        self.exe.chmod(0o700)
        (self.bin / "python").symlink_to("python3")
        (self.bin / "python3").symlink_to("python3.11")
        (self.env / "lib/libpython3.11.so").symlink_to("/outside")
        for dest in (self.file, self.exe):
            os.link(dest, self.home / dest.name)
        (self.site / "example.pth").write_text("import sys; sys.exit(1)\n")

    def record(self, name, version):
        (self.meta / (name + ".json")).write_bytes(probe.encode(dict(name=name, version=version)))

    def sample(self, rel=None):
        with probe.home_dir(self.home) as fd:
            return probe.observe(fd, rel or self.rel)

    def test_links_and_stable_content(self):
        first = self.sample()
        self.assertEqual(first, self.sample())
        self.assertEqual(first["counts"], dict(conda=2, dist=1))
        self.assertEqual(first["selected"]["dist"]["torch"], "1.2")
        self.assertEqual(first["hardlinked_files"], 2)
        self.assertTrue(first["executable"]["hardlinked"])
        self.assertEqual(first["executable"]["hops"], 2)
        self.assertEqual(first["libpython"], "link-not-followed")
        self.assertNotIn(b"private marker", probe.encode(first))
        self.assertNotIn(b"never return", probe.encode(first))
        (self.home / "METADATA").write_bytes(b"Name: torch\nVersion: 1.2\n\nchanged")
        self.assertNotEqual(first["files_digest"], self.sample()["files_digest"])

    def test_reject_escape_and_interpreter_chain(self):
        for value in ("../tmp", "/tmp", "miniconda3/envs/..", self.rel + "/extra", "a;id"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.sample(value)
        link = self.bin / "python"
        for target in ("../python3.11", "/usr/bin/python3", "python", "./python3", "python3.12"):
            link.unlink()
            link.symlink_to(target)
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.sample()

    def test_metadata_link_and_directory_link(self):
        self.file.unlink()
        self.file.symlink_to(self.home / "METADATA")
        with self.assertRaises(ValueError):
            self.sample()
        alias = self.env.with_name("other")
        alias.symlink_to(self.env)
        with self.assertRaises(ValueError):
            self.sample("miniconda3/envs/other")

    def test_totals_and_directory_limit(self):
        with probe.home_dir(self.home) as fd:
            reader = probe.Observation(fd)
            reader.metadata_bytes = 16 * probe.MIB - 1
            with self.assertRaises(ValueError):
                reader.read(fd, "METADATA", "dist", 2 * probe.MIB, metadata=True)
            with patch.object(os, "scandir") as scan:
                scan.return_value.__enter__.return_value = [self.file] * 2049
                with self.assertRaises(ValueError):
                    probe.names(fd)

    def test_no_other_owner_or_world_writable_content(self):
        with probe.home_dir(self.home) as fd:
            with self.assertRaises(ValueError):
                probe.read_file(fd, "METADATA", os.getuid() + 1, 1024)
        self.file.chmod(0o666)
        with self.assertRaises(ValueError):
            self.sample()

    def test_bad_marker_and_module(self):
        self.entry.unlink()
        os.mkfifo(self.entry)
        with self.assertRaises(ValueError):
            self.sample()
        self.entry.unlink()
        self.entry.write_bytes(b"")
        (self.meta / "history").unlink()
        with self.assertRaisesRegex(probe.Unsupported, "conda"):
            self.sample()

    def test_budgets_and_malformed(self):
        self.file.write_bytes(b"Name: a\nName: b\nVersion: 2.0\n")
        with self.assertRaises(ValueError):
            self.sample()
        with self.file.open("wb") as f:
            f.truncate(2 * probe.MIB + 1)
        with self.assertRaises(ValueError):
            self.sample()
        (self.meta / "python.json").write_bytes(b'{"name":"python","name":"x"}')
        with self.assertRaises(ValueError):
            self.sample()

    def test_normalized_conflict(self):
        self.record("Torch", "1.3")
        self.record("test-lib", "1")
        self.record("test..lib", "1")
        row = self.sample()
        self.assertEqual((row["duplicates"], row["conflicts"]), (1, 1))

    def test_replacement_during_read(self):
        original = os.read

        def replace(fd, amount):
            data = original(fd, amount)
            if os.fstat(fd).st_ino == self.file.stat().st_ino:
                self.file.unlink()
                self.file.write_bytes(b"Name: torch\nVersion: 1.2\n")
            return data

        with patch.object(os, "read", side_effect=replace), self.assertRaises(ValueError):
            self.sample()

    def test_wire_and_interpreter(self):
        scope = dict(system=False, gpu=False, envs=[self.rel])
        with patch.dict(os.environ, HOME=str(self.home)):
            first = _probe.inspect(scope)
        initial = json.dumps(first).encode("ascii") + b"\n"
        self.assertEqual(field_check.initial(initial, scope, os.uname().machine), first)
        for noise in (b"banner\n", b" ", b"\n"):
            with self.assertRaises(Problem):
                field_check.initial(noise + initial, scope, os.uname().machine)
        raw = Path(probe.__file__).read_bytes()
        self.assertTrue(raw.isascii() and raw.endswith(b"\n") and b"\r" not in raw)
        cmd = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(raw.decode("ascii"))
        self.assertEqual(
            shlex.split(cmd),
            ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c", raw.decode("ascii")],
        )
        self.assertLess(len(cmd), 24000)
        with probe.home_dir(self.home) as fd:
            system = probe.system_identity(self.home, fd)
        req = dict(prefix=self.rel, system=system)
        packet = probe.encode(req)
        for data in (
            packet,
            probe.encode(dict(req, system="a" * 64)),
            probe.encode(dict(req, prefix=self.rel + "; echo bogus")),
            probe.encode(dict(req, action="anything")),
            packet + b"\n",
            b" " * 1025,
        ):
            proc = subprocess.run(
                ["/bin/sh", "-c", cmd],
                input=data,
                env={"HOME": str(self.home)},
                capture_output=True,
                timeout=20,
                shell=False,
            )
            self.assertEqual(proc.stderr, b"")
            if data != packet:
                self.assertEqual((proc.returncode, proc.stdout), (2, b""))
                continue
            self.assertEqual(proc.returncode, 0)
            result = json.loads(proc.stdout)
            utc = result["observed"]
            self.assertEqual(field_check.fingerprint(proc.stdout, packet, first, utc), result)
            for bad, request, at in (
                (proc.stdout, packet + b" ", utc),
                (proc.stdout, packet, utc + 61),
                (proc.stdout + b"\n", packet, utc),
                (probe.encode(dict(result, cpu_us=10_000_001)) + b"\n", packet, utc),
                (probe.encode(dict(result, fingerprint="0" * 64)) + b"\n", packet, utc),
            ):
                with self.assertRaises(Problem):
                    field_check.fingerprint(bad, request, first, at)
            first["environments"][0]["torch"] = "2.0"
            with self.assertRaisesRegex(Problem, "TORCH_DRIFT"):
                field_check.fingerprint(proc.stdout, packet, first, utc)
            self.assertEqual(probe.encode(result) + b"\n", proc.stdout)
            self.assertEqual(result["request"], probe.sha(packet))
            self.assertEqual(result["facts"], dict(system=system, **self.sample()))
            self.assertEqual(result["fingerprint"], probe.digest(["p04-field-v1", result["facts"]]))


if __name__ == "__main__":
    unittest.main()
