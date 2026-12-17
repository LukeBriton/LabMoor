"""Gate C uses local Linux temporary homes only. The archive and smoke.py stay inert."""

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
HELPER = DOCS / "first_install.py"
EXE = Path("/usr/bin/python3.12")
DIGEST = "8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"


def validate(raw, uid, device, prior):
    check = runpy.run_path(str(DOCS / "install_receipt.py"))["validate"]
    return check(raw, uid, device, prior)


def package():
    with patch.object(sys, "path", [str(ROOT / "src"), *sys.path]):
        from labmoor.execution import bundle

        return bundle.RUNNER, bundle.archive()


def binding(fields):
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest().encode()


def entry(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino, info.st_uid, info.st_mode]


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
class GateCBytes(unittest.TestCase):
    def test_unconfirmed_responses(self):
        uid, device = 1001, 17
        folder, file = stat.S_IFDIR | 0o700, stat.S_IFREG | 0o600
        prior = [[device, 1, uid, folder], [device, 2, uid, file]]
        report = dict(
            ok=True,
            stage="complete",
            created=["root", "archive"],
            synced=["archive", "root", "home"],
            root=[device, 3, uid, folder],
            archive=[device, 4, uid, file],
            written=34612,
            read_bytes=34612,
            input_bytes=34740,
            sha256=DIGEST,
            links=1,
            gate_b_unchanged=True,
        )

        def encode(value):
            return json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n"

        raw = encode(report)
        self.assertEqual(validate(raw, uid, device, prior), report)
        invalid = [
            b"",
            raw[:-1],
            raw * 2,
            raw + b"\xff",
            b" " * 8192 + raw,
            b'{"archive":0,' + raw[1:],
            b"{}\n",
            b"[]\n",
        ]
        for key in report:
            invalid.append(encode({k: v for k, v in report.items() if k != key}))
        for change in (
            dict(ok=1),
            dict(extra=0),
            dict(root=prior[0]),
            dict(archive=prior[1]),
            dict(root=[device, 4, uid, folder]),
            dict(archive=[device, 4, uid + 1, file]),
            dict(root=[device + 1, 3, uid, folder]),
            dict(archive=[device, 4, uid, file | 4]),
            dict(input_bytes=34741),
            dict(written=17),
            dict(read_bytes=34612.0),
            dict(synced=["root", "archive", "home"]),
            dict(created=["root"]),
            dict(stage="sync"),
            dict(gate_b_unchanged=False),
            dict(sha256="0" * 64),
            dict(links=True),
            dict(links=2),
        ):
            invalid.append(encode(report | change))
        for index, data in enumerate(invalid):
            with self.subTest(index=index), self.assertRaises(ValueError):
                validate(data, uid, device, prior)

    def test_request(self):
        version, data = package()
        self.assertEqual(version, "p02.1")
        self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (34612, DIGEST))
        source = HELPER.read_bytes()
        self.assertIn(DIGEST.encode(), source)
        self.assertIn(hashlib.sha256(script()).hexdigest().encode(), source)
        self.assertTrue(source.endswith(b"\n") and b"\r" not in source)
        self.assertEqual(
            shlex.split(command()),
            ["exec", EXE.as_posix(), "-I", "-S", "-B", "-c", source.decode()],
        )
        record = (DOCS / "p10-install.md").read_text(encoding="utf8")
        for raw in (source, command().encode(), data):
            self.assertIn(f"{len(raw)} 字节", record)
            self.assertIn(hashlib.sha256(raw).hexdigest(), record)


