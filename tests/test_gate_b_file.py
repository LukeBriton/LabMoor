"""Gate B fixtures use local Linux temporary homes only. Never run smoke.py."""

import hashlib
import io
import json
import os
import runpy
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/evidence/P02"
HELPER = DOCS / "create_smoke.py"
EXE = Path("/usr/bin/python3.12")
DIGEST = "fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062"


def script():
    return (
        (DOCS / "gates.md")
        .read_bytes()
        .split(b"\x60\x60\x60text\n", 1)[1]
        .split(b"\x60\x60\x60", 1)[0]
    )


def command():
    return "exec /usr/bin/python3.12 -I -S -B -c " + shlex.quote(
        HELPER.read_bytes().decode("ascii")
    )


@unittest.skipIf((ROOT / "PKG-INFO").exists() and not DOCS.exists(), "No records in sdist")
class GateBytes(unittest.TestCase):
    def test_request(self):
        data = script()
        self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (134, DIGEST))
        self.assertTrue(data.endswith(b"\n"))
        source = HELPER.read_bytes()
        self.assertIn(DIGEST.encode(), source)
        self.assertNotIn(b"\r", source)
        self.assertEqual(
            shlex.split(command()),
            ["exec", EXE.as_posix(), "-I", "-S", "-B", "-c", source.decode()],
        )
        record = (DOCS / "p10-file.md").read_text(encoding="utf8")
        for raw in (source, command().encode(), data):
            self.assertIn(f"{len(raw)} 字节", record)
            self.assertIn(hashlib.sha256(raw).hexdigest(), record)


@unittest.skipUnless(
    sys.platform == "linux"
    and HELPER.exists()
    and os.getuid() != 0
    and Path(sys.executable).resolve() == EXE
    and Path("/usr/bin/python3").resolve() == EXE,
    "Gate B fixture needs non-root system Python 3.12 on Linux",
)
class GateFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="gate B 空间 ' ", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.folder = self.home / "labmoor-qualification"
        self.file = self.folder / "smoke.py"
        self.runner = self.home / ".labmoor-runner-v1"
        h, e = self.home.stat(), EXE.stat()
        fields = [
            os.getuid(),
            Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            str(self.home),
            h.st_dev,
            stat.S_IMODE(h.st_mode),
            sys.version.split()[0],
            str(EXE),
            hashlib.sha256(EXE.read_bytes()).hexdigest(),
            e.st_dev,
            e.st_size,
            stat.S_IMODE(e.st_mode),
        ]
        identity = hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()
        self.request = identity.encode() + script()

    def invoke(self, data=None):
        proc = subprocess.run(
            ["/bin/sh", "-c", command()],
            input=self.request if data is None else data,
            env={"HOME": str(self.home), "LC_ALL": "C.UTF-8"},
            capture_output=True,
            timeout=10,
        )
        self.assertEqual((proc.returncode, proc.stderr), (0, b""))
        self.assertTrue(proc.stdout.isascii() and proc.stdout.endswith(b"\n"))
        self.assertEqual(proc.stdout.count(b"\n"), 1)
        self.assertLessEqual(len(proc.stdout), 8192)
        return json.loads(proc.stdout)

    def inject(self, name, effect):
        main = runpy.run_path(str(HELPER))["main"]
        output = io.StringIO()
        previous = os.umask(0o077)
        try:
            with (
                patch.dict(os.environ, HOME=str(self.home)),
                patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(self.request))),
                patch.object(os, name, effect),
                patch.object(subprocess, "Popen", side_effect=AssertionError("child")),
                redirect_stdout(output),
            ):
                main()
        finally:
            os.umask(previous)
        result = json.loads(output.getvalue())
        self.assertFalse(result["ok"])
        return result

    def test_create_readback_and_duplicate(self):
        report = self.invoke()
        self.assertTrue(report["ok"])
        self.assertEqual(report["stage"], "complete")
        self.assertEqual(report["created"], ["directory", "file"])
        self.assertEqual(report["synced"], ["file", "directory", "home"])
        self.assertEqual((report["written"], report["sha256"], report["links"]), (134, DIGEST, 1))
        self.assertTrue(report["runner_absent"])
        self.assertFalse(self.runner.exists())
        for path, name, mode in (
            (self.folder, "directory", stat.S_IFDIR | 0o700),
            (self.file, "file", stat.S_IFREG | 0o600),
        ):
            st = path.lstat()
            self.assertEqual(st.st_mode, mode)
            self.assertEqual(report[name], [self.home.stat().st_dev, st.st_ino, os.getuid(), mode])
        self.assertEqual(self.file.stat().st_nlink, 1)
        before = self.file.stat()
        again = self.invoke()
        self.assertFalse(again["ok"])
        self.assertEqual(again["created"], [])
        self.assertEqual(self.file.stat().st_ctime_ns, before.st_ctime_ns)
        self.assertEqual(self.file.read_bytes(), script())

    def test_bad_request_and_identity(self):
        for raw in (
            self.request[:-1],
            self.request + b"x",
            self.request[:-1] + b"x",
            b"0" * 64 + script(),
        ):
            with self.subTest(length=len(raw)):
                outcome = self.invoke(raw)
                self.assertFalse(outcome["ok"])
                self.assertEqual(outcome["created"], [])
                self.assertFalse(self.folder.exists())

    def test_existing_runner(self):
        self.runner.mkdir()
        self.assertEqual(self.invoke()["stage"], "absence")
        self.assertTrue(self.runner.is_dir())
        self.assertFalse(self.folder.exists())

    def test_dangling_symlink(self):
        self.folder.symlink_to(self.home / "missing")
        self.assertEqual(self.invoke()["stage"], "absence")
        self.assertTrue(self.folder.is_symlink())
        self.assertFalse((self.home / "missing").exists())

    def test_file_symlink_race(self):
        target = self.home / "sentinel"
        target.write_bytes(b"unchanged")
        original = os.open

        def race(path, flags, *args, **kwargs):
            if path == "smoke.py" and flags & os.O_CREAT:
                self.file.symlink_to(target)
            return original(path, flags, *args, **kwargs)

        result = self.inject("open", race)
        self.assertEqual(result["created"], ["directory"])
        self.assertEqual(result["error"], "FileExistsError")
        self.assertTrue(self.file.is_symlink())
        self.assertEqual(target.read_bytes(), b"unchanged")

    def test_short_write(self):
        write = os.write
        result = self.inject("write", lambda fd, data: write(fd, data[:17]))
        self.assertEqual(result["written"], 17)
        self.assertEqual(result["synced"], [])
        self.assertEqual(self.file.read_bytes(), script()[:17])

    def test_fsync_failure(self):
        sync = os.fsync

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError
            sync(fd)

        result = self.inject("fsync", fail_directory)
        self.assertEqual(result["synced"], ["file"])
        self.assertEqual(result["stage"], "sync")
        self.assertEqual(self.file.read_bytes(), script())

    def test_readback_failure(self):
        result = self.inject("read", lambda fd, count: b"bad")
        self.assertEqual(result["stage"], "readback")
        self.assertNotIn("sha256", result)
        self.assertEqual(self.file.read_bytes(), script())
