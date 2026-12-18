"""Deployment-only accounting. Never inspect unrelated data or follow links."""

import copy
import json
import os
import shlex
import subprocess
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_worker import Worker, linux, make_sub

from labmoor.execution import codec
from labmoor.private import Problem, digest, encode
from labmoor.research import actions, control, physical, retained, usage, views
from labmoor.research import protocol as wire
from labmoor.workbench.service import Service


def test_measure_bound_to_review_and_terminal_attempts(peer):
    service = Service(peer.home)
    node = views.index(peer.home)["nodes"][0]
    assert node["retention"] is None
    args = dict(operation="measure", params=dict(host=node["key"]))
    before = list(peer.commands)
    review = service.handle("review", args)
    assert review["actions"] == ["hello", "measure"]
    assert review["attempts"] == 0
    assert review["runner"] == peer.plan["target"]["runner"]
    assert b"/fixture" not in encode(review)
    with pytest.raises(Problem):
        service.handle("review", dict(args, params=dict(host=node["key"], folder="/")))
    assert peer.commands == before
    plan, confirm, grant = peer.prepare()
    with patch.object(usage, "command", return_value="changed"):
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            service.handle("approve", {k: review[k] for k in ("id", "digest")})
    assert peer.commands == before
    control.apply(peer.home, plan["id"], confirm, grant)
    with pytest.raises(Problem, match="DEPLOYMENT_BUSY"):
        actions.preview(peer.home, "measure", dict(host=peer.host.id))


def test_stats_envelope_rejects_replay_and_untrusted_fields():
    assert len(usage.command()) < 24000
    stats = {
        key: dict(files=0, directories=0, logical=0, allocated=0) for key in retained.CATEGORIES
    }
    stats["runner"].update(files=1, logical=22, allocated=4096)
    stats["metadata"].update(files=1, directories=1, logical=169, allocated=8192)
    request = dict(proof=dict(bytes=22), nonce=codec.identifier(), attempts={})
    raw = dict(request=digest(request), groups=stats, attempts=0)
    assert usage.verify(wire.frame(raw), request)["allocated"] == 12288
    with pytest.raises(Problem):
        usage.verify(wire.frame(raw), dict(request, nonce=codec.identifier()))
    for group, field, value in (
        ("output", "logical", True),
        ("logs", "files", -1),
        ("runner", "logical", 23),
        ("metadata", "directories", 2),
        ("source", "files", 8193),
        ("scratch", "path", "/"),
        ("scratch", "logical", 2**55),
    ):
        modified = copy.deepcopy(raw)
        modified["groups"][group][field] = value
        with pytest.raises(Problem):
            usage.verify(wire.frame(modified), request)


def pipe(request):
    args = shlex.split(usage.command())
    assert args[:6] == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c"]
    result = subprocess.run(
        args[1:], input=encode(request), capture_output=True, timeout=10, check=True
    )
    assert not result.stderr
    return result.stdout


@linux
def test_linux_deployment_accounting_and_outside_objects(tmp_path):
    lab = tmp_path / "lab"
    lab.mkdir(mode=0o700)
    worker = Worker(lab)
    worker.install()
    base = lab / worker.target["folder"]
    extra = lab / "other"
    extra.write_bytes(b"unrelated data")
    req = dict(target=worker.target, proof=worker.proof, attempts={}, nonce=codec.identifier())
    initial = usage.verify(pipe(req), req)
    assert initial["files"] == 2 and initial["directories"] == 1
    assert initial["logical"] == sum(p.stat().st_size for p in base.iterdir())
    with pytest.raises(Problem, match="INVALID_TARGET"):
        usage.verify(pipe(dict(req, attempts={"..": []})), req)
    sub = make_sub(worker.target)
    worker.submit(sub)
    terminal = worker.until(sub, ["SUCCEEDED"])
    assert json.loads(pipe(req)) == {"refused": "UNEXPECTED_OBJECT"}
    name = sub["attempt"]
    job = base / name
    req["attempts"][name] = [digest(sub), digest(terminal["events"])]
    observed = usage.verify(pipe(req), req)
    entries = [base, *base.rglob("*")]
    assert observed["logical"] == sum(p.stat().st_size for p in entries if p.is_file())
    assert observed["allocated"] == sum(p.stat().st_blocks * 512 for p in entries)
    assert observed["files"] + observed["directories"] == len(entries)
    assert observed["groups"]["output"]["logical"] == sum(
        (job / "output" / p).stat().st_size for p in ("epoch.pt", "metrics.json")
    )
    changed = dict(req, attempts={name: [digest(sub), digest([])]})
    assert json.loads(pipe(changed)) == {"refused": "RECEIPT_CONFLICT"}
    path = job / "home" / "cache"
    for add in (
        lambda: path.symlink_to(extra),
        lambda: path.hardlink_to(extra),
        lambda: os.mkfifo(path),
    ):
        add()
        assert json.loads(pipe(req)) == {"refused": "UNSAFE_OBJECT"}
        path.unlink()
    assert extra.read_bytes() == b"unrelated data"
    deep = job / "tmp"
    for _ in range(12):
        deep = deep / "layer"
        deep.mkdir()
    assert json.loads(pipe(req)) == {"refused": "MEASURE_LIMIT"}
    (base / "deployment.json").write_bytes(b"{}")
    assert json.loads(pipe(req)) == {"refused": "DEPLOYMENT_CHANGED"}


@linux
def test_guard_rechecks_replacement_and_mount(tmp_path):
    item = tmp_path / "file"
    item.write_bytes(b"aaa")
    with physical.directory(str(tmp_path)) as (root, desc):
        mount = desc["chain"][-1]["mount"]
        with pytest.raises(physical.Refused, match="OBJECT_CHANGED"):
            with retained.checked(root, "file", False, dict(mount, id=-5)):
                pytest.fail("mount refused before access")
        with pytest.raises(physical.Refused, match="OBJECT_CHANGED"):
            with retained.checked(root, "file", False, mount):
                item.replace(tmp_path / "old")
                item.write_bytes(b"bbb")
