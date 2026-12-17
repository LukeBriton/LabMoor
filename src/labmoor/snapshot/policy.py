"""Shared path, content and on-disk invariants for small text projects."""

import hashlib
import os
import re
import stat
import tempfile
import unicodedata
from pathlib import Path

from ..execution.codec import check, fields, fingerprint, integer, sha
from ..private import Record, encode, require

VERSION = "p03.1"
BLOCK = 16384
FILE = 262144
TOTAL = 1048576
MAX_FILES = 64
DENIED = set(
    "venv env virtualenv site-packages node_modules __pycache__ data dataset datasets "
    "model models weights checkpoints checkpoint runs outputs output results out wandb "
    "log logs build dist artifacts cache secrets credentials ssh keys tensorboard "
    "conda ckpt experiment experiments training_runs mlruns history".split()
)
RESERVED = re.compile(r"(?i)(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])")
SENSITIVE = re.compile(
    r"(?i)(?:id_rsa|id_ed25519|id_ecdsa|id_dsa|private[-_]?key|password|passwd|"
    r"api[-_]?key|auth|credential|token|secret|known_hosts|cookies|\.local\.|"
    r"checkpoint|dataset|\.pem\.|\.key\.|\.safetensors\.)"
)
SECRET = re.compile(
    rb"(?i)(?:private key|ssh-(?:rsa|ed25519) |sk-[a-z0-9_-]{8}|gh[pousr]_|github_pat_|"
    rb"AKIA[A-Z0-9]{16}|bearer\s+\S+|://[^/:\s]+:[^/\s]+@|"
    rb"(?:password|passwd|api[_-]?key|secret|token|authorization|access[_-]?key)"
    rb"[\x22']?\s*[:=])"
)


def hash_bytes(data: bytes | bytearray) -> str:
    return hashlib.sha256(data).hexdigest()


def names(paths: list[str], *, artifact: bool = False) -> None:
    """Reject aliases of files and of intermediate directories on either platform."""
    check(isinstance(paths, list) and len(paths) <= MAX_FILES)
    seen: dict[str, tuple[str, bool]] = {}
    for name in paths:
        check(isinstance(name, str))
        require(
            0 < len(name.encode()) <= 180
            and unicodedata.normalize("NFC", name) == name
            and name.isprintable()
            and unicodedata.normalize("NFKC", name) == name,
            "UNSAFE_PATH",
        )
        parts = name.split("/")
        require(len(parts) <= 8, "UNSAFE_PATH")
        for i, part in enumerate(parts):
            require(
                part
                and part[0] not in ". "
                and part[-1] not in ". "
                and all(c.isalnum() or c in "-_. " for c in part)
                and not RESERVED.fullmatch(part.split(".")[0].rstrip())
                and part.casefold() not in DENIED
                and not (
                    i < len(parts) - 1 and DENIED.intersection(re.split("[-_. ]", part.casefold()))
                )
                and not SENSITIVE.search(part),
                "UNSAFE_PATH",
            )
            prefix = "/".join(parts[: i + 1])
            key = prefix.upper().casefold()
            directory = i < len(parts) - 1
            require(key not in seen or directory and seen[key] == (prefix, True), "PATH_COLLISION")
            seen[key] = (prefix, directory)
        allowed = (
            (".txt", ".json", ".csv", ".md")
            if artifact
            else (".py", ".txt", ".json", ".toml", ".md", ".yaml", ".yml", ".ini", ".cfg")
        )
        require(name.endswith(allowed), "TYPE_DENIED")


def clean(data: bytes) -> None:
    data.decode("utf-8")
    require(b"\0" not in data and not SECRET.search(data), "SENSITIVE_CONTENT", 3)


def policy(p: Record) -> None:
    fields(p, "paths count file_bytes total_bytes")
    integer(p["count"], 0, 8)
    integer(p["file_bytes"], 1, FILE)
    integer(p["total_bytes"], 1, TOTAL)
    names(p["paths"], artifact=True)
    require(len(p["paths"]) <= p["count"], "ARTIFACT_LIMIT")


def manifest_id(manifest: Record) -> str:
    fields(manifest, "version files bytes")
    integer(manifest["version"], 1, 1)
    integer(manifest["bytes"], 1, TOTAL)
    files = manifest["files"]
    check(isinstance(files, list) and len(files) <= MAX_FILES and len(encode(manifest)) <= 16384)
    for item in files:
        fields(item, "path bytes sha256")
        integer(item["bytes"], 0, FILE)
        sha(item["sha256"])
    paths = [item["path"] for item in files]
    names(paths)
    check(paths == sorted(paths) and sum(item["bytes"] for item in files) == manifest["bytes"])
    return fingerprint("source-v1", manifest)


def unpack(manifest: Record, raw: bytes) -> dict[str, bytes]:
    manifest_id(manifest)
    require(len(raw) == manifest["bytes"], "INPUT_CHANGED", 5)
    offset = 0
    files = {}
    for item in manifest["files"]:
        data = raw[offset : offset + item["bytes"]]
        require(hash_bytes(data) == item["sha256"], "INPUT_CHANGED", 5)
        clean(data)
        files[item["path"]] = data
        offset += len(data)
    return files


def plain(path: Path, *, directory: bool = False) -> os.stat_result:
    st = path.lstat()
    kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    require(
        kind and not getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
        "UNSAFE_PATH",
        3,
    )
    return st


def tree(path: Path) -> None:
    for component in [*reversed(path.parents), path]:
        plain(component, directory=True)


def folder(root: Path, *parts: str) -> Path:
    tree(root)
    for part in parts:
        root = root / part
        root.mkdir(mode=0o700, exist_ok=True)
        plain(root, directory=True)
    return root


def identity(st: os.stat_result) -> tuple[int, ...]:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def stable(path: Path, limit: int) -> bytes:
    tree(path.parent)
    before = plain(path)
    require(before.st_size <= limit, "FILE_LIMIT", 5)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
        actual = os.fstat(stream.fileno())
    require(
        len(data) == before.st_size
        and identity(before) == identity(plain(path))
        # Windows fstat and lstat may expose different ctime semantics.
        and identity(before)[:4] == identity(actual)[:4],
        "INPUT_CHANGED",
        5,
    )
    return data


def durable(directory: Path) -> None:
    if os.name != "nt":
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish(path: Path, data: bytes) -> None:
    """Publish once. An existing object is acceptable only after a full comparison."""
    tree(path.parent)
    if os.path.lexists(path):
        require(stable(path, len(data)) == data, "CONFLICT", 5)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if os.name == "nt":
        temp.rename(path)
    else:
        os.link(temp, path)
        temp.unlink()
    durable(path.parent)
