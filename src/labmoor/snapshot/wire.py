"""Bounded v2 frames. v1 submissions remain the inner existing-entry contract."""

import base64
from pathlib import PurePosixPath

from ..execution import codec as c
from ..private import Problem, Record, decode, encode, require
from .policy import BLOCK, TOTAL, hash_bytes, manifest_id, policy

ERRORS = (
    *c.ERRORS,
    "GAP",
    "ARTIFACT_LIMIT",
    "UNSAFE_PATH",
    "FILE_LIMIT",
    "TRUNCATED",
    "ARTIFACT_DENIED",
    "SENSITIVE_CONTENT",
    "ARTIFACT_CHANGED",
)


def launch_id(job: Record, descriptor: Record) -> str:
    return c.fingerprint("launch-v2", [job["run_id"], job["attempt_id"], job["runner"], descriptor])


def launcher(job: Record, descriptor: Record) -> bytes:
    # Only validated hex literals enter the boot code. Project paths remain data.
    runner = job["runner"]
    c.sha(runner)
    token = launch_id(job, descriptor)
    return f"""import hashlib, sys
from pathlib import Path
archive = Path(__file__).parent.parent / '{runner}.pyz'
if archive.stat().st_size > 262144:
    raise SystemExit(125)
if hashlib.sha256(archive.read_bytes()).hexdigest() != '{runner}':
    raise SystemExit(125)
sys.path.insert(0, str(archive))
from labmoor.snapshot.worker import start
sys.path.pop(0)
start(Path(__file__).parent, '{token}')
""".encode()


def verify_launch(sub: Record, d: Record) -> bytes:
    c.fields(d, "entry manifest snapshot artifacts")
    c.check(d["snapshot"] == manifest_id(d["manifest"]))
    c.check(
        isinstance(d["entry"], str)
        and d["entry"].endswith(".py")
        and d["entry"] in [item["path"] for item in d["manifest"]["files"]]
    )
    policy(d["artifacts"])
    script = launcher(sub, d)
    s = sub["spec"]
    folder = PurePosixPath(s["cwd"]).parent
    require(
        folder.name == "job-" + sub["attempt_id"]
        and s["cwd"] == str(folder / "work")
        and s["entry"] == str(folder / "launch.py")
        and s["entry_sha256"] == hash_bytes(script),
        "INPUT_CHANGED",
        5,
    )
    return script


def verify_proof(sub: Record, d: Record, proof: Record) -> None:
    c.fields(
        proof,
        "run_id attempt_id submission_digest snapshot entry input_digest cwd at "
        "executable_sha256 work out stdout stderr",
    )
    c.timestamp(proof["at"])
    for key in ("work", "out", "stdout", "stderr"):
        c.sha(proof[key])
    require(
        c.reference(sub) == c.reference(proof)
        and proof["snapshot"] == d["snapshot"]
        and proof["entry"] == d["entry"]
        and proof["input_digest"] == sub["input_digest"]
        and proof["cwd"] == sub["spec"]["cwd"]
        and proof["executable_sha256"] == sub["spec"]["executable_sha256"],
        "INPUT_CHANGED",
        5,
    )


def block(offset: int, raw: bytes) -> Record:
    return dict(
        offset=offset,
        length=len(raw),
        sha256=hash_bytes(raw),
        base64=base64.b64encode(raw).decode(),
    )


def unpack_block(value: Record, offset: int, size: int) -> bytes:
    c.fields(value, "offset length sha256 base64")
    c.integer(value["offset"], 0, 8388608)
    c.integer(value["length"], 0, BLOCK)
    require(value["offset"] == offset and value["length"] == min(BLOCK, size - offset), "GAP", 5)
    c.check(isinstance(value["base64"], str))
    data = base64.b64decode(value["base64"], validate=True)
    require(block(offset, data) == value, "CONFLICT", 5)
    return data


def validate(op: str, p: Record) -> None:
    if op == "put":
        c.fields(p, "submission descriptor block")
        sub, d = p["submission"], p["descriptor"]
        c.validate_submission(sub)
        verify_launch(sub, d)
        part = p["block"]
        c.check(isinstance(part, dict))
        offset = part.get("offset")
        c.integer(offset, 0, TOTAL - 1)
        c.check(offset % BLOCK == 0 and offset < d["manifest"]["bytes"])
        unpack_block(part, offset, d["manifest"]["bytes"])
    elif op == "pull":
        artifact = p.get("kind") == "artifact"
        c.fields(p, "reference kind name offset" + (" ceiling" if artifact else ""))
        if artifact:
            c.integer(p["ceiling"], 0, TOTAL)
        c.validate_request("receipt", p["reference"])
        c.check(p["kind"] in ("log", "artifact") and isinstance(p["name"], str))
        if p["kind"] == "log":
            c.check(p["name"] in ("stdout", "stderr"))
        c.integer(p["offset"], 0, 8388608)
    else:
        c.validate_request(op, p)


def frame(
    key: str, op: str, data: Record, *, reply: bool = False, error: str | None = None
) -> bytes:
    if not reply:
        validate(op, data)
    msg = dict(protocol_version=2, schema_version=1, request_id=key, operation=op, payload=data)
    if reply:
        msg.update(error=error)
    raw = encode(msg) + b"\n"
    c.check(len(raw) <= c.FRAME_LIMIT)
    return raw


def parse(raw: bytes, expected: tuple[str, str] | None = None) -> Record:
    c.check(len(raw) <= c.FRAME_LIMIT)
    msg = decode(raw, "INVALID_MESSAGE")
    c.fields(
        msg,
        "protocol_version schema_version request_id operation payload"
        + (" error" if expected else ""),
    )
    require(
        type(msg["protocol_version"]) is int and msg["protocol_version"] == 2, "INCOMPATIBLE", 5
    )
    c.integer(msg["schema_version"], 1, 1)
    c.uuid(msg["request_id"])
    c.check(
        raw == encode(msg) + b"\n"
        and isinstance(msg["operation"], str)
        and isinstance(msg["payload"], dict)
    )
    if expected:
        c.check((msg["request_id"], msg["operation"]) == expected)
        if msg["error"] is not None:
            c.check(msg["error"] in ERRORS and not msg["payload"])
            raise Problem(msg["error"], 5)
    else:
        validate(msg["operation"], msg["payload"])
    return msg
