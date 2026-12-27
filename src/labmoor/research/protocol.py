"""Independent v3 canonical frames and contract checks. No fallback to older runners."""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import UTC, datetime
from secrets import token_hex
from typing import Any

from ..execution.codec import fields, integer, sha, uuid
from ..private import Problem, Record, decode, encode, require
from ..snapshot import policy
from . import physical

SHARING = "research-3.3"
DUAL = "research-3.4"
VERSION = "research-3.5"
BUDGET_RUNNERS = (SHARING, DUAL, VERSION)
LEGACY_MEMORY = 8192
MEMORY_MAX = 1024**2
GPU_MAX = 8
REFERENCE_MAX = 32
CPU_MAX = 2**20
SECONDS_MAX = 2**53 - 1  # Largest exact integer shared with the browser and MCP.
LEGACY_SECONDS = 7200
LEGACY_USED_MIB = 1024
LEGACY_GPU_UTIL_MAX = 5
GPU_UTIL_MAX = 80
SHARED_GPU_UTIL_MAX = 100
OPS = ("hello", "preflight", "submit", "status", "read", "cancel")
CAPABILITIES = ["direct-python", "prefix", "cuda-uuid", "indexed-output", "incremental-read"]
CAPABILITIES.extend(["cpu-capacity", "available-vram", "shared-vram", "optional-deadline"])
CAPABILITIES.extend(["dual-gpu", "adjustable-resources"])
CONTROL = 65536
REQUEST = 12 * 1024**2
RESPONSE = 3 * 1024**2
SOURCE = 8 * 1024**2
PER_FILE = 2 * 1024**2
CHUNK = 512 * 1024
LEGACY_STREAM = 64 * 1024**2
LEGACY_ARTIFACT = 16 * 1024**2
STREAM = 256 * 1024**2
ARTIFACT = 64 * 1024**2
GPU = re.compile(r"gpu-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
SHORT = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,47}")
CODE = re.compile(r"[A-Z][A-Z0-9_]{1,47}")
TARGET = re.compile(r"lm3-[0-9a-f]{32}")
CHECKPOINT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.(?:pt|pth|ckpt|safetensors)")
RUN_LIMIT = None
LOGS = ("stdout", "stderr")


def check(value: object) -> None:
    require(value, "INVALID_V3", 5)


def h(tag: str, value: object) -> str:
    return hashlib.sha256(b"LabMoor/v3/" + tag.encode("ascii") + b"\0" + encode(value)).hexdigest()


