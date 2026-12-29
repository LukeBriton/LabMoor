"""Full v3 limits on disposable projects. Linux runs real processes with a local transport."""

import hashlib
import os
import shlex
import time
from contextlib import contextmanager
from dataclasses import asdict, replace
from unittest.mock import patch

import pytest
from test_research_access import target
from test_research_control import authorize
from test_research_reading import advance, start
from test_research_worker import linux, local_boot, make_sub

from labmoor import operator_limits, transport
from labmoor.private import Problem, decode, write
from labmoor.research import (
    access,
    control,
    deployment,
    records,
    results,
    survey,
    verification,
    workspace,
)
from labmoor.research import protocol as wire
from labmoor.workbench.service import Service

SOURCE = b"""import os
import sys
from pathlib import Path
files = list(Path("lib").glob("*.txt"))
assert len(files) == 255
assert sum(f.stat().st_size for f in files) + Path("main.py").stat().st_size == 8388608
assert max(f.stat().st_size for f in files) == 2097152
assert sys.argv[1:] == ["a b", "$HOME;exit 8"]
assert os.environ["CUDA_VISIBLE_DEVICES"] == ""
sys.stdout.buffer.write(b"x" * 524287 + "\\u6d4b\\u8bd5\\n".encode())
sys.stderr.buffer.write(b"y" * 524288 + b"end\\n")
out = Path(os.environ["LABMOOR_OUTPUT_DIR"])
with (out / "measure.txt").open("xb") as f:
    for i in range(32):
        f.write(bytes([65 + i % 26]) * 524288)
"""


def project(root):
    folder = root / "lib"
    folder.mkdir(parents=True)
    (root / "main.py").write_bytes(SOURCE)
    files = ["main.py"]
    left = wire.SOURCE - len(SOURCE)
    for i in range(255):
        n = wire.PER_FILE if not i else left // (255 - i)
        name = f"lib/表 {i:03}.txt"
        (root / name).write_bytes(b"a" * n)
        left -= n
        files.append(name)
    assert left == 0
    return dict(root=str(root), files=files)


def test_manifest_and_contract_limits_are_separate_from_raw_bytes():
    files = [
        dict(path=f"pkg/{i:03}/" + "x" * 100 + ".py", bytes=1, sha256="0" * 64) for i in range(256)
    ]
    with pytest.raises(Problem, match="MANIFEST_LIMIT"):
        wire.manifest(dict(version=3, files=files, bytes=256))
    sub = make_sub(dict(node="0" * 64))
    sub["contract"]["inputs"]["argv"] = ["测" * 512] * 64
    with pytest.raises(Problem, match="CONTRACT_LIMIT"):
        wire.contract(sub["contract"])


def test_boundary_errors_are_distinct_and_local(tmp_path):
    root = tmp_path.resolve()
    home = root / "controller"
    target(home)
    base = root / "project"
    spec = project(base)
    files = spec["files"]
    info, raw = workspace.select(home, spec, files)
    assert len(raw) == wire.SOURCE and len(wire.unpack(info["manifest"], raw)) == 256
    with pytest.raises(Problem):
        workspace.select(home, spec, files + ["extra.py"])
    with (base / files[1]).open("ab") as f:
        f.write(b"\n")
    with pytest.raises(Problem, match="FILE_LIMIT"):
        workspace.select(home, spec, files)
    with (base / files[1]).open("r+b") as f:
        f.truncate(wire.PER_FILE)
    with (base / files[2]).open("ab") as f:
        f.write(b"\n")
    with pytest.raises(Problem, match="SOURCE_LIMIT"):
        workspace.select(home, spec, files)
    assert not (home / "transport").exists()


