"""No research host. Exercise object-1 on an actual local v3 terminal receipt."""

import os
import shlex
import subprocess
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from test_research_worker import Worker, linux, make_sub

from labmoor.private import Problem, digest, encode
from labmoor.research import evidence, object_reader, object_wire, physical
from labmoor.research import protocol as wire

SOURCE = b"""import os
from pathlib import Path
out=Path(os.environ["LABMOOR_OUTPUT_DIR"])
(out/"metrics.json").write_bytes(b"{}")
with (out/"epoch.pt").open("wb") as f:
    block=bytes(range(256))*4096
    for _ in range(34):
        f.write(block)
    f.write(b'last\\0byte')
"""


def remote(req):
    command = shlex.split(object_wire.command())
    assert command[:5] == ["exec", "/usr/bin/python3", "-I", "-S", "-B"]
    res = subprocess.run(
        command[1:], input=encode(req) + b"\n", capture_output=True, timeout=20, check=True
    )
    assert not res.stderr
    return res.stdout


def source_object(tmp_path: Path):
    runner = Worker(tmp_path)
    runner.install()
    sub = make_sub(runner.target, SOURCE)
    runner.submit(sub, SOURCE)
    status = runner.until(sub, evidence.TERMINAL)
    assert status["execution"] == "SUCCEEDED"
    install = dict(target=runner.target, proof=runner.proof)
    entry = dict(status=status, submission=sub)
    item = status["files"][-1]
    req = object_wire.request(install, entry, item, 0, None)
    folder = tmp_path / runner.target["folder"] / sub["attempt"] / "output"
    return install, entry, req, folder


@linux
def test_range_from_original_terminal_receipt(tmp_path):
    install, entry, first, folder = source_object(tmp_path)
    assert first["length"] == object_reader.RANGE
    assert first["object"]["bytes"] == 34 * 1024**2 + 9
    fingerprint = sha256()
    meta, data = object_wire.response(first, remote(first))
    assert len(data) == first["length"]
    fingerprint.update(data)
    second = object_wire.request(install, entry, first["object"], len(data), meta["source"])
    del data
    raw = remote(second)
    assert raw.endswith(b"last\x00byte")
    _, data = object_wire.response(second, raw)
    fingerprint.update(data)
    with (folder / "epoch.pt").open("rb") as stream:
        import hashlib

        assert fingerprint.digest() == hashlib.file_digest(stream, "sha256").digest()
    artifact = object_wire.request(install, entry, entry["status"]["files"][-2], 0, None)
    assert object_wire.response(artifact, remote(artifact))[1] == b"{}"
    for name, change in [
        ("events", digest("other")),
        ("proof", digest("other")),
        ("source", digest("other")),
        ("offset", 0),
        ("ref", dict(second["ref"], run="1" * 32)),
        ("object", dict(first["object"], name="../epoch.pt")),
        ("object", dict(first["object"], kind="log")),
        ("length", object_reader.RANGE + 1),
    ]:
        altered = dict(second, **{name: change})
        result = remote(altered)
        with pytest.raises(Problem):
            object_wire.response(second, result)
        if name != "offset":
            assert result.startswith(b'{"refused":')
    target = folder / "epoch.pt"
    with target.open("r+b") as stream:
        stream.write(b"\xff")
        stream.flush()
        os.fsync(stream.fileno())
    with pytest.raises(Problem, match="OBJECT_SOURCE_CHANGED"):
        object_wire.response(second, remote(second))
    link = folder / "alias"
    os.link(target, link)
    assert b"OUTPUT_UNSAFE" in remote(second)
    target.unlink()
    target.symlink_to(link)
    assert b"UNAVAILABLE" in remote(second)


@pytest.mark.parametrize(
    "mutation", ["short", "extra", "wrong", "source", "request", "header", "error", "replay"]
)
def test_binary_frames_reject_ambiguity(mutation):
    req = dict(length=3, source=digest("source"))
    meta = dict(
        version=object_reader.VERSION,
        request=digest(req),
        source=req["source"],
        sha256=sha256(b"abc").hexdigest(),
    )
    head = encode(meta) + b"\n"
    assert object_wire.response(req, head + b"abc") == (meta, b"abc")
    bad = {
        "short": head + b"ab",
        "extra": head + b"abcd",
        "wrong": head + b"adc",
        "source": encode(dict(meta, source=digest("wrong"))) + b"\nabc",
        "request": encode(dict(meta, request=digest("other"))) + b"\nabc",
        "header": b" " + head + b"abc",
        "error": b'{"refused":"private text"}\n',
        "replay": head + head + b"abc",
    }
    with pytest.raises(Problem) as error:
        object_wire.response(req, bad[mutation])
    assert "private" not in str(error.value)


def test_wire_stays_independent():
    command = object_wire.command()
    assert len(command.encode()) < 24000 and command.startswith(
        "exec /usr/bin/python3 -I -S -B -c "
    )
    assert object_reader.v3("file", [1, 2, 3]) == wire.h("file", [1, 2, 3])
    assert object_reader.pack({"中文": "😃"}) == encode({"中文": "😃"})


@linux
def test_short_regular_file_read_and_name_race(tmp_path, monkeypatch):
    target = tmp_path / "sample.pt"
    target.write_bytes(b"abc")
    target.chmod(0o600)
    req = dict(
        object=dict(
            name=target.name, bytes=3, identity=wire.h("file", physical.identity(target.stat()))
        ),
        length=3,
        offset=0,
        source=None,
    )
    original = deepcopy(req)
    real = os.read
    with physical.directory(str(tmp_path)) as (parent, _):
        with monkeypatch.context() as patch:
            patch.setattr(os, "read", lambda fd, n: real(fd, 1))
            assert object_reader.read_range(parent, req)[1] == b"abc"
            patch.setattr(os, "read", lambda fd, n: b"")
            with pytest.raises(physical.Refused, match="SHORT_READ"):
                object_reader.read_range(parent, req)

        def swap(fd, n):
            target.rename(tmp_path / "old")
            target.write_bytes(b"abc")
            target.chmod(0o600)
            return real(fd, n)

        with monkeypatch.context() as patch:
            patch.setattr(os, "read", swap)
            with pytest.raises(physical.Refused, match="PATH_CHANGED"):
                object_reader.read_range(parent, req)
    assert req == original