@unittest.skipUnless(
    sys.platform == "linux"
    and HELPER.exists()
    and os.getuid() != 0
    and Path(sys.executable).resolve() == EXE
    and Path("/usr/bin/python3").resolve() == EXE,
    "Gate C fixture needs non-root system Python 3.12 on Linux",
)
class GateInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="gate C 空间 ' $(false); ", dir="/tmp")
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
        self.archive = self.runner / (DIGEST + ".pyz")
        self.folder.mkdir(mode=0o700)
        self.file.write_bytes(script())
        self.file.chmod(0o600)
        self.data = package()[1]
        self.prior = [entry(self.folder), entry(self.file)]
        self.request = binding(fields) + binding(self.prior) + self.data
        self.assertEqual(len(self.request), 34740)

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
        return validate(proc.stdout, os.getuid(), self.home.stat().st_dev, self.prior)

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
        result = validate(
            output.getvalue().encode(), os.getuid(), self.home.stat().st_dev, self.prior
        )
        self.assertFalse(result["ok"])
        return result

    def test_install_readback_and_duplicate(self):
        original = [p.stat().st_ctime_ns for p in (self.folder, self.file)]
        result = self.invoke()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stage"], "complete")
        self.assertEqual(result["input_bytes"], 34740)
        self.assertEqual(result["created"], ["root", "archive"])
        self.assertEqual(result["synced"], ["archive", "root", "home"])
        self.assertEqual((result["written"], result["read_bytes"]), (34612, 34612))
        self.assertEqual((result["sha256"], result["links"]), (DIGEST, 1))
        self.assertEqual(list(self.runner.iterdir()), [self.archive])
        for path, name, mode in (
            (self.runner, "root", stat.S_IFDIR | 0o700),
            (self.archive, "archive", stat.S_IFREG | 0o600),
        ):
            st = path.lstat()
            self.assertEqual(st.st_mode, mode)
            self.assertEqual(result[name], [self.home.stat().st_dev, st.st_ino, os.getuid(), mode])
        self.assertEqual(self.archive.stat().st_nlink, 1)
        self.assertTrue(result["gate_b_unchanged"])
        before = self.archive.stat()
        again = self.invoke()
        self.assertFalse(again["ok"])
        self.assertEqual((again["stage"], again["created"]), ("absence", []))
        self.assertEqual(self.archive.stat().st_ctime_ns, before.st_ctime_ns)
        self.assertEqual(self.archive.read_bytes(), self.data)
        self.assertEqual(original, [p.stat().st_ctime_ns for p in (self.folder, self.file)])
        self.assertEqual(self.file.read_bytes(), script())

    def test_input_and_both_bindings(self):
        for raw, stage in (
            (self.request[:-1], "input"),
            (self.request + b"x", "input"),
            (self.request[:128] + b"x" * 34612, "input"),
            (b"0" * 64 + self.request[64:], "identity"),
            (self.request[:64] + b"0" * 64 + self.data, "gate_b"),
        ):
            with self.subTest(stage=stage, length=len(raw)):
                result = self.invoke(raw)
                self.assertFalse(result["ok"])
                self.assertEqual((result["stage"], result["created"]), (stage, []))
                self.assertFalse(self.runner.exists())

    def test_gate_b_contents_changed(self):
        self.file.write_bytes(b"x" * 134)
        self.assertEqual(self.invoke()["stage"], "gate_b")
        self.assertFalse(self.runner.exists())

    def test_gate_b_identical_replacement(self):
        self.file.rename(self.home / "original")
        self.file.write_bytes(script())
        self.file.chmod(0o600)
        self.assertEqual(self.invoke()["stage"], "gate_b")
        self.assertFalse(self.runner.exists())

    def test_gate_b_hardlink(self):
        (self.home / "second").hardlink_to(self.file)
        self.assertEqual(self.invoke()["stage"], "gate_b")
        self.assertFalse(self.runner.exists())

    def test_empty_compatible_root(self):
        self.runner.mkdir(mode=0o700)
        self.assertEqual(self.invoke()["stage"], "absence")
        self.assertEqual(list(self.runner.iterdir()), [])

    def test_dangling_root_link(self):
        self.runner.symlink_to(self.home / "missing")
        self.assertEqual(self.invoke()["stage"], "absence")
        self.assertTrue(self.runner.is_symlink())
        self.assertFalse((self.home / "missing").exists())

    def test_mkdir_race(self):
        mkdir = os.mkdir

        def race(*args, **kwargs):
            mkdir(*args, **kwargs)
            mkdir(*args, **kwargs)

        result = self.inject("mkdir", race)
        self.assertEqual((result["created"], result["error"]), ([], "FileExistsError"))
        self.assertEqual(list(self.runner.iterdir()), [])

    def test_archive_link_race(self):
        original = os.open

        def race(path, flags, *args, **kwargs):
            if path == self.archive.name and flags & os.O_CREAT:
                self.archive.symlink_to(self.file)
            return original(path, flags, *args, **kwargs)

        result = self.inject("open", race)
        self.assertEqual((result["created"], result["error"]), (["root"], "FileExistsError"))
        self.assertTrue(self.archive.is_symlink())
        self.assertEqual(self.file.read_bytes(), script())

    def test_short_write(self):
        write = os.write
        result = self.inject("write", lambda fd, data: write(fd, data[:17]))
        self.assertEqual((result["written"], result["synced"]), (17, []))
        self.assertEqual(result["archive"], entry(self.archive))
        self.assertEqual(self.archive.read_bytes(), self.data[:17])

    def test_fsync_failure(self):
        sync = os.fsync

        def fail_root(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError
            sync(fd)

        result = self.inject("fsync", fail_root)
        self.assertEqual((result["stage"], result["synced"]), ("sync", ["archive"]))
        self.assertEqual(self.archive.read_bytes(), self.data)

    def test_readback_failure(self):
        read = os.read

        def corrupt(fd, count):
            return b"x" * 34612 if count == 34613 else read(fd, count)

        result = self.inject("read", corrupt)
        self.assertEqual(result["stage"], "readback")
        self.assertNotIn("sha256", result)
        self.assertEqual(self.archive.read_bytes(), self.data)

    def test_hardlink_after_creation(self):
        write = os.write

        def link(fd, data):
            (self.home / "second").hardlink_to(self.archive)
            return write(fd, data)

        result = self.inject("write", link)
        self.assertEqual(result["stage"], "readback")
        self.assertEqual(self.archive.stat().st_nlink, 2)

    def test_gate_b_drift_during_install(self):
        write = os.write

        def drift(fd, data):
            self.file.chmod(0o640)
            return write(fd, data)

        result = self.inject("write", drift)
        self.assertEqual(result["stage"], "recheck")
        self.assertNotIn("gate_b_unchanged", result)
        self.assertEqual(self.archive.read_bytes(), self.data)