@contextmanager
def isolated(home, root, *, mode="external-overlay"):
    import pwd

    root.mkdir(mode=0o700)
    host = replace(target(home), user=pwd.getpwuid(os.getuid()).pw_name, mode=mode)
    write(home / "inventory.json", dict(version=1, hosts=[asdict(host)]))
    config = dict(root=str(root), resources={}, aliases={}, catalog={}, environments={})
    scope = survey.validate(config)
    auth = authorize(home, host, ["survey", "observe"], scope)
    pipe = transport._run

    def local(argv, payload, timeout, **options):
        assert argv[-2] == host.address
        return pipe(shlex.split(argv[-1])[1:], payload, timeout, **options)

    with patch.object(transport, "_run", side_effect=local):
        report = survey.inspect(home, host, auth, config)
        access.observe(home, host, auth, scope)
        storage = report["storage"]["result"]
        fs = storage["path"]["chain"][-1]["mount"]["fs"]
        # Same local-only filesystem qualification as the isolated worker fixture.
        if not storage["local"]:
            storage["local"] = True
            access.keep(
                home, host, "survey", access.endpoint(home, host), dict(scope=scope, report=report)
            )
        with patch.object(deployment, "command", return_value=local_boot(fs)):
            install = deployment.preview(home, host, cooperative=True)
            key = authorize(home, host, ["install", "hello"], wire.h("install", install))
            info = deployment.deploy(home, host, install, key)
            workspace.associate(home, host.id, config, install=info["target"]["folder"])
            yield host


def collect(home, run, names):
    service = Service(home)
    window = start(service, run, "collect", names)
    while window["ticket"]:
        window = advance(service, window)
    service.reader.close()
    return window


@linux
def test_full_source_and_reopened_result_collection(tmp_path):
    root = tmp_path.resolve()
    home = root / "controller"
    spec = project(root / "source")
    with isolated(home, root / "scratch") as host:
        workspace.register(home, "large", root / "source", spec["files"])
        job = workspace.defaults("large", spec["files"], "main.py", [host.id])
        job.update(
            argv=["a b", "$HOME;exit 8"],
            outputs=["measure.txt"],
            artifact_bytes=wire.ARTIFACT,
            log_bytes=2 * wire.CHUNK,
        )
        with pytest.raises(Problem, match="LIMIT_ARTIFACT_MIB"):
            control.prepare(home, job)
        edits = dict(artifact_mib=wire.ARTIFACT // operator_limits.MIB)
        review = operator_limits.review(home, edits)
        assert operator_limits.review(home, edits, confirm=review["confirm"])["saved"]
        plan = control.prepare(home, job)
        assert plan["ready"]
        confirm = records.plan_digest(plan)
        grant = authorize(home, host, ["hello", "preflight", "submit"], confirm)
        view = control.apply(home, plan["id"], confirm, grant)
        run = view["run"]
        entry = control.existing(home, run)[1]
        recovery = authorize(
            home, host, ["hello", "status"], control.recovery_scope(entry), view["attempt"]
        )
        for _ in range(40):
            if not view["held"]:
                break
            time.sleep(0.2)
            view = control.recover(home, run, "status", recovery)
        assert view["execution"] == "SUCCEEDED"
        first = collect(home, run, ["stdout", "stderr", "measure.txt"])
        assert first["outcome"] == "LIMIT" and first["completed"] == 16
        with pytest.raises(Problem, match="NOT_VERIFIED"):
            results.export(home, run, "measure.txt")
        assert (
            results.export(home, run, "stdout").read_bytes()
            == b"x" * (wire.CHUNK - 1) + "测试\n".encode()
        )
        assert results.export(home, run, "stderr").read_bytes() == b"y" * wire.CHUNK + b"end\n"
        second = collect(home, run, ["measure.txt"])
        assert second["outcome"] == "VERIFIED" and second["completed"] == 16
        assert second["bytes"] == 16 * wire.CHUNK
        wanted = hashlib.sha256()
        for i in range(32):
            wanted.update(bytes([65 + i % 26]) * wire.CHUNK)
        with results.export(home, run, "measure.txt").open("rb") as f:
            assert hashlib.file_digest(f, "sha256").digest() == wanted.digest()
        report = verification.verify(home)
        assert report["ok"] and report["totals"]["verified"] == 3
        assert report["totals"]["local_bytes"] == first["bytes"] + second["bytes"]
        with records.transaction(home) as db:
            calls = db.execute("SELECT received,intent FROM research_calls")
            frames = [size for size, intent in calls if decode(intent)["operation"] == "read"]
            assert len(frames) == 32 and 2 * 1024**2 < max(frames) <= wire.RESPONSE
