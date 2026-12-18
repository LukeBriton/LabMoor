"""Offline environment qualification using only disposable local fixtures."""

import base64
import errno
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import venv
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from labmoor import cli, state
from labmoor.environments import builder, checks, observe, spec, wheels, workflow
from labmoor.inventory import Host, save
from labmoor.private import Problem, write

FILE = "moorprobe-1.0-py3-none-any.whl"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def wheel(module=b"VALUE = 42\n", extra=b"", tag="py3-none-any", change=None):
    info = "moorprobe-1.0.dist-info/"
    files = {
        "moorprobe.py": module,
        info + "METADATA": b"Metadata-Version: 2.1\nName: moorprobe\nVersion: 1.0\n" + extra,
        info + "WHEEL": f"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: {tag}\n".encode(),
    }
    rows = []
    for k, v in files.items():
        h = base64.urlsafe_b64encode(hashlib.sha256(v).digest()).decode().rstrip("=")
        rows.append(f"{k},sha256={h},{len(v)}\n")
    files[info + "RECORD"] = ("".join(rows) + info + "RECORD,,\n").encode()
    if change:
        change(files)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, value in files.items():
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            z.writestr(item, value)
    return output.getvalue()


def config(root, raw):
    target = observe.target()
    return f"""version=1
host="local"
project="smoke"
source_sha256="{"a" * 64}"
entry="main.py"
test_version="imports_v1"
imports=["moorprobe"]
accelerator="cpu"
[target]
python="{target["python"]}"
platform="{target["platform"]}"
abi="{target["abi"]}"
[packages]
moorprobe="1.0"
[environment]
id="py"
kind="managed"
wheelhouse={json.dumps(str(root))}
[[wheels]]
name="moorprobe"
version="1.0"
file="{FILE}"
origin="synthetic"
bytes={len(raw)}
sha256="{sha(raw)}"
"""


