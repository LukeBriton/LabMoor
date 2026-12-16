"""Canonical v1 candidate. Only a small, explicit JSON vocabulary crosses SSH."""

import hashlib
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from ..private import Problem, Record, decode, encode, require

FRAME_LIMIT = 65536
LOG_LIMIT = 16384
RUNNER = "p02.1"
OPS = ("hello", "submit", "receipt", "status", "reconcile", "cancel", "events", "logs")
ERRORS = (
    "INVALID_MESSAGE",
    "INCOMPATIBLE",
    "CONFLICT",
    "MISSING_RECEIPT",
    "INVALID_RECEIPT",
    "PERSISTENCE",
    "IDENTITY_MISMATCH",
    "INPUT_CHANGED",
    "APPROVAL_EXPIRED",
    "UNSUPPORTED_RUNTIME",
    "LOG_UNAVAILABLE",
    "SUPERVISOR_LAUNCH",
    "UNKNOWN",
)


def check(ok: object) -> None:
    require(ok, "INVALID_MESSAGE", 5)


def fields(value: Any, keys: str) -> None:
    check(isinstance(value, dict) and set(value) == set(keys.split()))


def integer(value: Any, minimum: int, maximum: int) -> None:
    check(type(value) is int and minimum <= value <= maximum)


def identifier() -> str:
    return str(uuid4())


def uuid(value: Any) -> None:
    check(
        isinstance(value, str)
        and re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", value)
        and UUID(value).int
    )


def sha(value: Any) -> None:
    check(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value))


def fingerprint(kind: str, value: object) -> str:
    return hashlib.sha256(encode(["labmoor", 1, kind, value])).hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def timestamp(value: Any) -> None:
    try:
        check(
            isinstance(value, str)
            and len(value) == 25
            and value.endswith("+00:00")
            and datetime.fromisoformat(value).isoformat() == value
        )
    except ValueError:
        raise Problem("INVALID_MESSAGE", 5) from None


def path(value: Any) -> None:
    check(
        isinstance(value, str)
        and value.startswith("/")
        and len(value) <= 512
        and value.isprintable()
        and "\\" not in value
        and all(p not in ("", ".", "..") for p in value[1:].split("/"))
    )


def validate_spec(s: Record) -> None:
    fields(
        s,
        "host uid executable executable_sha256 entry entry_sha256 cwd argv env "
        "seconds output_bytes grace_seconds escalate",
    )
    check(isinstance(s["host"], str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,47}", s["host"]))
    integer(s["uid"], 1, 2**32 - 2)
    path(s["cwd"])
    path(s["executable"])
    sha(s["executable_sha256"])
    if s["entry"]:
        path(s["entry"])
        sha(s["entry_sha256"])
        check(
            re.fullmatch(r"/usr/bin/python3\.[0-9]{2}", s["executable"])
            and s["entry"].endswith(".py")
        )
    else:
        # Direct binaries take positional operands only. Never offer a shell interpreter.
        check(
            s["entry"] == ""
            and s["entry_sha256"] == ""
            and s["executable"].rsplit("/", 1)[-1]
            not in ("sh", "bash", "dash", "ksh", "fish", "zsh", "env", "busybox")
        )
    check(isinstance(s["argv"], list) and len(s["argv"]) <= 64)
    for arg in s["argv"]:
        check(
            isinstance(arg, str)
            and len(arg) <= 512
            and arg.isprintable()
            and (s["entry"] or not arg.startswith("-"))
            and not re.search(r"(?i)(password|secret|token|api[_-]?key|private key|://|sk-)", arg)
        )
    env = s["env"]
    check(isinstance(env, dict) and set(env) <= {"OMP_NUM_THREADS", "PYTHONUNBUFFERED"})
    for key, value in env.items():
        check(
            isinstance(value, str)
            and value in (("1",) if key == "PYTHONUNBUFFERED" else ("1", "2", "3", "4"))
        )
    integer(s["seconds"], 1, 86400)
    integer(s["output_bytes"], 1, 8 * 1024 * 1024)
    integer(s["grace_seconds"], 1, 30)
    check(type(s["escalate"]) is bool and len(encode(s)) <= 12288)


def command(s: Record) -> list[str]:
    prefix = ["-I", "-S", "-B", "-u", s["entry"]] if s["entry"] else []
    return [s["executable"], *prefix, *s["argv"]]


def environment(s: Record) -> dict[str, str]:
    return {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "CUDA_VISIBLE_DEVICES": "", **s["env"]}


def input_digest(s: Record) -> str:
    return fingerprint(
        "input",
        dict(
            mode="existing",
            snapshot=None,
            manifest=fingerprint("manifest", s),
            argv=command(s),
            env=environment(s),
            cwd=s["cwd"],
        ),
    )


def validate_submission(sub: Record) -> None:
    fields(
        sub,
        "run_id attempt_id approval_id plan_digest binding runner input_digest "
        "spec expires_at submission_digest",
    )
    for key in ("run_id", "attempt_id", "approval_id"):
        uuid(sub[key])
    check(sub["run_id"] != sub["attempt_id"])
    for key in ("plan_digest", "binding", "runner"):
        sha(sub[key])
    validate_spec(sub["spec"])
    timestamp(sub["expires_at"])
    check(sub["input_digest"] == input_digest(sub["spec"]))
    body = {k: v for k, v in sub.items() if k != "submission_digest"}
    require(sub["submission_digest"] == fingerprint("submission", body), "CONFLICT", 5)


def reference(sub: Record) -> Record:
    return {key: sub[key] for key in ("attempt_id", "run_id", "submission_digest")}


def validate_request(op: str, data: Record) -> None:
    check(op in OPS)
    if op == "hello":
        fields(data, "")
    elif op == "submit":
        validate_submission(data)
    else:
        keys = "attempt_id run_id submission_digest"
        fields(data, keys + " stream offset limit" if op == "logs" else keys)
        uuid(data["attempt_id"])
        uuid(data["run_id"])
        sha(data["submission_digest"])
        if op == "logs":
            check(data["stream"] in ("stdout", "stderr"))
            integer(data["offset"], 0, 8 * 1024 * 1024)
            integer(data["limit"], 1, LOG_LIMIT)


def frame(
    request_id: str, op: str, payload: Record, *, reply: bool = False, error: str | None = None
) -> bytes:
    msg = dict(
        protocol_version=1, schema_version=1, request_id=request_id, operation=op, payload=payload
    )
    if reply:
        msg.update(error=error)
    raw = encode(msg) + b"\n"
    check(len(raw) <= FRAME_LIMIT)
    return raw


def parse(raw: bytes, expected: tuple[str, str] | None = None) -> Record:
    check(len(raw) <= FRAME_LIMIT)
    d = decode(raw, "INVALID_MESSAGE")
    try:
        check(raw == encode(d) + b"\n")
    except (ValueError, RecursionError):
        raise Problem("INVALID_MESSAGE", 5) from None
    keys = "protocol_version schema_version request_id operation payload"
    fields(d, keys + " error" if expected else keys)
    for key in ("protocol_version", "schema_version"):
        require(type(d[key]) is int and d[key] == 1, "INCOMPATIBLE", 5)
    uuid(d["request_id"])
    check(isinstance(d["payload"], dict))
    if expected:
        check((d["request_id"], d["operation"]) == expected)
        if d["error"] is not None:
            check(d["error"] in ERRORS and not d["payload"])
            raise Problem(d["error"], 5)
    else:
        validate_request(d["operation"], d["payload"])
    return d
