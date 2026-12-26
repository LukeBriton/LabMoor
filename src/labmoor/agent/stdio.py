"""Synchronous MCP stdio. One brief, share, study or controller grant per process."""

from __future__ import annotations

import re
from pathlib import Path
from typing import BinaryIO

from .. import __version__
from ..private import Problem, Record, decode, encode, local_file
from . import briefs, grants, live, study, study_tools, tools

MAX_LINE = 16384
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
MODERN = "2026-07-28"
VERSION = "io.modelcontextprotocol/protocolVersion"
CAPS = "io.modelcontextprotocol/clientCapabilities"
SERVER = "io.modelcontextprotocol/serverInfo"
INFO = dict(name="labmoor-brief", version=__version__)
FEATURES: Record = {"tools": {}}
UNSUPPORTED = -32022
MESSAGES = {
    -32700: "Parse error",
    -32600: "Invalid request",
    -32601: "Method not found",
    -32602: "Invalid parameters",
    -32603: "Local operation unavailable",
    UNSUPPORTED: "Unsupported protocol version",
}


def error(key: object, code: int, data: Record | None = None) -> Record:
    detail: Record = dict(code=code, message=MESSAGES[code])
    if data:
        detail["data"] = data
    return dict(jsonrpc="2.0", id=key, error=detail)


def identifier(key: object) -> bool:
    return (
        type(key) is int
        and isinstance(key, int)
        and abs(key) < 2**53
        or isinstance(key, str)
        and bool(re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", key))
    )


class Session:
    def __init__(
        self,
        home: Path,
        key: str,
        *,
        shared: bool = False,
        study_mode: bool = False,
        controller_mode: bool = False,
        legacy_only: bool = False,
    ) -> None:
        self.shared = shared or study_mode or controller_mode
        if controller_mode:
            if shared or study_mode:
                raise ValueError("Choose one grant")
            from . import controller

            self.provider = controller
        else:
            self.provider = study_tools if study_mode else live
        self.info = dict(name=self.provider.INFO_NAME, version=__version__) if self.shared else INFO
        self.home = home
        self.key = key
        self.legacy_only = legacy_only
        self.legacy = ""
        self.ready = False

    def receive(self, raw: bytes) -> Record | None:
        try:
            msg = decode(raw)
        except Problem:
            return error(None, -32600 if raw.lstrip().startswith(b"[") else -32700)
        method = msg.get("method")
        if (
            msg.get("jsonrpc") != "2.0"
            or type(method) is not str
            or not set(msg) <= {"jsonrpc", "method", "params", "id"}
        ):
            return error(None, -32600)
        content = msg.get("params", {})
        if "id" not in msg:
            if (
                method == "notifications/initialized"
                and self.legacy
                and type(content) is dict
                and set(content) <= {"_meta"}
            ):
                self.ready = True
            return None
        key = msg["id"]
        if not identifier(key):
            return error(None, -32600)
        if type(content) is not dict:
            return error(key, -32602)
        params = dict(content)
        meta = params.pop("_meta", {})
        if type(meta) is not dict:
            return error(key, -32602)
        if method == "initialize":
            if (
                self.legacy
                or VERSION in meta
                or set(params) != {"protocolVersion", "clientInfo", "capabilities"}
                or type(params["protocolVersion"]) is not str
                or type(params["clientInfo"]) is not dict
                or type(params["capabilities"]) is not dict
                or not all(type(params["clientInfo"].get(k)) is str for k in ("name", "version"))
            ):
                return error(key, -32602)
            version = params["protocolVersion"]
            self.legacy = version if version in LEGACY else LEGACY[0]
            result = dict(protocolVersion=self.legacy, capabilities=FEATURES, serverInfo=self.info)
            return dict(jsonrpc="2.0", id=key, result=result)
        modern = VERSION in meta or CAPS in meta or method == "server/discover"
        if modern:
            if self.legacy_only:
                # Discovery-aware clients can now negotiate the initialized protocol.
                if method == "server/discover":
                    return error(key, -32601)
                return error(key, UNSUPPORTED, dict(supported=list(LEGACY)))
            requested = meta.get(VERSION)
            if (
                type(requested) is not str
                or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", requested)
                or type(meta.get(CAPS)) is not dict
            ):
                return error(key, -32602)
            if requested != MODERN:
                return error(
                    key, UNSUPPORTED, dict(requested=requested, supported=[MODERN, *LEGACY])
                )
        elif not self.ready and method != "ping":
            return error(key, -32602)
        typed = modern or self.legacy in LEGACY[:2]
        answer: Record
        if method == "server/discover":
            if params:
                return error(key, -32602)
            answer = dict(capabilities=FEATURES, supportedVersions=[MODERN, *LEGACY])
        elif method == "ping":
            if params:
                return error(key, -32602)
            answer = {}
        elif method == "tools/list":
            if params:
                return error(key, -32602)
            definitions = (
                self.provider.definitions(self.home, self.key, typed)
                if self.shared
                else tools.definitions(typed)
            )
            answer = dict(tools=definitions)
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments", {})
            if (
                set(params) - {"name", "arguments"}
                or type(name) is not str
                or (self.shared and not re.fullmatch(r"labmoor_[a-z_]{1,52}", name))
                or (not self.shared and name not in (tools.STATUS, tools.RESULT))
                or type(args) is not dict
            ):
                return error(key, -32602)
            dispatch = self.provider.invoke if self.shared else tools.call
            answer = dispatch(self.home, self.key, name, args, typed)
        else:
            return error(key, -32601)
        if modern:
            answer.update(resultType="complete", _meta={SERVER: self.info})
        return dict(jsonrpc="2.0", id=key, result=answer)


def run(
    home: Path,
    key: str,
    reader: BinaryIO,
    writer: BinaryIO,
    *,
    shared: bool = False,
    study_mode: bool = False,
    legacy: bool = False,
) -> int:
    try:
        home = local_file(home).absolute()
        if shared and study_mode:
            return 3
        if study_mode:
            study.load(home, key)
        elif shared:
            grants.load(home, key)
        else:
            briefs.load(home, key)
    except (Problem, OSError, ValueError, TypeError, LookupError, RecursionError, OverflowError):
        return 3
    session = Session(home, key, shared=shared, study_mode=study_mode, legacy_only=legacy)
    return serve(session, reader, writer)


def serve(session: Session, reader: BinaryIO, writer: BinaryIO) -> int:
    """Apply identical frame bounds and redaction to every transport profile."""
    try:
        while raw := reader.readline(MAX_LINE + 1):
            if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
                writer.write(encode(error(None, -32600)) + b"\n")
                writer.flush()
                return 2
            try:
                reply = session.receive(raw)
                if reply is None:
                    continue
                result = encode(reply) + b"\n"
            except Exception:
                result = encode(error(None, -32603)) + b"\n"
            if len(result) > 65536:
                return 5
            writer.write(result)
            writer.flush()
    except (KeyboardInterrupt, BrokenPipeError, OSError):
        return 0
    return 0
