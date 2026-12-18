"""Offline Linux fixtures only. Never use an operator inventory or start a Runner."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))

import residual as r

from labmoor.execution import bundle
from labmoor.snapshot import policy, wire

EXAMPLES = Path(__file__).resolve().parents[3] / "examples/snapshot-project"


def digest(obj):
    return r.sha(r.encode(obj))


def write(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def fixture(base, active):
    root = base / r.RUNNER
    root.mkdir()
    package = root / r.ARCHIVE
    write(package, bundle.archive(snapshot=True))
    account, boot = r.identity(base, base.stat())
    files = {name: (EXAMPLES / name).read_bytes() for name in r.FILES}
    source = b"".join(files.values())
    write(root / r.SOURCE, source)
    items = [dict(path=k, bytes=len(v), sha256=r.sha(v)) for k, v in files.items()]
    manifest = dict(version=1, bytes=len(source), files=items)
    desc = dict(
        snapshot=policy.manifest_id(manifest),
        manifest=manifest,
        entry="main.py",
        artifacts=dict(paths=["report.txt"], count=1, file_bytes=4096, total_bytes=4096),
    )
    cases = []
    for steps in (420, 10):
        key = str(uuid4())
        job = root / ("job-" + key)
        folder = root / key
        work = job / "work"
        out = work / "out"
        out.mkdir(parents=True)
        folder.mkdir()
        ids = dict(run_id=str(uuid4()), attempt_id=key, runner=r.PACKAGE)
        launcher = wire.launcher(ids, desc)
        spec = dict(uid=os.getuid(), argv=[str(steps)], entry_sha256=r.sha(launcher))
        sub = dict(**ids, input_digest=r.sha(source), submission_digest=digest(ids), spec=spec)
        context = dict(submission=sub, descriptor=desc)
        write(job / "context.json", r.encode(context))
        write(job / "launch.py", launcher)
        write(job / "incoming", source)
        for name, data in files.items():
            write(work / name, data)
        msg = files["message.txt"]
        report = out / "report.txt"
        write(report, msg)
        generation = r.fingerprint("artifact", [policy.identity(report.stat()), r.sha(msg)])
        write(folder / "stdout", b"".join(str(i).encode() + b" " + msg for i in range(steps)))
        write(folder / "stderr", b"finished\n")
        proof = dict(**sub, snapshot=desc["snapshot"])
        for path in (work, out, folder / "stdout", folder / "stderr"):
            st = path.stat()
            proof[path.name] = r.fingerprint("inode", [st.st_dev, st.st_ino])
        write(folder / "verified.json", r.encode(proof))
        process = dict(pid=2**31 - 2, uid=os.getuid(), start=1)
        if active:
            fields = Path("/proc/self/stat").read_bytes().rsplit(b") ", 1)[1].split()
            process.update(pid=os.getpid(), start=int(fields[19]))
        history = [
            dict(kind="accepted", payload=dict(boot=boot)),
            dict(kind="supervisor", payload=process),
            dict(kind="started", payload=process),
            dict(kind="exited", payload=dict(code=0)),
        ]
        receipt = dict(submission=sub, events=history)
        write(folder / "receipt.json", r.encode(dict(**receipt, claim="a" * 64)))
        cases.append([key, digest(context), digest(receipt), digest(proof), generation])
    created = [digest(r.entry(p.stat())) for p in (root, package)]
    links = [p.stat().st_nlink for p in (root, job, work, out, folder)]
    return dict(account=account, created=created, cases=cases, directory_links=links)


def tree(root):
    rows = {}
    for path in (root, *root.rglob("*")):
        if path.is_symlink():
            rows[path] = os.readlink(path)
        else:
            rows[path] = (
                r.snapshot(path.stat()),
                r.sha(path.read_bytes()) if path.is_file() else "",
            )
    return rows


class Inventory(unittest.TestCase):
    def exercise(self, case, stage):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            home = Path(temp)
            req = fixture(home, case == "active")
            root = home / r.RUNNER
            a, b = (x[0] for x in req["cases"])
            job = root / ("job-" + a)
            out = job / "work/out/report.txt"
            if case == "extra":
                write(root / "other", b"")
            if case == "missing":
                (root / b / "stderr").unlink()
            if case == "symlink":
                (job / "incoming").unlink()
                (job / "incoming").symlink_to(root / r.SOURCE)
            if case == "hardlink":
                (home / "alias").hardlink_to(root / a / "stdout")
            if case == "archive":
                (root / r.ARCHIVE).write_bytes(b"wrong")
            if case == "permissions":
                (root / a).chmod(0o755)
            if case == "duplicate":
                req["cases"][1][0] = a
            if case == "account":
                req["account"] = "0" * 64
            if case == "root":
                req["created"][0] = "0" * 64
            if case == "links":
                req["directory_links"][0] = 2
            if case == "receipt":
                req["cases"][1][2] = "0" * 64
            if case == "proof":
                req["cases"][0][3] = "0" * 64
            if case == "log":
                (root / a / "stdout").write_bytes(b"wrong")
            if case == "source":
                (job / "work/main.py").write_bytes(b"changed")
            if case == "artifact":
                write(home / "new", out.read_bytes())
                (home / "new").replace(out)
            packet = r.encode(req) + b"\n"
            script = Path(r.__file__).read_bytes().decode("ascii")
            cmd = "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(script) + " " + r.sha(packet)
            if case == "input":
                packet += b"\n"
            before = tree(root)
            child = subprocess.run(
                shlex.split(cmd)[1:],
                input=packet,
                env={"HOME": temp, "LC_ALL": "C.UTF-8"},
                cwd=temp,
                capture_output=True,
                timeout=20,
                check=True,
            )
            self.assertEqual(child.stderr, b"")
            self.assertLessEqual(len(child.stdout), 8192)
            result = json.loads(child.stdout)
            self.assertEqual(child.stdout, r.encode(result) + b"\n")
            self.assertEqual(tree(root), before)
            self.assertEqual(result["stage"], stage)
            if case == "ok":
                self.assertIs(result["ok"], True, (result["stage"], result.get("error")))
                self.assertEqual(len(result["objects"]), 33)
                self.assertEqual(len(result["hashes"]), 24)
                self.assertEqual(list(result["processes"].values()), ["absent"] * 4)
            else:
                self.assertIs(result["ok"], False)
                if case == "active":
                    self.assertEqual(result["processes"], {"A-supervisor": "present"})

    def test_inventory(self):
        self.assertNotEqual(os.getuid(), 0)
        previous = os.umask(0o077)
        self.addCleanup(os.umask, previous)
        cases = {
            "ok": "complete",
            "input": "input",
            "account": "input",
            "duplicate": "input",
            "root": "root",
            "links": "root",
            "extra": "root",
            "missing": "B-attempt",
            "symlink": "A-incoming",
            "hardlink": "A-stdout",
            "permissions": "A-attempt",
            "archive": "archive",
            "source": "A-main.py",
            "log": "A-stdout",
            "artifact": "A-report",
            "proof": "A-verified",
            "receipt": "B-receipt",
            "active": "processes",
        }
        for case, stage in cases.items():
            with self.subTest(case=case):
                self.exercise(case, stage)


if __name__ == "__main__":
    unittest.main()