def text(value: Any, pattern: re.Pattern[str]) -> None:
    check(isinstance(value, str) and pattern.fullmatch(value))


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def unb64(value: Any, limit: int) -> bytes:
    check(isinstance(value, str) and len(value) <= 4 * ((limit + 2) // 3))
    try:
        raw = base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise Problem("INVALID_V3", 5) from exc
    check(len(raw) <= limit and b64(raw) == value)
    return raw


def _types(value: Any, depth: int = 0) -> None:
    check(depth <= 24)
    if isinstance(value, dict):
        for key, child in value.items():
            check(key.isascii() and key.isprintable())
            _types(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _types(child, depth + 1)
    elif type(value) is int:
        check(abs(value) < 2**64)
    elif isinstance(value, str):
        try:
            value.encode()
        except UnicodeError as exc:
            raise Problem("INVALID_V3", 5) from exc
    else:
        check(type(value) in (bool, type(None)))


def parse(raw: bytes, limit: int = CONTROL) -> Record:
    check(0 < len(raw) <= limit and raw.endswith(b"\n"))
    result = decode(raw, "INVALID_V3")
    check(raw == encode(result) + b"\n")
    _types(result)
    return result


def frame(value: Record, limit: int = CONTROL) -> bytes:
    raw = encode(value) + b"\n"
    require(len(raw) <= limit, "FRAME_LIMIT", 5)
    _types(value)
    return raw


def request(op: str, body: Record) -> Record:
    key = token_hex(16)
    if op == "hello":
        check(not body)
        return dict(id=key, op=op, versions=[3])
    check(op in OPS)
    return dict(id=key, op=op, body=body, v=3)


def operation(msg: Record) -> str:
    op = msg.get("op")
    check(op in OPS)
    if op == "hello":
        fields(msg, "id op versions")
        check(encode(msg["versions"]) == b"[3]")
    else:
        fields(msg, "id op body v")
        integer(msg["v"], 3, 3)
        check(type(msg["body"]) is dict)
    check(isinstance(msg["id"], str) and re.fullmatch("[0-9a-f]{32}", msg["id"]))
    return str(op)


def reply(msg: Record, body: Record, *, ok: bool = True) -> bytes:
    return frame(
        dict(id=msg["id"], v=3, ok=ok, request=h("request", msg), body=body),
        RESPONSE if msg["op"] == "read" else CONTROL,
    )


def response(msg: Record, raw: bytes) -> Record:
    answer = parse(raw, RESPONSE if msg["op"] == "read" else CONTROL)
    fields(answer, "id v ok body request")
    integer(answer["v"], 3, 3)
    check(answer["id"] == msg["id"] and answer["request"] == h("request", msg))
    check(type(answer["ok"]) is bool and type(answer["body"]) is dict)
    if not answer["ok"]:
        fields(answer["body"], "code")
        code = answer["body"]["code"]
        text(code, CODE)
        raise Problem("RUNNER_" + code, 5)
    return dict(answer["body"])


def paths(paths: list[str]) -> None:
    """Use P03's name policy, including collisions across all approved chunks."""
    check(type(paths) is list and 1 <= len(paths) <= 256)
    seen: dict[str, tuple[str, bool]] = {}
    for start in range(0, len(paths), policy.MAX_FILES):
        policy.names(paths[start : start + policy.MAX_FILES])
    for name in paths:
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            key = prefix.upper().casefold()
            directory = i < len(parts)
            require(
                key not in seen or directory and seen[key] == (prefix, True), "PATH_COLLISION", 3
            )
            seen[key] = prefix, directory


def manifest(value: Record) -> str:
    fields(value, "version files bytes")
    integer(value["version"], 3, 3)
    integer(value["bytes"], 1, SOURCE)
    items = value["files"]
    check(type(items) is list and 1 <= len(items) <= 256)
    for item in items:
        fields(item, "path bytes sha256")
        integer(item["bytes"], 0, PER_FILE)
        sha(item["sha256"])
    names = [v["path"] for v in items]
    paths(names)
    check(names == sorted(names) and sum(v["bytes"] for v in items) == value["bytes"])
    require(len(encode(value)) <= 40000, "MANIFEST_LIMIT")
    return h("snapshot", value)


def unpack(value: Record, raw: bytes) -> dict[str, bytes]:
    manifest(value)
    require(len(raw) == value["bytes"], "INPUT_CHANGED", 5)
    files = {}
    start = 0
    for item in value["files"]:
        chunk = raw[start : start + item["bytes"]]
        require(policy.hash_bytes(chunk) == item["sha256"], "INPUT_CHANGED", 5)
        policy.clean(chunk)
        files[item["path"]] = chunk
        start += len(chunk)
    return files


def utilization_limit(*, legacy: bool = False, shared: bool = False) -> int:
    if legacy:
        return LEGACY_GPU_UTIL_MAX
    return SHARED_GPU_UTIL_MAX if shared else GPU_UTIL_MAX


def card_limit(card: Record, *, legacy: bool = False) -> int:
    default = utilization_limit(legacy=legacy, shared="shared" in card)
    return int(card.get("utilization_max", default))


def cards(value: Any) -> list[Record]:
    """Normalize CPU, single-card and ordered multi-card wire shapes without guessing."""
    if value is None:
        return []
    if type(value) is list:
        check(2 <= len(value) <= GPU_MAX and all(type(card) is dict for card in value))
        return list(value)
    check(type(value) is dict)
    return [value]


def devices(items: list[Record]) -> Record | list[Record] | None:
    check(len(items) <= GPU_MAX)
    return items if len(items) >= 2 else (items[0] if items else None)


def device(gpu: Record | None) -> None:
    if gpu is None:
        return
    names = "uuid driver total_mib min_free_mib"
    shared = isinstance(gpu, dict) and "shared" in gpu
    if isinstance(gpu, dict) and "utilization_max" in gpu:
        names += " utilization_max"
        integer(gpu["utilization_max"], 0, 100)
    fields(gpu, names + " shared" if shared else names)
    text(gpu["uuid"], GPU)
    check(
        isinstance(gpu["driver"], str)
        and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,6}){1,3}", gpu["driver"])
    )
    integer(gpu["total_mib"], 1, 2**32)
    integer(gpu["min_free_mib"], 1, gpu["total_mib"])
    if shared:
        budget = gpu["shared"]
        fields(budget, "reserved_mib capacity_mib")
        integer(budget["capacity_mib"], 1, gpu["total_mib"])
        integer(budget["reserved_mib"], 1, budget["capacity_mib"] - gpu["min_free_mib"])


def inputs(spec: Record) -> None:
    fields(
        spec,
        "manifest entry argv imports outputs checkpoints cpu memory_mib seconds "
        "log_bytes artifact_bytes",
    )
    manifest(spec["manifest"])
    check(
        spec["entry"] in [f["path"] for f in spec["manifest"]["files"]]
        and spec["entry"].endswith(".py")
    )
    args = spec["argv"]
    check(type(args) is list and len(args) <= 64)
    for arg in args:
        check(isinstance(arg, str) and len(arg) <= 512 and arg.isprintable())
        require(
            not re.search(
                r"(?i)(password|secret|token|api[_-]?key|private key|://|sk-|credential)", arg
            ),
            "SENSITIVE_ARGUMENT",
            3,
        )
    check(type(spec["imports"]) is list and len(spec["imports"]) <= 16)
    for name in spec["imports"]:
        text(name, SHORT)
    outputs = spec["outputs"]
    policy.names(outputs, artifact=True)
    check(len(outputs) <= 8 and all("/" not in p and p not in LOGS for p in outputs))
    ckpt = spec["checkpoints"]
    check(type(ckpt) is list and len(ckpt) <= 8)
    for name in ckpt:
        text(name, CHECKPOINT)
        check(not policy.SENSITIVE.search(name.rsplit(".", 1)[0].replace("checkpoint", "step")))
    check(len({name.casefold() for name in ckpt}) == len(ckpt))
    integer(spec["cpu"], 1, CPU_MAX)
    integer(spec["memory_mib"], 64, MEMORY_MAX)
    integer(spec["seconds"], 0, SECONDS_MAX)
    integer(spec["log_bytes"], 1, STREAM)
    integer(spec["artifact_bytes"], 1, ARTIFACT)


def contract(value: Record) -> None:
    names = "deployment node snapshot inputs env references gpu placement"
    current = isinstance(value, dict) and "runner" in value
    fields(value, names + " runner" if current else names)
    if current:
        check(value["runner"] in BUDGET_RUNNERS)
    for k in ("deployment", "node", "snapshot", "placement"):
        sha(value[k])
    spec = value["inputs"]
    inputs(spec)
    latest = value.get("runner") == VERSION
    if not latest:
        integer(spec["memory_mib"], 64, LEGACY_MEMORY)
        integer(spec["log_bytes"], 1, LEGACY_STREAM)
        integer(spec["artifact_bytes"], 1, LEGACY_ARTIFACT)
    if not current:
        integer(spec["seconds"], 1, LEGACY_SECONDS)
    check(value["snapshot"] == manifest(spec["manifest"]))
    env = value["env"]
    if env is not None:
        fields(env, "prefix python cooperative aliases fingerprint libraries")
        physical.split(env["prefix"])
        check(type(env["cooperative"]) is bool and type(env["libraries"]) is bool)
        check(
            isinstance(env["python"], str)
            and re.fullmatch(r"python(?:3(?:\.[0-9]{1,2})?)?", env["python"])
        )
        check(type(env["aliases"]) is list and len(env["aliases"]) <= 4)
        for link in env["aliases"]:
            fields(link, "source target")
            physical.split(link["source"])
            physical.split(link["target"])
        sha(env["fingerprint"])
    refs = value["references"]
    check(type(refs) is list and len(refs) <= (REFERENCE_MAX if latest else 8))
    seen = set()
    for ref in refs:
        fields(ref, "kind name path identity")
        check(ref["kind"] in ("dataset", "model"))
        text(ref["name"], SHORT)
        physical.split(ref["path"])
        sha(ref["identity"])
        key = (ref["kind"], ref["name"].upper())
        check(key not in seen)
        seen.add(key)
    selected = cards(value["gpu"])
    for card in selected:
        device(card)
        check(current or "shared" not in card)
        check(latest or "utilization_max" not in card)
    if len(selected) >= 2:
        check(latest or (value.get("runner") == DUAL and len(selected) == 2))
        check(len({c["uuid"] for c in selected}) == len(selected))
        check(len({c["min_free_mib"] for c in selected}) == 1)
    require(
        env is not None or (value["gpu"] is None and not spec["imports"]), "ENVIRONMENT_REQUIRED", 3
    )
    require(len(encode(value)) <= 49152, "CONTRACT_LIMIT", 5)


def submission(value: Record) -> str:
    fields(value, "run attempt approval plan expires contract")
    uuid(value["run"])
    uuid(value["attempt"])
    sha(value["approval"])
    sha(value["plan"])
    try:
        expires = datetime.fromisoformat(value["expires"])
        check(expires.tzinfo == UTC and expires.isoformat(timespec="seconds") == value["expires"])
    except (ValueError, TypeError) as exc:
        raise Problem("INVALID_V3", 5) from exc
    contract(value["contract"])
    return h("submission", value)


def reference(sub: Record) -> Record:
    return dict(run=sub["run"], attempt=sub["attempt"], submission=submission(sub))


def reference_fields(ref: Record) -> None:
    fields(ref, "run attempt submission")
    uuid(ref["run"])
    uuid(ref["attempt"])
    sha(ref["submission"])