class Local(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "实验 space"
        self.root.mkdir()
        self.cache = self.root / "wheels"
        self.cache.mkdir()
        self.file = self.root / "local.toml"
        self.home = self.root / "private"
        self.home.mkdir()
        self.store = self.home / "environments"
        self.raw = wheel()
        self.art = self.cache / FILE
        self.art.write_bytes(self.raw)
        self.original = config(self.cache, self.raw)
        self.declare(self.original)
        self.confirm = patch("labmoor.operation.confirm").start()
        self.addCleanup(patch.stopall)

    def declare(self, text):
        self.file.write_text(text, encoding="utf8")

    def run_cli(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            status = cli.main(["--home", str(self.home), "env", *map(str, args), "--json"])
        self.assertEqual(status, code, out.getvalue()[:512])
        body = json.loads(out.getvalue())
        self.assertEqual(body["ok"], code == 0)
        self.assertNotIn("HOST_SECRET", out.getvalue())
        return body

    def plan(self, action, previous=None, compare=None, code=0):
        args = ["plan", self.file, "--action", action]
        if previous:
            args += ["--record", previous["record"]]
        if compare:
            args += ["--compare", compare["record"]]
        return self.run_cli(*args, code=code)

    def perform(self, action, prior=None, compare=None, code=0):
        key = self.plan(action, prior, compare)["plan_digest"]
        return self.run_cli(action, self.file, "--confirm", key, code=code)

    def external(self, kind):
        root = self.root / "outside"
        venv.EnvBuilder(with_pip=False, symlinks=False).create(str(root))
        _, exe, site = observe.paths({}, root)
        (site / "moorprobe.py").write_bytes(b"ACTIVE = True\n")
        info = site / "moorprobe-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_bytes(b"Name: moorprobe\nVersion: 1.0\n")
        (site / "hook.pth").write_text("import sys; sys.exit(8)\n")
        if kind == "conda":
            meta = root / "conda-meta"
            meta.mkdir()
            write(meta / "python.json", dict(name="python", version=observe.target()["python"]))
        text = self.original.split('kind="managed"')[0]
        self.declare(
            text
            + f"""kind="{kind}"
root={json.dumps(str(root))}
python="{exe.relative_to(root).as_posix()}"
site="{site.relative_to(root).as_posix()}"
"""
        )
        return root, site

    def ready(self, row, code=0):
        return self.run_cli("ready", self.file, "--record", row["record"], code=code)


class Managed(Local):
    def test_real_venv_rebuild_validation_and_reuse(self):
        with (
            patch("socket.socket.connect", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
        ):
            built = self.perform("build")
        self.assertEqual(built["level"], "E0")
        self.assertFalse(self.ready(built, 3)["ready"])
        self.assertEqual(self.plan("reuse", built, code=3)["error"]["code"], "PREFIX_NOT_READY")
        first = self.perform("validate", built)
        self.assertEqual(first["level"], "E2")
        self.assertTrue(self.ready(first)["ready"])
        self.assertFalse(self.ready(first)["execution_authorized"])
        self.assertEqual(self.perform("reuse", first)["prefix"], first["prefix"])
        self.assertEqual(
            self.plan("validate", built, first, 3)["error"]["code"], "REBUILD_UNVERIFIED"
        )
        second = self.perform("build")
        result = self.perform("validate", second, first)
        self.assertEqual(result["level"], "E3")
        self.assertNotEqual(first["prefix"], result["prefix"])
        self.assertEqual(first["sample"]["resolution"], result["sample"]["resolution"])
        self.assertNotEqual(first["sample"]["binding"], result["sample"]["binding"])
        self.assertEqual(
            self.run_cli("inspect", "--record", first["record"])["history"]["validation"][
                "imports"
            ],
            ["moorprobe"],
        )
        self.assertEqual(self.confirm.call_count, 5)
        self.art.unlink()
        self.assertTrue(self.ready(first)["ready"])

    def test_missing_wheels_all_diagnostics_before_writes(self):
        self.art.unlink()
        self.declare(self.original.replace("[packages]", '[packages]\nabsent="2"'))
        reasons = self.plan("build", code=3)["error"]["reasons"]
        self.assertEqual([r["code"] for r in reasons], ["MISSING_LOCK", "MISSING_WHEEL"])
        self.assertFalse(self.store.exists())

    def test_incompatible_interpreter_abi_platform(self):
        for key, bad in (("python", "3.0.0"), ("abi", "other"), ("platform", "different")):
            with self.subTest(key=key):
                self.declare(self.original.replace(observe.target()[key], bad))
                result = self.plan("build", code=3)
                self.assertIn(
                    key.upper() + "_MISMATCH", [r["code"] for r in result["error"]["reasons"]]
                )

    def test_corrupt_locked_wheel_and_origin_change(self):
        self.art.write_bytes(b"x" + self.raw[1:])
        self.assertEqual(self.plan("build", code=3)["error"]["reasons"][0]["code"], "ARTIFACT_HASH")
        self.art.write_bytes(self.raw)
        key = self.plan("build")["plan_digest"]
        self.declare(self.original.replace("synthetic", "different"))
        self.assertEqual(
            self.run_cli("build", self.file, "--confirm", key, code=3)["error"]["code"],
            "PREVIEW_CHANGED",
        )
        self.confirm.assert_not_called()

    def test_wheel_structure_and_record(self):
        lock = spec.load(self.file)["wheels"][0]
        samples = [
            (wheel(change=lambda files: files.update({"../escape": b"a"})), "WHEEL_LAYOUT"),
            (wheel(change=lambda files: files.update({"moorprobe.py": b"other"})), "WHEEL_RECORD"),
            (wheel(extra=b"Requires-Dist: bad\n"), "UNSUPPORTED_DEPENDENCIES"),
            (wheel(tag="cp311-cp311-linux_x86_64"), "INCOMPATIBLE_WHEEL"),
            (b"bad", "INVALID_WHEEL"),
        ]
        for data, code in samples:
            with self.subTest(code=code), self.assertRaisesRegex(Problem, code):
                wheels.parse(data, lock)

    def test_paths_and_sizes(self):
        for before, after in (
            (FILE, "../" + FILE),
            (FILE, "D:evil.whl"),
            (FILE, "source.tar.gz"),
            (str(len(self.raw)), "99999999"),
            ("synthetic", "https://HOST_SECRET"),
        ):
            with self.subTest(after=after):
                self.declare(self.original.replace(before, after, 1))
                self.plan("build", code=2)
        self.declare(config(self.root, self.raw))
        self.assertEqual(self.plan("build", code=2)["error"]["code"], "OVERLAPPING_ROOTS")
        self.assertFalse(self.store.exists())

    def test_hardlink_cache(self):
        os.link(self.art, self.root / "other.whl")
        self.assertEqual(self.plan("build", code=3)["error"]["reasons"][0]["code"], "UNSAFE_PATH")

    @unittest.skipIf(os.name == "nt", "real POSIX links")
    def test_cache_component_symlink(self):
        alias = self.root / "alias"
        alias.symlink_to(self.cache, target_is_directory=True)
        self.declare(config(alias, self.raw))
        self.assertEqual(self.plan("build", code=3)["error"]["reasons"][0]["code"], "UNSAFE_PATH")

    def test_unapproved_and_wrong_action(self):
        key = self.plan("build")["plan_digest"]
        self.run_cli("associate", self.file, "--confirm", key, code=3)
        self.confirm.side_effect = Problem("OPERATOR_REQUIRED", 3)
        self.run_cli("build", self.file, "--confirm", key, code=3)
        self.assertFalse((self.store / "prefixes").exists())
        self.assertFalse((self.store / "consumed").exists())

    def test_expiry_and_changed_during_approval(self):
        key = self.plan("build")["plan_digest"]
        with patch.object(workflow, "now", return_value="2100-01-01T00:00:00+00:00"):
            self.run_cli("build", self.file, "--confirm", key, code=3)
        self.confirm.side_effect = lambda *_: self.art.write_bytes(b"replacement")
        self.run_cli("build", self.file, "--confirm", key, code=3)
        self.assertFalse((self.store / "prefixes").exists())

    def test_failures_do_not_repair_or_reuse(self):
        prior = self.perform("validate", self.perform("build"))
        for exc, reason in (
            (OSError(errno.ENOSPC, "x"), "DISK_FULL"),
            (KeyboardInterrupt(), "INTERRUPTED"),
            (RuntimeError(), "LOCAL_IO"),
        ):
            with (
                self.subTest(reason=reason),
                patch.object(venv.EnvBuilder, "setup_python", side_effect=exc),
            ):
                failed = self.perform("build", code=5)
                self.assertEqual(failed["error"]["code"], reason)
                self.assertTrue(
                    (self.store / "prefixes" / failed["prefix"] / "pyvenv.cfg").exists()
                )
                self.assertFalse(failed["ready"])
                self.ready(failed, 3)
                self.plan("validate", failed, code=3)
                self.run_cli("build", self.file, "--confirm", failed["plan_digest"], code=3)
                self.assertTrue(self.ready(prior)["ready"])

    def test_installed_drift_and_no_implicit_repair(self):
        result = self.perform("validate", self.perform("build"))
        root = self.store / "prefixes" / result["prefix"]
        injected = root / "added"
        injected.write_bytes(b"x")
        self.assertIn("evidence.installed", self.ready(result, 3)["drift"])
        self.plan("reuse", result, code=3)
        self.assertEqual(injected.read_bytes(), b"x")

    def test_failed_import_not_ready(self):
        bad = wheel(b"raise ImportError('HOST_SECRET')\n")
        self.art.write_bytes(bad)
        self.declare(config(self.cache, bad))
        built = self.perform("build")
        outcome = self.perform("validate", built, code=5)
        self.assertEqual(outcome["error"]["code"], "IMPORT_FAILED")
        self.ready(outcome, 3)
        self.assertFalse(self.ready(built, 3)["ready"])

    def test_import_network_guard(self):
        bad = wheel(b"import socket\nsocket.socket()\n")
        self.art.write_bytes(bad)
        self.declare(config(self.cache, bad))
        self.assertEqual(
            self.perform("validate", self.perform("build"), code=5)["error"]["code"],
            "IMPORT_FAILED",
        )


class External(Local):
    def test_explicit_minimal_cpu_check(self):
        self.external("system")
        self.declare(self.file.read_text(encoding="utf8").replace('["moorprobe"]', "[]"))
        approved = self.perform("validate", self.perform("associate"))
        self.assertEqual(approved["validation"]["smoke"], sha(b"labmoor-cpu-v1"))
        self.assertEqual(approved["level"], "E1")

    @unittest.skipUnless(os.name == "posix", "Linux interpreter symlink")
    def test_venv_requires_exact_approved_link_target(self):
        root, site = self.external("venv")
        env = spec.load(self.file)["environment"]
        exe = root / env["python"]
        exe.unlink()
        exe.symlink_to(observe.base())
        self.plan("associate", code=3)
        text = self.file.read_text(encoding="utf8")
        self.declare(text + "python_target=" + json.dumps(str(observe.base())) + "\n")
        checked = self.perform("validate", self.perform("associate"))
        self.assertTrue(self.ready(checked)["ready"])
        exe.unlink()
        exe.symlink_to("python3")
        self.assertEqual(self.ready(checked, 3)["reasons"][0]["code"], "ENV_UNSAFE_PATH")

    def test_readiness_observed_binding_and_evidence_limits(self):
        self.external("venv")
        text = self.file.read_text(encoding="utf8")
        row = self.perform("validate", self.perform("associate"))

        def assess(expected, code):
            return self.run_cli(
                "ready", self.file, "--record", row["record"], "--expect", expected, code=code
            )

        self.assertTrue(assess(row["sample"]["binding"], 0)["ready"])
        self.assertEqual(assess("0" * 64, 3)["reasons"][0]["code"], "BINDING_CONFLICT")
        for key in ("argv_sha256", "source_sha256"):
            if key == "argv_sha256":
                self.declare('argv_sha256="' + "b" * 64 + '"\n' + text)
            else:
                self.declare(text.replace("a" * 64, "f" * 64))
            self.assertEqual(self.ready(row, 3)["error"]["code"], "DECLARATION_CHANGED")

    def test_abi_rejected_before_import(self):
        _, site = self.external("venv")
        self.declare(
            self.file.read_text(encoding="utf8").replace(observe.target()["abi"], "different")
        )
        assoc = self.perform("associate")
        result = self.perform("validate", assoc, code=5)
        self.assertEqual(result["error"]["code"], "RUNTIME_MISMATCH")
        self.assertFalse(result["ready"])

    def test_resource_preflight_without_validation(self):
        self.assertEqual(
            self.run_cli("ready", self.file, code=3)["reasons"], [dict(code="VALIDATION_REQUIRED")]
        )
        self.assertFalse(self.store.exists())

    def test_system_association_without_execution(self):
        root, site = self.external("system")
        with patch("subprocess.Popen", side_effect=AssertionError):
            row = self.perform("associate")
            self.assertEqual(row["level"], "E0")
            self.assertIsNone(row["sample"]["evidence"]["python"])
            self.assertEqual(row["sample"]["evidence"]["packages"]["moorprobe"], "1.0")
            self.assertFalse(self.ready(row, 3)["ready"])
        self.assertTrue((site / "hook.pth").exists())

    def test_external_venv_drift_and_read_only(self):
        root, site = self.external("venv")
        before = builder.inventory(root)
        assoc = self.perform("associate")
        checked = self.perform("validate", assoc)
        self.assertEqual(checked["level"], "E1")
        self.assertEqual(before, builder.inventory(root))
        self.assertTrue(self.ready(checked)["ready"])
        module = site / "moorprobe.py"
        module.write_bytes(b"ACTIVE = False\n")
        drift = self.run_cli("drift", self.file, "--record", checked["record"], code=3)
        self.assertIn("evidence.imports", drift["drift"])
        self.assertIsNone(drift["level"])
        self.assertEqual(drift["historical_level"], "E1")
        self.plan("validate", assoc, code=3)
        self.assertEqual(self.plan("build", code=2)["error"]["code"], "INVALID_ACTION")

    def test_conda_records_and_activation_ignored(self):
        root, site = self.external("conda")
        (root / "activate").write_bytes(b"never used")
        meta = root / "conda-meta"
        write(meta / "torch.json", dict(name="torch", version="2.5+cu124"))
        write(meta / "runtime.json", dict(name="cuda-runtime", version="12.4"))
        result = self.perform("associate")
        cuda = result["sample"]["evidence"]["cuda"]
        self.assertEqual(
            cuda,
            dict(
                driver_cuda=None,
                toolkit=None,
                cuda_runtime="12.4",
                torch="2.5+cu124",
                torch_cuda="124",
            ),
        )
        (meta / "torch.json").write_bytes(b'{"name":"HOST_SECRET","version":true}')
        self.assertIn(
            "ENV_MALFORMED_METADATA", [x["code"] for x in self.ready(result, 3)["reasons"]]
        )
        self.plan("associate", code=3)

    def test_missing_and_inaccessible(self):
        root, site = self.external("venv")
        with patch.object(observe, "metadata", side_effect=PermissionError):
            self.assertEqual(
                self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_INACCESSIBLE"
            )
        (root / "pyvenv.cfg").write_bytes(b"junk")
        self.assertEqual(
            self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_MALFORMED_METADATA"
        )
        (root / "pyvenv.cfg").unlink()
        self.assertEqual(
            self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_MISSING"
        )

    def test_unsafe_packages_and_imports(self):
        _, site = self.external("venv")
        meta = site / "moorprobe-1.0.dist-info" / "METADATA"
        meta.write_bytes(b"Name: moorprobe\nName: unexpected\nVersion: 1.0\n")
        self.plan("associate", code=3)
        content = self.file.read_text(encoding="utf8")
        for bad in ("os", "x;bad", "../outside", "sitecustomize"):
            self.declare(content.replace('["moorprobe"]', f'["{bad}"]'))
            self.plan("associate", code=2)

    def test_cached_host_authorization_and_staleness(self):
        anchor = self.root / "anchor"
        anchor.write_bytes(b"synthetic")
        host = Host(
            "demo",
            "demo",
            "demo",
            "example.invalid",
            22,
            "testing",
            str(self.root / "absent"),
            str(anchor),
            "native",
        )
        save(self.home, host, host.profile)
        scope = dict(system=False, gpu=False, envs=["envs/one", "envs/two"])
        grant = state.authorize(self.home, host, scope, state.binding(host, scope))
        row = dict(
            version=1,
            host=host.id,
            binding=grant["binding"],
            ttl=state.TTL,
            scope=state.scope_info(scope),
            observed_at=state.now().isoformat(),
            failure=None,
            data=dict(
                version=1,
                os="Linux",
                arch="x86_64",
                environments=[
                    dict(
                        kind="venv", python="3.11", torch=None, torch_cuda=None, cuda_runtime=None
                    ),
                    dict(
                        kind="conda",
                        python="3.12",
                        torch="2.2",
                        torch_cuda="121",
                        cuda_runtime="12.1",
                    ),
                ],
            ),
        )
        file = state.record_path(self.home, host, "cache")
        write(file, row)
        contents = self.original.split('kind="managed"')[0].replace('host="local"', 'host="demo"')
        self.declare(contents + 'kind="cached"\nroot="envs/two"\n')
        with patch("labmoor.transport.inspect_host", side_effect=AssertionError):
            result = self.perform("associate")
            self.assertEqual(result["sample"]["observed_at"], row["observed_at"])
            self.assertEqual(result["sample"]["evidence"]["kind"], "conda")
            self.plan("validate", result, code=2)
            write(file, dict(row, observed_at="2001-01-01T00:00:00+00:00"))
            self.assertEqual(
                self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_CACHE_STALE"
            )
            self.declare(contents + 'kind="cached"\nroot="envs/three"\n')
            self.assertEqual(
                self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_NOT_AUTHORIZED"
            )

    def test_accelerator_compatibility_is_unverified(self):
        self.external("venv")
        text = self.file.read_text(encoding="utf8").replace('"cpu"', '"cuda"')
        self.declare(text + '\n[cuda]\ndriver_cuda="12.5"\ntoolkit="12.0"\n')
        with patch("subprocess.Popen", side_effect=AssertionError):
            assoc = self.perform("associate")
            self.plan("validate", assoc, code=3)
        obs = assoc["sample"]["evidence"]
        obs["cuda"] = dict(
            driver_cuda="12.5", toolkit="11.9", torch="2.1", cuda_runtime="12.0", torch_cuda="120"
        )
        d = spec.load(self.file)
        self.assertIn(dict(code="CUDA_MISMATCH", field="toolkit"), observe.diagnostics(d, obs))
        obs["cuda"]["toolkit"] = "12.0"
        self.assertEqual(observe.diagnostics(d, obs), [dict(code="GPU_UNVERIFIED")])

    def test_changed_test_and_approval_record(self):
        self.external("venv")
        row = self.perform("associate")
        self.declare(self.file.read_text(encoding="utf8").replace("imports_v1", "imports_v2"))
        self.assertEqual(self.ready(row, 3)["error"]["code"], "DECLARATION_CHANGED")
        file = self.store / "results" / (row["record"] + ".json")
        file.write_bytes(file.read_bytes().replace(b'"E0"', b'"E4"'))
        self.assertEqual(
            self.run_cli("inspect", "--record", row["record"], code=3)["error"]["code"],
            "INVALID_RECORD",
        )


class Review(Local):
    def test_direct_validation_timeout_is_reaped(self):
        _, site = self.external("venv")
        (site / "moorprobe.py").write_bytes(b"import time\ntime.sleep(30)\n")
        d = spec.load(self.file)
        children = []
        popen = subprocess.Popen

        def launch(*args, **kwargs):
            child = popen(*args, **kwargs)
            children.append(child)
            return child

        with (
            patch.object(checks, "TIMEOUT_SECONDS", 0.5),
            patch("subprocess.Popen", side_effect=launch),
            self.assertRaisesRegex(Problem, "VALIDATION_TIMEOUT"),
        ):
            checks.validate(d, None)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())
        self.assertTrue(children[0].stdout.closed and children[0].stderr.closed)

    def test_reconstruction_requires_same_validation(self):
        first = self.perform("validate", self.perform("build"))
        second = self.perform("build")
        self.assertNotEqual(
            first["sample"]["evidence"]["root_identity"],
            second["sample"]["evidence"]["root_identity"],
        )
        with patch.object(
            checks, "validate", return_value=dict(first["validation"], smoke="0" * 64)
        ):
            result = self.perform("validate", second, first, code=5)
        self.assertEqual(result["error"]["code"], "REBUILD_MISMATCH")
        self.assertFalse(result["ready"])

    def test_name_alias_and_conflict(self):
        root, site = self.external("conda")
        file = root / "conda-meta" / "one.json"
        write(file, dict(name="Demo.Library", version="1.0"))
        other = site / "demo_library-2.dist-info"
        other.mkdir()
        meta = other / "METADATA"
        meta.write_bytes(b"Name: demo--library\nVersion: 2.0\n")
        self.assertEqual(
            self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_PACKAGE_CONFLICT"
        )
        meta.write_bytes(b"Name: demo--library\nVersion: 1.0\n")
        content = self.file.read_text(encoding="utf8")
        self.declare(content.replace("[packages]", '[packages]\n"demo.library"="1.0"'))
        row = self.perform("associate")["sample"]
        self.assertEqual(row["issues"], [])
        self.assertEqual(row["evidence"]["packages"]["demo_library"], "1.0")
        self.declare(
            content.replace("[packages]", '[packages]\n"demo.library"="1.0"\ndemo_library="1.0"')
        )
        self.plan("associate", code=2)

    def test_duplicate_conda_builds(self):
        root, _ = self.external("conda")
        for build in ("a", "b"):
            write(
                root / "conda-meta" / (build + ".json"), dict(name="same", version="1", build=build)
            )
        self.assertEqual(
            self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_PACKAGE_CONFLICT"
        )

    def test_unverified_conda_layout(self):
        root, site = self.external("conda")
        d = spec.load(self.file)
        exe = root / d["environment"]["python"]
        os.link(exe, root / "hardlink")
        self.assertEqual(
            self.plan("associate", code=3)["error"]["reasons"][0]["code"], "ENV_UNSAFE_PATH"
        )
        (root / "hardlink").unlink()
        (site / "moorprobe.py").rename(site / "moorprobe.so")
        row = self.perform("associate")
        self.assertIn(dict(code="IMPORT_UNVERIFIED", module="moorprobe"), row["sample"]["issues"])
        self.plan("validate", row, code=3)

    def test_independent_module_substitution(self):
        first = self.perform("validate", self.perform("build"))
        install = builder.install

        def changed(prefix, d, source):
            install(prefix, d, source)
            _, _, site = observe.paths({}, prefix)
            (site / "moorprobe.py").write_bytes(b"VALUE = 43\n")

        with patch.object(builder, "install", side_effect=changed):
            altered = self.perform("build", code=5)
        self.assertEqual(altered["error"]["code"], "INSTALL_MISMATCH")
        self.assertTrue(self.ready(first)["ready"])

    def test_validation_output_limits_and_noisy_imports(self):
        _, site = self.external("venv")
        for code, source in [
            ("VALIDATION_STDERR", b"import sys\nsys.stderr.write('HOST_SECRET')\n"),
            ("VALIDATION_OUTPUT_LIMIT", b"import sys\nsys.stderr.write('e'*4097)\n"),
            ("VALIDATION_OUTPUT_LIMIT", b"print('o'*4097)\n"),
            ("IMPORT_FAILED", b"raise SystemExit(10)\n"),
        ]:
            with self.subTest(code=code):
                (site / "moorprobe.py").write_bytes(source)
                row = self.perform("validate", self.perform("associate"), code=5)
                self.assertEqual(row["error"]["code"], code)
                self.assertFalse(row["ready"])

    def test_smoke_scope(self):
        self.external("system")
        self.declare(self.file.read_text(encoding="utf8").replace('["moorprobe"]', "[]"))
        verified = self.perform("validate", self.perform("associate"))
        for row in (verified, self.ready(verified)):
            self.assertEqual(row["ready_scope"], "cpu_interpreter")
            self.assertEqual(row["project_compatibility"], "unverified")
            self.assertFalse(row["execution_authorized"])


class Resources(Local):
    def setUp(self):
        super().setUp()
        self.data = self.root / "resources"
        self.data.mkdir()
        self.target = self.data / "样本"
        self.target.write_bytes(b"test")
        self.weight = self.data / "model"
        self.weight.write_bytes(b"model")
        self.resources = ""
        self.maps = []
        for kind, p in (("dataset", self.target), ("model", self.weight)):
            self.resources += f"""
[[resources]]
kind="{kind}"
id="demo"
version="v1"
sha256="{sha(p.read_bytes())}"
"""
            self.maps.append(f"""
[[mappings]]
host="local"
kind="{kind}"
id="demo"
version="v1"
root={json.dumps(str(self.data))}
path="{p.name}"
""")
        self.text = self.original + self.resources + "".join(self.maps)
        self.declare(self.text)

    def test_absent_version_and_conflicts(self):
        self.target.unlink()
        self.declare(
            self.original + self.resources + self.maps[0] + self.maps[1].replace("v1", "v2")
        )
        self.assertEqual(
            [r["code"] for r in self.run_cli("discover", self.file)["observation"]["issues"]],
            ["RESOURCE_MISSING", "RESOURCE_VERSION_MISMATCH"],
        )
        self.declare(self.original + self.resources + self.maps[1] * 2)
        self.assertEqual(
            [r["code"] for r in self.run_cli("discover", self.file)["observation"]["issues"]],
            ["RESOURCE_UNMAPPED", "RESOURCE_CONFLICT"],
        )
        self.assertFalse(self.target.exists())
        self.assertEqual(self.weight.read_bytes(), b"model")

    def test_binding_and_change_stops_reuse(self):
        row = self.perform("validate", self.perform("build"))
        self.assertEqual(len(self.ready(row)["observed"]["resources"]), 2)
        self.weight.write_bytes(b"changed")
        result = self.ready(row, 3)
        self.assertIn("binding", result["drift"])
        self.assertEqual(result["reasons"][0]["code"], "RESOURCE_CONTENT_CHANGED")
        self.plan("reuse", row, code=3)
        self.assertEqual(self.weight.read_bytes(), b"changed")
        self.declare(self.text.replace('version="v1"', 'version="v2"'))
        self.assertEqual(self.ready(row, 3)["error"]["code"], "DECLARATION_CHANGED")

    def test_no_fallback_to_another_host_or_path_escape(self):
        for root in (r"C:\foreign\cache", "/foreign/cache"):
            other = self.maps[0].replace('"local"', '"elsewhere"')
            self.declare(
                self.original
                + self.resources
                + other.replace(json.dumps(str(self.data)), json.dumps(root))
            )
            obs = self.run_cli("discover", self.file)["observation"]
            self.assertEqual([x["code"] for x in obs["issues"]], ["RESOURCE_UNMAPPED"] * 2)
        self.declare(self.text.replace('path="model"', 'path="../outside"'))
        self.run_cli("discover", self.file, code=2)
