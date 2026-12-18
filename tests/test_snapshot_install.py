"""P03 qualification payloads. Only an inert archive under a disposable Linux HOME."""

import hashlib
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from labmoor.execution import bundle, runtime
from labmoor.private import encode

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/evidence/P03"
DIGEST = "aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def command(name):
    raw = (DOCS / name).read_bytes()
    return "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(raw.decode("ascii"))


def binding(report):
    h, exe = report["home_metadata"], report["interpreter"]
    return sha(
        encode(
            [
                report["uid"],
                report["boot"],
                report["home"],
                h["device"],
                h["inode"],
                h["mode"],
                report["system_python"],
                report["system_path"],
                exe["sha256"],
                exe["device"],
                exe["inode"],
                exe["size"],
                exe["mode"],
            ]
        )
    ).encode("ascii")


class Identities(unittest.TestCase):
    def test_candidate_bytes(self):
        raw = bundle.archive(snapshot=True)
        self.assertEqual((len(raw), sha(raw)), (57461, DIGEST))
        self.assertEqual(
            sha(bundle.command(DIGEST).encode()),
            "d8ab0502b87a916ac9ee572223529a7a6de035b3cd995e63e05c2e6314a12538",
        )

    @unittest.skipIf((ROOT / "PKG-INFO").exists() and not DOCS.exists(), "repository payloads only")
    def test_commands(self):
        for file, size, digest in (
            (
                "preflight.py",
                5606,
                "1d412e5d2abec82e9bd63036c3921923be446cf1a821ae8fd16b5f3288ccaa2f",
            ),
            (
                "first_install.py",
                6444,
                "e21e901b1bc6970f8b25a82c35be1d8577b9c55617d551456fccab218a22354e",
            ),
        ):
            cmd = command(file)
            self.assertEqual((len(cmd), sha(cmd.encode())), (size, digest))
            self.assertEqual(
                shlex.split(cmd),
                [
                    "exec",
                    "/usr/bin/python3",
                    "-I",
                    "-S",
                    "-B",
                    "-c",
                    (DOCS / file).read_bytes().decode("ascii"),
                ],
            )


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0, "ordinary Linux user required")
@unittest.skipIf((ROOT / "PKG-INFO").exists() and not DOCS.exists(), "repository payloads only")
class FirstInstall(unittest.TestCase):
    def invoke(self, file, raw=b""):
        p = subprocess.run(
            ["/bin/sh", "-c", command(file)],
            input=raw,
            capture_output=True,
            check=True,
            timeout=10,
            env=dict(HOME=str(self.home), LC_ALL="C.UTF-8"),
        )
        self.assertFalse(p.stderr)
        self.assertLessEqual(len(p.stdout), 8192)
        report = json.loads(p.stdout)
        self.assertEqual(encode(report) + b"\n", p.stdout)
        return report

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.runner = self.home / runtime.ROOT
        self.archive = self.runner / (DIGEST + ".pyz")
        self.package = bundle.archive(snapshot=True)
        report = self.invoke("preflight.py")
        self.assertTrue(report["runner_root_absent"])
        self.assertTrue(report["home_access"] and all(report["interfaces"].values()))
        self.assertEqual(report["home_metadata"]["inode"], self.home.stat().st_ino)
        self.assertEqual(
            report["interpreter"]["sha256"], sha(Path("/usr/bin/python3").read_bytes())
        )
        self.assertFalse(list(self.home.iterdir()))
        self.request = binding(report) + self.package
        self.assertEqual(len(self.request), 57525)

    def test_exclusive_and_readback(self):
        result = self.invoke("first_install.py", self.request)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stage"], "complete")
        self.assertEqual(result["created"], ["root", "archive"])
        self.assertEqual(result["synced"], ["archive", "root", "home"])
        self.assertEqual(
            (result["input_bytes"], result["written"], result["read_bytes"]), (57525, 57461, 57461)
        )
        self.assertEqual((result["sha256"], result["links"]), (DIGEST, 1))
        self.assertEqual(list(self.home.iterdir()), [self.runner])
        self.assertEqual(list(self.runner.iterdir()), [self.archive])
        for name, path, mode in (
            ("root", self.runner, stat.S_IFDIR | 0o700),
            ("archive", self.archive, stat.S_IFREG | 0o600),
        ):
            self.assertEqual(
                result[name], [self.home.stat().st_dev, path.stat().st_ino, os.getuid(), mode]
            )
        before = self.archive.stat().st_ctime_ns
        self.assertFalse(self.invoke("preflight.py")["runner_root_absent"])
        self.assertEqual(self.invoke("first_install.py", self.request)["stage"], "absence")
        self.assertEqual(self.archive.stat().st_ctime_ns, before)
        self.assertEqual(self.archive.read_bytes(), self.package)

    def test_bad_input_and_stale_preflight(self):
        for body in (
            self.request[:-1],
            self.request + b"x",
            self.request[:64] + b"x" * 57461,
            b"0" * 64 + self.package,
        ):
            result = self.invoke("first_install.py", body)
            self.assertFalse(result["ok"])
            self.assertEqual(result["created"], [])
            self.assertFalse(list(self.home.iterdir()))

    def test_empty_root(self):
        self.runner.mkdir(mode=0o700)
        self.assertEqual(self.invoke("first_install.py", self.request)["stage"], "absence")
        self.assertFalse(list(self.runner.iterdir()))

    def test_link(self):
        self.runner.symlink_to(self.home / "absent")
        self.assertFalse(self.invoke("preflight.py")["runner_root_absent"])
        self.assertEqual(self.invoke("first_install.py", self.request)["stage"], "absence")
        self.assertTrue(self.runner.is_symlink())
        self.assertFalse((self.home / "absent").exists())

    def test_interrupted_write_keeps_residual(self):
        script = """
import runpy, sys, os
write = os.write
os.write = lambda fd, data: write(fd, data[:13])
runpy.run_path(sys.argv[1],run_name="__main__")
"""
        proc = subprocess.run(
            ["/usr/bin/python3", "-I", "-S", "-B", "-c", script, str(DOCS / "first_install.py")],
            input=self.request,
            check=True,
            capture_output=True,
            timeout=10,
            env=dict(HOME=str(self.home)),
        )
        result = json.loads(proc.stdout)
        self.assertFalse(result["ok"])
        self.assertEqual((result["stage"], result["written"]), ("write", 13))
        self.assertEqual(self.archive.read_bytes(), self.package[:13])
        self.assertEqual(self.invoke("first_install.py", self.request)["stage"], "absence")
