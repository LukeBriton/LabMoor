"""Bounded, private local records. No implicit directory creation on reads."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

Record = dict[str, Any]


class Problem(Exception):
    def __init__(self, code: str, status: int = 2):
        self.code = code
        self.status = status
        super().__init__(code)


def require(test: object, code: str = "INVALID_PROFILE", status: int = 2) -> None:
    if not test:
        raise Problem(code, status)


def encode(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data: object) -> str:
    return hashlib.sha256(encode(data)).hexdigest()


def local_file(path: Path) -> Path:
    # Reject UNC and Windows device paths before even a filesystem stat.
    require(not path.as_posix().startswith(("//", "\\\\")), "NONLOCAL_PATH")
    return path


def read(path: Path, limit: int = 262144) -> bytes:
    require(local_file(path).is_file(), "FILE_UNAVAILABLE", 5)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, "FILE_LIMIT", 5)
    return raw


def decode(raw: bytes, code: str = "INVALID_RECORD") -> Record:
    def unique(pairs: list[tuple[str, Any]]) -> Record:
        data = dict(pairs)
        require(len(data) == len(pairs), code, 5)
        return data

    def invalid(token: str) -> None:
        raise Problem(code, 5)

    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
        require(isinstance(data, dict), code, 5)
        return dict(data)
    except (ValueError, RecursionError) as exc:
        raise Problem(code, 5) from exc


def write(path: Path, data: Record) -> None:
    raw = encode(data)
    require(len(raw) <= 262144, "FILE_LIMIT", 5)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
