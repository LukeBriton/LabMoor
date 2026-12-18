"""Offline-only request builder for the P05-C single CPU fixture."""

import hashlib
import json
import shlex
from pathlib import Path

BASE = Path(__file__).resolve().parent
PREFIX = "exec /usr/bin/python3 -I -S -B -c "
PROBE = "4f3f18e22929c0db29300f1e406b56d9bf02ce624d15bdaaa9c6c45b09e10a18"
PACKAGE = "aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604"
SNAPSHOT = "114bb3a431de63c0687c70658acb8092e08b6eb2029d60718d58089c8141a95d"
RESULT = "dc51b8c96c2d745df3bd5590d990230a482fd247123599548e0632fdbf97fc22"


def require(value):
    if not value:
        raise ValueError


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def packet(binding, install, sub, state):
    require(install["ok"] is True and install["stage"] == "complete")
    require(install["sha256"] == sub["runner"] == PACKAGE)
    require(state["execution"] == "SUCCEEDED" and state["logs_synced"])
    require(state["workflow"]["snapshot"] == SNAPSHOT and sub["spec"]["argv"] == [])
    require(state["streams"]["stdout"]["sha256"] == RESULT)
    require(state["streams"]["stderr"]["sha256"] == hashlib.sha256(b"").hexdigest())
    result = state["artifacts"]["result.txt"]
    require(result["status"] == "VERIFIED" and result["sha256"] == RESULT)
    case = [
        sub["attempt_id"],
        digest(dict(submission=sub, descriptor=state["workflow"])),
        digest(dict(submission=sub, events=state["receipt"]["events"])),
        digest(state["verified"]),
        result["generation"],
    ]
    data = dict(
        account=binding,
        created=[digest(install[k]) for k in ("root", "archive")],
        cases=[case],
        directory_links=[4, 3, 3, 2, 2],
    )
    raw = encode(data) + b"\n"
    require(len(raw) <= 2048)
    return raw


def command(raw):
    source = (BASE / "residual_cpu.py").read_bytes()
    require(hashlib.sha256(source).hexdigest() == PROBE)
    pin = hashlib.sha256(raw).hexdigest()
    script = source.decode("ascii")
    result = PREFIX + shlex.quote(script) + " " + pin
    require(shlex.split(result)[-2:] == [script, pin])
    return result
