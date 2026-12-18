"""Local fixtures for the proposed read-only step. No private ledger or SSH."""

import hashlib
import json
import os
import runpy
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/evidence/P02/residual.py"
EXE = "/usr/bin/python3.12"
SKIP = (ROOT / "PKG-INFO").exists() and not SOURCE.exists()


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return hashlib.sha256(encode(data)).hexdigest()


def command():
    return "exec /usr/bin/python3.12 -I -S -B -c " + shlex.quote(
        SOURCE.read_bytes().decode("ascii")
    )


def snapshot(root):
    """Compare fixture contents and metadata, excluding only read-induced access times."""
    result = {}
    for path in [root, *sorted(root.rglob("*"))]:
        info = path.lstat()
        content = None
        if stat.S_ISREG(info.st_mode):
            content = hashlib.sha256(path.read_bytes()).digest()
        elif stat.S_ISLNK(info.st_mode):
            content = os.readlink(path)
        result[path.relative_to(root)] = (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_nlink,
            info.st_uid,
            info.st_gid,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
            content,
        )
    return result


class SnapshotGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "file"
        self.file.write_bytes(b"original")

    def test_read_and_same_size_rewrite(self):
        before = snapshot(self.root)
        self.file.read_bytes()
        self.assertEqual(snapshot(self.root), before)
        saved = self.file.stat()
        self.file.write_bytes(b"modified")
        os.utime(self.file, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        after = snapshot(self.root)
        self.assertNotEqual(before, after)
        self.assertNotEqual(before[Path("file")][-1], after[Path("file")][-1])

    def test_rename_and_replacement(self):
        before = snapshot(self.root)
        other = self.root / "other"
        self.file.rename(other)
        self.assertNotEqual(before, snapshot(self.root))
        self.file.write_bytes(b"original")
        self.assertNotEqual(before[Path("file")], snapshot(self.root)[Path("file")])

    @unittest.skipUnless(os.name == "posix", "POSIX links and permissions")
    def test_mode_and_links(self):
        before = snapshot(self.root)
        self.file.chmod(self.file.stat().st_mode ^ stat.S_IXUSR)
        self.assertNotEqual(before, snapshot(self.root))
        before = snapshot(self.root)
        os.link(self.file, self.root / "hard")
        self.assertNotEqual(before[Path("file")][3], snapshot(self.root)[Path("file")][3])
        link = self.root / "link"
        link.symlink_to("file")
        before = snapshot(self.root)
        link.unlink()
        link.symlink_to("hard")
        self.assertNotEqual(before[Path("link")][-1], snapshot(self.root)[Path("link")][-1])


@unittest.skipIf(SKIP, "No records in sdist")
class Request(unittest.TestCase):
    def test_scope(self):
        source = SOURCE.read_bytes()
        self.assertTrue(source.endswith(b"\n") and b"\r" not in source)
        gate = SOURCE.with_name("gates.md").read_text(encoding="utf8")
        for raw in (source, command().encode("ascii")):
            self.assertIn(hashlib.sha256(raw).hexdigest(), gate)
            self.assertIn(f"{len(raw)} 字节", gate)
        self.assertEqual(
            shlex.split(command()), ["exec", EXE, "-I", "-S", "-B", "-c", source.decode()]
        )
        parse = runpy.run_path(str(SOURCE))["decode_request"]
        cases = [[str(uuid4()), "a" * 64] for _ in range(3)]
        data = dict(account="b" * 64, created=["c" * 64] * 4, attempts=cases)
        raw = encode(data) + b"\n"
        self.assertEqual(len(raw), 696)
        self.assertEqual(parse(raw), data)
        for bad in (
            raw[:-1],
            raw * 2,
            raw.replace(cases[0][0].encode(), b"../other"),
            encode(dict(data, attempts=cases[:2])) + b"\n",
            encode(dict(data, attempts=cases[:1] * 3)) + b"\n",
            encode(dict(data, extra="x")) + b"\n",
        ):
            with self.assertRaises(ValueError):
                parse(bad)


@unittest.skipUnless(
    not SKIP
    and sys.platform == "linux"
    and os.getuid() != 0
    and Path(EXE).is_file()
    and sys.version_info[:2] == (3, 12),
    "Local unprivileged Linux 3.12 fixture",
)
class Inventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="local 测试 ' $(false) ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.home.chmod(0o700)
        inert = runpy.run_path(str(ROOT / "tests/test_gate_c_install.py"))
        script = self.home / "labmoor-qualification"
        self.root = self.home / ".labmoor-runner-v1"
        for path in (script, self.root):
            path.mkdir(mode=0o700)
        entry = script / "smoke.py"
        archive = self.root / (inert["DIGEST"] + ".pyz")
        self.put(entry, inert["script"]())
        self.put(archive, inert["package"]()[1])
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        uid = os.getuid()
        account = [
            uid,
            boot,
            str(self.home),
            self.home.stat().st_dev,
            0o700,
            subprocess.check_output(
                [EXE, "-I", "-S", "-B", "-c", "import sys; print(sys.version.split()[0])"],
                text=True,
                timeout=5,
            ).strip(),
            EXE,
        ]
        self.request = dict(
            account=digest(account),
            created=[digest(inert["entry"](p)) for p in (script, entry, self.root, archive)],
            attempts=[],
        )
        for case in ("disconnect", "lost-ack", "cancel"):
            name = str(uuid4())
            self.folder = self.root / name
            self.folder.mkdir(mode=0o700)
            sub = dict(attempt_id=name, runner=inert["DIGEST"], spec=dict(argv=[case], uid=uid))
            rows = [dict(kind="accepted", payload=dict(boot=boot))]
            for index, kind in enumerate(("supervisor", "started")):
                rows.append(dict(kind=kind, payload=dict(pid=2**30 + index, start=10, uid=uid)))
            rows.append(dict(kind="exited", payload=dict(code=-15 if case == "cancel" else 0)))
            body = dict(submission=sub, events=rows)
            self.request["attempts"].append([name, digest(body)])
            self.put(self.folder / "receipt.json", encode(dict(body, claim="1" * 64)))
            self.put(self.folder / "stdout", f"started {case}\n".encode())
            self.put(
                self.folder / "stderr", b"" if case == "cancel" else f"finished {case}\n".encode()
            )
        self.put(self.folder / "cancel", b"")

    def put(self, path, data):
        path.write_bytes(data)
        path.chmod(0o600)

    def probe(self):
        before = snapshot(self.home)
        run = subprocess.run(
            ["/bin/sh", "-c", command()],
            env=dict(HOME=str(self.home), LC_ALL="C.UTF-8"),
            input=encode(self.request) + b"\n",
            capture_output=True,
            timeout=5,
            check=True,
        )
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual(run.stderr, b"")
        self.assertLessEqual(len(run.stdout), 8192)
        result = json.loads(run.stdout)
        self.assertEqual(run.stdout, encode(result) + b"\n")
        return result

    def test_exact(self):
        r = self.probe()
        self.assertTrue(r["ok"], r["stage"])
        self.assertEqual((len(r["objects"]), len(r["hashes"]), len(r["processes"])), (17, 12, 6))
        self.assertEqual(set(r["processes"].values()), {"absent"})

    def test_extra(self):
        (self.folder / "unknown operator").mkdir()
        r = self.probe()
        self.assertFalse(r["ok"])
        self.assertIn("unexpected", r)
        self.assertNotIn(b"unknown operator", encode(r))

    def test_link(self):
        target = self.folder / "stderr"
        target.unlink()
        target.symlink_to(self.home / "unrelated")
        self.assertFalse(self.probe()["ok"])

    def test_changed_receipt(self):
        self.request["attempts"][1][1] = "0" * 64
        r = self.probe()
        self.assertFalse(r["ok"])
        self.assertEqual(r["stage"], "lost-ack-receipt")

    def test_modes(self):
        (self.folder / "stdout").chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IROTH)
        self.assertFalse(self.probe()["ok"])

    def test_existing_process(self):
        # Only this local test process, never an arbitrary PID.
        proc = runpy.run_path(str(SOURCE))["process"]
        start = int(Path("/proc/self/stat").read_bytes().rsplit(b") ", 1)[1].split()[19])
        saved = dict(pid=os.getpid(), start=start, uid=os.getuid())
        self.assertEqual(proc(saved), "present")
        self.assertEqual(proc(dict(saved, start=start + 1)), "different")
