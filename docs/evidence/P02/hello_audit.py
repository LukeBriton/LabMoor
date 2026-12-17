"""One local P02-Q6 audit. A private copy is loaded only by the designated CLI process."""

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from uuid import UUID

COMMAND = "cf8c8b963b704c171aa8e7ad0cebe215778b2cd0c971216d02cc563f1d4d6e79"


def require(ok: object) -> None:
    if not ok:
        raise ValueError("Q6 verification stopped")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def check_request(payload: bytes) -> str:
    require(len(payload) == 127 and payload.endswith(b"\n"))
    value = json.loads(payload)
    require(isinstance(value, dict) and isinstance(value.get("request_id"), str))
    key = value["request_id"]
    require(UUID(key).version == 4 and str(UUID(key)) == key)
    expected = dict(
        protocol_version=1, schema_version=1, request_id=key, operation="hello", payload={}
    )
    require(payload == encode(expected) + b"\n")
    return key


def check_launch(argv: list[str], expected: str, args: tuple) -> None:
    program, line, cwd, env = args
    require(sha(encode(argv)) == expected)
    command = argv[-1].encode("ascii")
    require(len(command) == 781 and sha(command) == COMMAND)
    require(program in (None, argv[0]) and line == subprocess.list2cmdline(argv) and cwd is None)
    allowed = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ProgramData") if k in os.environ}
    allowed.update(LC_ALL="C", SSH_ASKPASS_REQUIRE="never")
    require(env == allowed)


def verify_result(dispatch: dict, transport: dict, result: dict, uid: int, boot: str) -> None:
    """Offline only. Reconstruct both canonical frames and compare with the actual byte hashes."""
    key = dispatch["request_id"]
    request = dict(
        protocol_version=1, schema_version=1, request_id=key, operation="hello", payload={}
    )
    wire = encode(request) + b"\n"
    require(check_request(wire) == key and dispatch["size"] == len(wire))
    require(dispatch["request_sha256"] == sha(wire) and dispatch["command_sha256"] == COMMAND)
    require(type(uid) is int and 0 < uid < 2**32 - 1 and UUID(boot).int and str(UUID(boot)) == boot)
    expected = dict(
        version="p02.1",
        runner="8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad",
        uid=uid,
        boot=boot,
    )
    require(encode(result) == encode(dict(schema_version=1, ok=True, **expected)))
    response = encode(dict(request, error=None, payload=expected)) + b"\n"
    require(transport["started"] is True and type(transport["exit_code"]) is int)
    require(transport["exit_code"] == 0 and transport["elapsed_ns"] > 0)
    require(transport["size"] == len(response) and transport["response_sha256"] == sha(response))


def save(path: Path, record: dict) -> None:
    body = encode(record) + b"\n"
    with path.open("xb") as stream:
        require(stream.write(body) == len(body))
        stream.flush()
        os.fsync(stream.fileno())


def utc() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def record_return(folder: Path, frame: FrameType) -> None:
    start = time.monotonic_ns()
    begin = utc()

    def completed(current: FrameType, kind: str, result: object) -> None:
        if kind != "return" or current is not frame:
            return
        elapsed = time.monotonic_ns() - start
        sys.setprofile(None)
        proc = current.f_locals.get("proc")
        raw = result if isinstance(result, bytes) else b""
        save(
            folder / "transport.json",
            dict(
                begin=begin,
                end=utc(),
                elapsed_ns=elapsed,
                started=proc is not None,
                exit_code=proc.returncode if proc else None,
                size=len(raw),
                response_sha256=sha(raw),
            ),
        )

    require(sys.getprofile() is None)
    sys.setprofile(completed)


def observe(folder: Path, expected: str) -> None:
    """Check the actual bounded call just before process creation. Never handle terminal input."""
    sent = False

    def audit(event: str, args: tuple) -> None:
        nonlocal sent
        if event != "subprocess.Popen":
            return
        require(not sent and sys.stdin.isatty() and sys.stderr.isatty())
        sent = True
        transport = sys.modules["labmoor.transport"]
        controller = sys.modules["labmoor.execution.controller"]
        frame = sys._getframe(1)
        while frame.f_code is not transport.bounded.__code__:
            require(frame.f_back is not None)
            frame = frame.f_back
        caller = frame.f_back
        require(caller is not None and caller.f_code is controller._exchange.__code__)
        require(caller.f_locals["op"] == "hello" and caller.f_locals["host"].id == "p10")
        local = frame.f_locals
        require(local["timeout"] == 20 and local["request_limit"] == 65536)
        check_launch(local["argv"], expected, args)
        payload = local["payload"]
        key = check_request(payload)
        require(key == caller.f_locals["request"])
        save(
            folder / "dispatch.json",
            dict(
                at=utc(),
                request_id=key,
                size=len(payload),
                request_sha256=sha(payload),
                command_sha256=COMMAND,
            ),
        )
        record_return(folder, frame)

    sys.addaudithook(audit)


if __name__ == "sitecustomize" and os.environ.get("LABMOOR_Q6_ARGV"):
    try:
        directory = Path(__file__).resolve().parent.parent
        observe(directory, os.environ["LABMOOR_Q6_ARGV"])
        print("Q6 local pre-dispatch audit active.", file=sys.stderr, flush=True)
    except Exception:
        sys.exit("Q6 audit unavailable")
