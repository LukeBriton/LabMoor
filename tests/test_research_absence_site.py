"""Exercise the fixed site reader with real Linux FDs in a private local fixture only."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

from labmoor.private import digest, encode
from labmoor.research import absence, absence_site, deployment, physical, refusals, survey


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0, "non-root local Linux")
class SiteRead(unittest.TestCase):
    def test_fixed_command(self):
        import pwd

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            storage = physical.storage(str(root), {})
            fs = storage["path"]["chain"][-1]["mount"]["fs"]
            if fs not in physical.LOCAL and fs not in ("wslfs", "overlay", "tmpfs", "zfs"):
                self.skipTest("unsupported fixture filesystem")
            user = pwd.getpwuid(os.getuid()).pw_name
            runner = deployment.LEGACY_SHA
            target = dict(
                account=user,
                node=digest(physical.system_identity(user)),
                root=str(root),
                storage=digest(storage["path"]),
                folder="lm3-" + uuid4().hex,
                runner=runner,
                cooperative=True,
            )
            folder = root / target["folder"]
            folder.mkdir(mode=0o700)
            archive = folder / ("runner-" + runner + ".pyz")
            data = deployment.archive(deployment.LEGACY)
            archive.write_bytes(data)
            archive.chmod(0o600)
            proof = dict(
                binding=digest(target),
                directory=physical.identity(folder.stat()),
                archive=physical.identity(archive.stat()),
                bytes=len(data),
            )
            descriptor = folder / "deployment.json"
            descriptor.write_bytes(encode(proof))
            descriptor.chmod(0o600)
            attempt = str(uuid4())
            request = dict(
                version=refusals.ABSENCE,
                attempt=attempt,
                proof=digest(proof),
                target=target,
                expires=int(time.time()) - 360,
                evidence=digest("synthetic"),
            )

            def run(body, program):
                args = shlex.split(program)[1:]
                result = subprocess.run(
                    args,
                    input=encode(body),
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                self.assertEqual(result.stderr, b"")
                return json.loads(result.stdout)

            program = absence.command()
            if fs not in physical.LOCAL:
                # The unmodified program must reject even our own unsupported test volume.
                self.assertEqual(run(request, program), {"absent": False})
                source = Path(physical.__file__).read_text(encoding="utf-8")
                source += "\nLOCAL=(*LOCAL," + repr(fs) + ",)\n"
                source += Path(absence_site.__file__).read_text(encoding="utf-8")
                program = survey.fixed(source + "\nsite_main()\n")
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            result = run(request, program)
            self.assertTrue(result["absent"])
            self.assertEqual(result["request"], digest(request))
            self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})
            for change in (
                dict(attempt="../other"),
                dict(extra=1),
                dict(proof="0" * 64),
                dict(expires=int(time.time()) + 120),
                dict(target=dict(target, node="0" * 64)),
                dict(target=dict(target, storage="0" * 64)),
            ):
                self.assertEqual(run(dict(request, **change), program), {"absent": False})
            existing = folder / attempt
            existing.mkdir(mode=0o700)
            self.assertEqual(run(request, program), {"absent": False})
            existing.rmdir()
            existing.symlink_to(folder / "missing")
            self.assertEqual(run(request, program), {"absent": False})
            existing.unlink()
            descriptor.write_bytes(b"{}")
            self.assertEqual(run(request, program), {"absent": False})
            descriptor.write_bytes(encode(proof))
            archive.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            self.assertEqual(run(request, program), {"absent": False})
