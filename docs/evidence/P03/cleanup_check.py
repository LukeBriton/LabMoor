"""Local synthetic tests only. No operator input, real inventory or SSH."""

import errno
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cleanup
import residual as probe
from residual_check import fixture, tree, write


def proposal(home, active=False):
    request = fixture(home, active)
    report = dict(ok=False, objects={}, hashes={}, processes={}, logical=0, allocated=0)
    if active:
        # Model an earlier absent observation, then check against the live test parent.
        with patch.object(probe, "process", return_value="absent"):
            probe.inventory(request, report)
    else:
        probe.inventory(request, report)
    report["ok"] = True
    dirs, files, paths = cleanup.layout(vars(probe), request)
    data = dict(request=request, report=report, paths=paths)
    return data, [label for label, _, _ in files + dirs[::-1]]


def execute(home, data, bad_pin=False):
    raw = probe.encode(data) + b"\n"
    pin = probe.sha(raw)
    cmd = cleanup.command(
        Path(probe.__file__).read_bytes(), Path(cleanup.__file__).read_bytes(), pin
    )
    args = shlex.split(cmd)
    assert args[:6] == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c"]
    child = subprocess.run(
        args[1:],
        cwd=home,
        input=raw + (b"\n" if bad_pin else b""),
        env={"HOME": str(home), "LC_ALL": "C.UTF-8"},
        capture_output=True,
        timeout=20,
        check=True,
    )
    result = json.loads(child.stdout)
    assert not child.stderr and len(child.stdout) <= 8192
    assert child.stdout == probe.encode(result) + b"\n"
    return result


class Cleanup(unittest.TestCase):
    def setUp(self):
        self.assertNotEqual(os.getuid(), 0)
        self.addCleanup(os.umask, os.umask(0o077))
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / probe.RUNNER
        self.other = self.home / "unrelated"
        write(self.other, b"keep")
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home)}))

    def tearDown(self):
        self.assertEqual(self.other.read_bytes(), b"keep")

    def test_exact(self):
        data, order = proposal(self.home)
        result = execute(self.home, data)
        self.assertEqual(
            result,
            dict(
                ok=True,
                stage="complete",
                removed=order,
                synced=order,
                observed=dict.fromkeys(order, "absent"),
                verified=probe.sha(probe.encode(data["report"]) + b"\n"),
            ),
        )
        self.assertEqual(set(self.home.iterdir()), {self.other})
        self.assertEqual(len(set(order)), 33)
        self.assertEqual(set(order[:24]), set(data["report"]["hashes"]))

    def reject(self, case):
        data, _ = proposal(self.home, case == "active")
        file = self.root / data["paths"]["B-main.py"]
        if case == "replace":
            fresh = self.home / "new"
            write(fresh, file.read_bytes())
            fresh.replace(file)
        elif case == "extra":
            write(file.parent / "unknown", b"")
        elif case == "missing":
            file.unlink()
        elif case == "hardlink":
            (self.home / "alias").hardlink_to(file)
        elif case == "symlink":
            file.unlink()
            file.symlink_to(self.other)
        elif case == "changed":
            file.write_bytes(b"x" * file.stat().st_size)
        elif case == "permissions":
            file.chmod(0o644)
        elif case == "digest":
            data["report"]["hashes"]["B-receipt"] = "0" * 64
        elif case == "identity":
            data["report"]["objects"]["A-work"][1] += 1
        elif case == "path":
            data["paths"]["A-work"] = "../unrelated"
        elif case == "scope":
            del data["paths"]["B-attempt"]
        before = tree(self.home)
        result = execute(self.home, data, case == "pin")
        self.assertIs(result["ok"], False)
        self.assertEqual(result["removed"], [])
        self.assertEqual(result["synced"], [])
        self.assertEqual(
            result["stage"], "input" if case in ("pin", "scope", "path") else "inventory"
        )
        self.assertEqual(tree(self.home), before)

    def test_refuse_before_mutation(self):
        for case in (
            "replace extra missing hardlink symlink changed permissions digest identity "
            "path scope pin active"
        ).split():
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir="/tmp") as tmp:
                self.home = Path(tmp)
                self.root = self.home / probe.RUNNER
                with patch.dict(os.environ, {"HOME": tmp}):
                    self.reject(case)

    def test_active_at_second_check(self):
        data, _ = proposal(self.home)
        before = tree(self.home)
        with patch.object(probe, "process", side_effect=["absent"] * 4 + ["present"]):
            with self.assertRaises(ValueError):
                cleanup.clean(vars(probe), data, {})
        self.assertEqual(tree(self.home), before)

    def test_new_entry_during_cleanup(self):
        data, order = proposal(self.home)
        result = dict(ok=False, removed=[], synced=[])
        sync = os.fsync
        extra = self.root / "unexpected"

        def insert(fd):
            sync(fd)
            write(extra, b"leave alone")

        with patch.object(os, "fsync", insert), self.assertRaises(ValueError):
            cleanup.clean(vars(probe), data, result)
        self.assertEqual(result["removed"], order[:1])
        self.assertEqual(extra.read_bytes(), b"leave alone")
        self.assertTrue(all((self.root / data["paths"][k]).exists() for k in order[1:]))

    def partial(self, action, index, removed, synced):
        data, order = proposal(self.home)
        result = dict(ok=False, removed=[], synced=[])
        original = getattr(os, action)
        calls = 0

        def fault(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == index:
                raise OSError(errno.EIO, "injected")
            return original(*args, **kwargs)

        with patch.object(os, action, fault), self.assertRaises(OSError):
            cleanup.clean(vars(probe), data, result)
        self.assertEqual(calls, index)
        self.assertFalse(result["ok"])
        self.assertEqual(result["removed"], order[:removed])
        self.assertEqual(result["synced"], order[:synced])
        for i, key in enumerate(order):
            path = self.root / data["paths"][key]
            self.assertEqual(path.exists(), i >= removed)
            self.assertEqual(result["observed"][key] == "absent", i < removed)

    def test_partial_file(self):
        self.partial("unlink", 4, 3, 3)

    def test_partial_directory(self):
        self.partial("rmdir", 2, 25, 25)

    def test_partial_sync(self):
        self.partial("fsync", 1, 1, 0)

    def test_final_sync_failure(self):
        self.partial("fsync", 33, 33, 32)


if __name__ == "__main__":
    unittest.main()
