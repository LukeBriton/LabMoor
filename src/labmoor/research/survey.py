"""Static, bounded environment and storage inspection over the pinned transport."""

from __future__ import annotations

import base64
import re
import shlex
import stat
import time
import zlib
from pathlib import Path

from ..execution import codec
from ..inventory import Host, token
from ..private import Problem, Record, decode, digest, encode, require
from . import access, bindings, physical, survey_frames
from .bindings import path

LEGACY_LIMIT = 4
RESOURCE_LIMIT = 64


def capacity(name: str, *, extended: bool = False) -> int:
    if extended and name in ("resources", "environments"):
        from ..operator_limits import RESEARCH

        return RESEARCH[name].maximum
    return RESOURCE_LIMIT if name == "resources" else LEGACY_LIMIT


def _expanded(target: Record) -> bool:
    return any(len(target[k]) > LEGACY_LIMIT for k in ("resources", "environments"))


def fixed(program: str) -> str:
    """The command contains only reviewed package code. All variable inputs use stdin."""
    raw = base64.b64encode(zlib.compress(program.encode(), 9)).decode("ascii")
    source = "import base64,zlib;exec(zlib.decompress(base64.b64decode(" + repr(raw) + ")))"
    return "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(source)


def command(*, expanded: bool = False) -> str:
    source = Path(physical.__file__).read_text(encoding="utf-8")
    if expanded:
        framing = Path(survey_frames.__file__).read_text(encoding="utf-8")
        return fixed(source + "\n" + framing + "\nframed_main(survey, hash_record, Refused)\n")
    return fixed(source + "\nsurvey_main()\n")


def validate(target: Record, *, extended: bool = False) -> str:
    codec.fields(target, "root environments resources aliases catalog")
    root = path(target["root"])
    for name in ("resources", "catalog", "aliases", "environments"):
        group = target[name]
        require(type(group) is dict, "INVALID_SCOPE", 3)
        require(
            len(group) <= capacity(name, extended=extended),
            "RESOURCE_DIRECTORY_LIMIT" if name == "resources" else "INVALID_SCOPE",
            3,
        )
        for key, value in group.items():
            if name == "aliases":
                path(key)
                path(value)
                continue
            token(key)
            if name == "environments":
                codec.fields(value, "prefix cooperative python")
                path(value["prefix"])
                require(
                    type(value["cooperative"]) is bool
                    and isinstance(value["python"], str)
                    and re.fullmatch(r"python(?:3(?:\.[0-9]{1,2})?)?", value["python"]),
                    "INVALID_ENVIRONMENT",
                    3,
                )
            else:
                require(
                    path(value).startswith(root + "/") or (name == "catalog" and value == root),
                    "RESOURCE_OUTSIDE_ROOT",
                    3,
                )
    bindings.validate(target)
    if _expanded(target):
        # Reserve space for the account and fresh nonce before storing an association.
        data = encode(target)
        require(
            len(data) <= survey_frames.MAX_REQUEST - 1024
            and len(zlib.compress(data)) <= survey_frames.INPUT_LIMIT - 1024,
            "REQUEST_LIMIT",
            3,
        )
    return digest(target)


def verify(raw: bytes, request: Record) -> Record:
    try:
        return _verify(raw, request)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise Problem("INVALID_OBSERVATION", 5) from exc


def _verify(raw: bytes, request: Record) -> Record:
    expanded = _expanded(request["target"])
    if expanded:
        raw = survey_frames.unpack(raw, survey_frames.REPLY)
    reply = decode(raw, "INVALID_OBSERVATION")
    codec.fields(reply, "request data error")
    require(
        raw == encode(reply) + b"\n" and reply["request"] == digest(request),
        "INVALID_OBSERVATION",
        5,
    )
    if reply["error"] is not None:
        if expanded and reply["error"] == "SURVEY_RESULT_LIMIT" and reply["data"] == {}:
            raise Problem("SURVEY_RESULT_LIMIT", 3)
        require(reply["error"] == "ACCOUNT_MISMATCH", "INVALID_OBSERVATION", 5)
        raise Problem("ACCOUNT_MISMATCH", 3)
    data = reply["data"]
    codec.fields(data, "node storage resources environments catalog at")
    node = data["node"]
    codec.fields(node, "uid boot machine python pidfd system arch")
    codec.integer(node["uid"], 1, 2**32 - 2)
    codec.uuid(node["boot"])
    codec.sha(node["machine"])
    bindings.identity(node["python"], stat.S_IFREG)
    require(
        type(node["pidfd"]) is bool
        and isinstance(node["arch"], str)
        and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", node["arch"])
        and type(node["system"]) is list
        and len(node["system"]) == 3
        and all(type(v) is int for v in node["system"])
        and type(data["at"]) is int
        and abs(data["at"] - time.time()) <= 90,
        "IDENTITY_MISMATCH",
        3,
    )
    target = request["target"]
    validate(target, extended=True)
    for key in ("resources", "environments", "catalog"):
        require(
            type(data[key]) is dict and set(data[key]) == set(target[key]), "INVALID_OBSERVATION", 5
        )
    for item in [
        data["storage"],
        *data["resources"].values(),
        *data["environments"].values(),
        *data["catalog"].values(),
    ]:
        require(type(item) is dict and type(item.get("ok")) is bool, "INVALID_OBSERVATION", 5)
        if item["ok"]:
            codec.fields(item, "ok result")
            require(type(item["result"]) is dict, "INVALID_OBSERVATION", 5)
        else:
            codec.fields(item, "ok error detail")
            require(
                isinstance(item["error"], str)
                and re.fullmatch(r"[A-Z_]{2,48}", item["error"])
                and type(item["detail"]) is dict,
                "INVALID_OBSERVATION",
                5,
            )
    if data["storage"]["ok"]:
        bindings.storage(target, target["root"], data["storage"]["result"])
    for key, item in data["resources"].items():
        if item["ok"]:
            bindings.storage(target, target["resources"][key], item["result"])
    for key, item in data["catalog"].items():
        if item["ok"]:
            resolved, _ = bindings.resolve(
                target["catalog"][key], target["aliases"], target["root"]
            )
            require(item["result"].get("physical") == resolved, "PATH_CHANGED", 3)
    for key, item in data["environments"].items():
        if item["ok"]:
            bindings.environment(target, key, item["result"])
    return dict(data)


def inspect(home: Path, host: Host, grant: str, target: Record) -> Record:
    scope = validate(target, extended=True)
    bound = access.endpoint(home, host)
    request = dict(account=host.user, target=target, nonce=codec.identifier())
    payload = encode(request)
    expanded = _expanded(target)
    if expanded:
        try:
            payload = survey_frames.pack(payload, survey_frames.REQUEST)
        except ValueError as exc:
            raise Problem("REQUEST_LIMIT", 3) from exc
    require(len(payload) <= survey_frames.INPUT_LIMIT, "REQUEST_LIMIT")
    try:
        raw = access.exchange(
            home, host, grant, "survey", scope, command(expanded=expanded), payload, timeout=35
        )
        data = verify(raw, request)
        require(bound == access.endpoint(home, host), "IDENTITY_INVALIDATED", 3)
    except Problem as exc:
        access.keep(home, host, "survey", bound, {}, exc.code)
        raise
    access.keep(home, host, "survey", bound, dict(scope=scope, report=data))
    return data
