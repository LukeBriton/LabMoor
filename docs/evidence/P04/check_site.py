"""Local temporary Linux fixture. No real inventory, host access or package execution."""

import errno
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import check_physical_read as old  # noqa: E402
import field_capture  # noqa: E402
import site_read as p  # noqa: E402
import site_result as r  # noqa: E402


def transport(code, data, err=b""):
    return dict(
        sent=True,
        both=True,
        overflow=False,
        elapsed_ns=10,
        problem=None,
        exit_code=code,
        stdout_length=len(data),
        stderr_length=len(err),
        accepted_transport=code == 0 and not err,
        stdout_sha=hashlib.sha256(data).hexdigest(),
        stderr_sha=hashlib.sha256(err).hexdigest(),
    )


class Site(unittest.TestCase):
    def setUp(self):
        self.f = old.Field()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.scope = dict(self.f.scope, policy="owner-or-site-ro", depth=len(self.f.home.parts) - 1)
        self.home = str(self.f.home)
        self.mock = patch.object(p, "mount", return_value=10)
        self.mount = self.mock.start()
        self.addCleanup(self.mock.stop)

    def packet(self, *prior):
        return p.encode(
            dict(
                step=p.STEPS[len(prior)],
                scope=self.scope,
                chain=prior[0]["chain"] if prior else p.ZERO,
                parts=prior[0]["parts"] if prior else [],
            )
        )

    def sample(self, *prior):
        packet = self.packet(*prior)
        code, raw = p.response(packet, self.home)
        self.assertNotIn(self.home.encode(), raw)
        self.assertNotIn(str(self.f.base).encode(), raw)
        self.assertNotIn(b"private marker", raw)
        row = r.receive(transport(code, raw), raw, b"", packet, int(time.time()), *prior)
        if code:
            return row["failure"]
        return row

    def refused(self, stage, idx, predicate, *prior, error="NONE", recheck=False):
        row = self.sample(*prior)
        self.assertEqual(
            row, dict(stage=stage, index=idx, predicate=predicate, error=error, recheck=recheck)
        )

    def test_all_three_distinct_observations(self):
        first = self.sample()
        self.assertIsNone(first["facts"])
        second = self.sample(first)
        third = self.sample(first, second)
        self.assertEqual(len({r["request"] for r in (first, second, third)}), 3)
        self.assertEqual(second["fingerprint"], third["fingerprint"])
        facts = third["facts"]
        self.assertEqual(facts["counts"], dict(conda=2, dist=1))
        self.assertEqual(facts["hardlinked_files"], 2)
        self.assertEqual(facts["libpython"], "link-not-followed")
        self.assertEqual(facts["executable"]["hops"], 2)
        self.assertEqual(list(facts["modules"]), ["torch"])

    def test_login_bindings(self):
        for k, stage, code in (
            ("login", "login", "login_binding"),
            ("home", "login", "home_binding"),
            ("system", "system", "system_binding"),
            ("alias", "alias", "alias_identity"),
        ):
            with self.subTest(k=k), patch.dict(self.scope, {k: p.ZERO}):
                self.refused(stage, int(stage == "alias"), code)
        with patch.dict(self.scope, base="/tmp/example"):
            self.refused("alias", 1, "alias_literal")

    def test_missing_component(self):
        self.scope["logical"] = "miniconda3/envs/absent"
        self.refused("physical", 4, "lstat", error="ENOENT")

    def test_nested_link(self):
        self.f.root.with_name("indirect").symlink_to("sample")
        self.scope["logical"] = "miniconda3/envs/indirect"
        self.refused("physical", 4, "directory_link")

    def test_component_type(self):
        self.f.root.with_name("file").touch()
        self.scope["logical"] = "miniconda3/envs/file"
        self.refused("physical", 4, "not_directory")

    def test_no_search(self):
        self.f.root.chmod(0o400)
        self.addCleanup(self.f.root.chmod, 0o700)
        self.refused("physical", 4, "search")

    def test_other_write(self):
        self.f.root.chmod(0o702)
        self.addCleanup(self.f.root.chmod, 0o700)
        self.refused("physical", 4, "other_write")

    def test_mount_boundaries(self):
        self.mount.side_effect = lambda fd, at: 11 if at == ("physical", 2) else 10
        self.refused("physical", 2, "mount_boundary")

        def split(fd, at):
            return 12 if at[0] in ("physical", "marker") else 10

        self.mount.side_effect = split
        self.assertTrue(self.sample()["boundary"])

    def test_mount_unreadable(self):
        self.mock.stop()
        with patch.object(os, "open", side_effect=OSError(errno.EACCES, "sensitive")):
            with self.assertRaisesRegex(p.Failure, "fdinfo_open"):
                p.mount(0, ("home", 1))

    def test_mount_in_static_file(self):
        first = self.sample()
        bad = self.f.dist.stat().st_ino
        self.mount.side_effect = lambda fd, at: 20 if os.fstat(fd).st_ino == bad else 10
        self.refused("dist", 3, "mount_boundary", first)

    def test_search_only(self):
        for path in (self.f.base, self.f.root, self.f.bin, self.f.meta):
            path.chmod(0o100)
            self.addCleanup(path.chmod, 0o700)
        first = self.sample()
        self.refused("conda", 0, "open_read", first, error="EACCES")
        self.f.meta.chmod(0o700)
        self.assertIn("fingerprint", self.sample(self.sample()))

    def test_readonly_owner_policy(self):
        at = ("physical", 2)
        for owner, mode, writable, policy, expect in [
            (1, 0o775, True, "owner", "owner"),
            (0, 0o755, False, "owner", "owner_required"),
            (0, 0o755, False, "owner-or-site-ro", "admin"),
            (2, 0o555, False, "owner-or-site-ro", "site"),
            (2, 0o775, False, "owner-or-site-ro", "shared_group_write"),
            (2, 0o755, True, "owner-or-site-ro", "shared_effective_write"),
            (1, 0o757, True, "owner-or-site-ro", "other_write"),
        ]:
            try:
                value = p.policy(at, [0, 1, owner, 2, mode], 1, policy, writable)
            except p.Failure as exc:
                value = exc.detail["predicate"]
            self.assertEqual(value, expect)

    def test_ancestor_churn_and_chain_drift(self):
        first = self.sample()
        second = self.sample(first)
        (self.f.base / "unrelated").touch()
        (self.f.home / "unrelated").touch()
        self.assertEqual(second["facts"], self.sample(first, second)["facts"])
        self.f.root.chmod(0o710)
        self.refused("physical", 4, "component_binding", first)

    def test_marker(self):
        marker = self.f.meta / "history"
        marker.unlink()
        self.refused("marker", 2, "lstat", error="ENOENT")
        marker.symlink_to("python.json")
        self.refused("marker", 2, "file_link")

    def test_conda_metadata(self):
        rec = self.f.meta / "a.json"
        for raw, code in [
            (b"{", "json_decode"),
            (b'{"name":0,"name":1}', "json_duplicate"),
            (b"{}", "package_name"),
            (b'{"name":"x"}', "package_version"),
        ]:
            rec.write_bytes(raw)
            self.refused(
                "conda", 1, code, self.sample(), error="INVALID" if raw == b"{" else "NONE"
            )
        rec.unlink()
        (self.f.meta / "python.json").unlink()
        self.refused("conda", 0, "python_record", self.sample())

    def test_duplicate_and_conflict(self):
        (self.f.meta / "z.json").write_bytes(b'{"name":"PyTorch","version":"1.2"}')
        self.refused("conda", 4, "package_duplicate", self.sample())
        (self.f.meta / "z.json").write_bytes(b'{"name":"Torch","version":"1.3"}')
        self.refused("dist", 3, "version_conflict", self.sample())

    def test_interpreter(self):
        link = self.f.bin / "python"
        for target, code in [("../escape", "link_target"), ("python3.13", "link_target")]:
            link.unlink()
            link.symlink_to(target)
            self.refused("interpreter", 1, code, self.sample())
        link.unlink()
        link.symlink_to("python3")
        (self.f.bin / "python3.11").chmod(0o600)
        self.refused("interpreter", 3, "executable_bit", self.sample())

    def test_dist(self):
        self.f.dist.write_bytes(b"Name: x\nName: y\nVersion: 1\n")
        self.refused("dist", 3, "name_header", self.sample())
        self.f.dist.unlink()
        self.f.dist.symlink_to("/denied")
        self.refused("dist", 3, "file_link", self.sample())

    def test_resource_limits(self):
        with self.f.entry.open("wb") as f:
            f.truncate(4 * p.MIB + 1)
        self.refused("module", 1, "file_limit", self.sample())
        with self.f.dist.open("wb") as f:
            f.truncate(2 * p.MIB + 1)
        self.refused("dist", 3, "file_limit", self.sample())
        sample = p.Sample(None)
        sample.metadata = 16 * p.MIB
        with self.assertRaisesRegex(p.Failure, "metadata_limit"):
            sample.file(None, "x", ([1] * 8, 10), ("conda", 1), 2 * p.MIB, True)

    def test_module_hazard(self):
        self.f.entry.unlink()
        os.mkfifo(self.f.entry)
        self.refused("module", 1, "not_regular", self.sample())

    def test_race_during_read(self):
        first = self.sample()
        read = os.read

        def mutate(fd, n):
            data = read(fd, n)
            if os.fstat(fd).st_ino == self.f.entry.stat().st_ino and data:
                self.f.entry.write_bytes(data + b"!")
            return data

        with patch.object(os, "read", mutate):
            self.refused("module", 1, "grew", first)

    def test_final_recheck_mount_drift(self):
        first = self.sample()
        recheck = p.Tree.recheck

        def switch(t):
            self.mount.side_effect = lambda fd, at: 13 if at[0] == "module" else 10
            recheck(t)

        with patch.object(p.Tree, "recheck", switch):
            self.refused("module", 1, "mount_changed", first, recheck=True)

    def test_prior_fingerprint_drift(self):
        first = self.sample()
        second = self.sample(first)
        self.f.entry.write_bytes(b"changed")
        with self.assertRaisesRegex(r.Rejected, "drift_modules"):
            self.sample(first, second)

    def test_transport_and_sanitization(self):
        req = self.packet()
        self.scope["logical"] = "miniconda3/envs/unavailable"
        bad = self.packet()
        code, data = p.response(bad, self.home)
        self.assertEqual(code, 2)
        self.assertLessEqual(len(data), 512)
        self.assertNotIn(b"unavailable", data)
        obj = json.loads(data)
        now = int(time.time())
        for detail in (
            dict(index=True),
            dict(stage="physical/x"),
            dict(predicate="secret"),
            dict(error="garbage"),
            dict(index=5),
            dict(extra=True),
            dict(stage="dist"),
        ):
            noise = p.encode(dict(obj, failure=dict(obj["failure"], **detail))) + b"\n"
            with self.assertRaises(ValueError):
                r.receive(transport(2, noise), noise, b"", bad, now)
        for raw, exitcode, err, packet in [
            (data, 0, b"", bad),
            (data, 2, b"noise", bad),
            (data, 2, b"", req),
            (data + b"\n", 2, b"", bad),
            (data, 3, b"", bad),
        ]:
            with self.assertRaises(ValueError):
                r.receive(transport(exitcode, raw, err), raw, err, packet, now)
        for flags in [
            dict(sent=False),
            dict(both=False),
            dict(overflow=True),
            dict(problem="TIMEOUT"),
            dict(stdout_sha=p.ZERO),
            dict(elapsed_ns=20_000_000_001),
        ]:
            with self.assertRaises(ValueError):
                r.receive(dict(transport(2, data), **flags), data, b"", bad, now)

    def test_static_response(self):
        first = self.sample()
        second = self.sample(first)
        for fields in (
            dict(fingerprint=p.ZERO),
            dict(chain=p.ZERO),
            dict(roles=[]),
            dict(boundary=1),
            dict(observed=first["observed"] + 301),
            dict(extra=1),
        ):
            raw = p.encode(dict(second, **fields)) + b"\n"
            with self.assertRaises(ValueError):
                r.validate(raw, self.packet(first), int(time.time()), first)

    def test_wire(self):
        source = Path(p.__file__).read_bytes().decode("ascii")
        self.assertNotIn("\r", source)
        cmd = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(source)
        self.assertEqual(shlex.split(cmd)[-1], source)
        self.assertLess(len(cmd), 26000)
        for raw in (self.packet() + b"\n", b"x" * 2049, b'{"a":1,"a":1}', self.packet()):
            started = time.monotonic_ns()
            proc = subprocess.Popen(
                ["/bin/sh", "-c", cmd],
                env={"HOME": self.home},
                shell=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.PIPE,
            )
            meta, out, err = field_capture.collect(proc, raw, started)
            self.assertEqual(err, b"")
            if raw == self.packet():
                row = r.receive(meta, out, err, raw, int(time.time()))
                if not Path(f"/proc/{os.getpid()}/fdinfo").is_dir():
                    self.assertEqual(row["failure"]["predicate"], "fdinfo_open")
                else:
                    self.assertIsNone(row["facts"])
            else:
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(json.loads(out)["failure"]["stage"], "input")

    def test_library_type_and_symlink(self):
        lib = self.f.root / "lib/libpython3.11.so"
        lib.unlink()
        lib.mkdir()
        self.refused("library", 2, "not_file_or_link", self.sample())

    def test_component_proof_tamper(self):
        first = self.sample()
        packet = json.loads(self.packet(first))
        packet["parts"][0] = "a" * 64
        with self.assertRaisesRegex(p.Failure, "chain_input"):
            p.parse(p.encode(packet))
        with patch.object(p.Sample, "inspect") as deep:
            packet["chain"] = p.digest(["p04-path-v2", self.scope, packet["parts"]])
            with self.assertRaisesRegex(p.Failure, "component_binding"):
                p.inspect(packet, self.home)
            deep.assert_not_called()

    def test_separate_processes_with_synthetic_mount(self):
        # Only inject the mount provider. The unmodified command is exercised in test_wire.
        src = Path(p.__file__).read_text(encoding="ascii")
        where = 'if __name__ == "__main__":'
        self.assertEqual(src.count(where), 1)
        src = src.replace(where, "mount = lambda fd, at: 10\n" + where)
        rows = []
        for _ in p.STEPS:
            packet = self.packet(*rows)
            start = time.monotonic_ns()
            proc = subprocess.Popen(
                ["/usr/bin/python3", "-I", "-S", "-B", "-c", src],
                env={"HOME": self.home},
                shell=False,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            meta, out, err = field_capture.collect(proc, packet, start)
            row = r.receive(meta, out, err, packet, int(time.time()), *rows)
            self.assertNotIn("failure", row)
            rows.append(row)
        self.assertEqual(rows[1]["facts"], rows[2]["facts"])

    def test_malformed_requests(self):
        for key, bad in [
            ("base", "/tmp/.."),
            ("base", "/tmp/x;id"),
            ("base", "//tmp"),
            ("logical", "miniconda3/envs/x/y"),
            ("system", "Z" * 64),
            ("policy", "any"),
            ("boundary", "all"),
            ("extra", 1),
        ]:
            with patch.dict(self.scope, {key: bad}), self.assertRaises(p.Failure):
                p.parse(self.packet())


if __name__ == "__main__":
    unittest.main()
