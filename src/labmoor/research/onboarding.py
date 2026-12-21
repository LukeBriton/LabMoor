"""Offline first use. Create a new controller or export reviewed, packaged examples."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
from importlib import metadata
from pathlib import Path

from ..private import Problem, Record, local_file, require
from ..snapshot import policy
from . import records

SCRIPTS = ("linear_fit.py", "spirals.py", "dual_train.py")
EXAMPLES = (*SCRIPTS, *(f"{k}.toml.example" for k in ("project", "host", "cpu", "gpu", "dual")))


def destination(path: Path) -> Path:
    target = local_file(path).absolute()
    require(
        ".." not in target.parts and target.parent != target and str(target).isprintable(),
        "INVALID_ROOT",
        3,
    )
    require(not os.path.lexists(target), "DESTINATION_EXISTS", 3)
    require(target.parent.is_dir(), "PARENT_MISSING", 3)
    policy.tree(target.parent)
    return target


def create(home: Path) -> Record:
    root = destination(home)
    root.mkdir(mode=0o700)
    policy.tree(root)
    with records.transaction(root) as db:
        require(db.execute("PRAGMA quick_check").fetchone() == ("ok",), "UNSAFE_LEDGER", 3)
    return dict(initialized=True, hosts=0, submitted=False)


def packaged(base: Path) -> dict[str, bytes]:
    """Use this package's own RECORD, including pip --target and extracted wheel layouts."""
    suffix = "share/labmoor/research/"
    for dist in metadata.distributions(name="labmoor", path=[str(base)]):
        # pip --target moves data files after emitting RECORD. Distribution.files may
        # filter out the old paths, so read the unfiltered checksums directly.
        record = dist.read_text("RECORD") or ""
        rows: dict[str, tuple[str, str]] = {}
        for row in csv.reader(io.StringIO(record)):
            if len(row) != 3:
                continue
            prefix, found, name = row[0].rpartition(suffix)
            if not found or name not in EXAMPLES:
                continue
            require(
                name not in rows
                and re.fullmatch(r"(?:\.\./){0,6}|labmoor-[\w.+-]+\.data/data/", prefix),
                "EXAMPLE_CHANGED",
                3,
            )
            rows[name] = row[0], row[1]
        if not all(k in rows for k in EXAMPLES):
            continue
        result = {}
        for name in EXAMPLES:
            recorded, expected = rows[name]
            path = base / suffix / name
            if not path.exists():
                path = Path(os.path.abspath(base / recorded))
            raw = policy.stable(path, 65536)
            checksum = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
            require(
                expected == "sha256=" + checksum,
                "EXAMPLE_CHANGED",
                3,
            )
            result[name] = raw
        return result
    raise Problem("EXAMPLES_UNAVAILABLE", 3)


def read() -> dict[str, bytes]:
    base = Path(__file__).resolve().parents[2]
    if base.name == "src" and (base.parent / "pyproject.toml").is_file():
        folder = base.parent / "examples" / "research"
        return {name: policy.stable(folder / name, 65536) for name in EXAMPLES}
    return packaged(base)


def examples(home: Path, directory: Path) -> Record:
    home = local_file(home).absolute()
    require(home.is_dir(), "CONTROLLER_MISSING", 3)
    policy.tree(home)
    dest = destination(directory)
    require(
        not dest.resolve().is_relative_to(home.resolve())
        and not home.resolve().is_relative_to(dest.resolve()),
        "INVALID_ROOT",
        3,
    )
    project = dest / "project"
    source = read()
    marker = b'"PRIVATE_LOCAL_PROJECT"'
    require(source["project.toml.example"].count(marker) == 1, "EXAMPLE_CHANGED", 3)
    source["project.toml.example"] = source["project.toml.example"].replace(
        marker, json.dumps(project.as_posix(), ensure_ascii=False).encode()
    )
    for name in SCRIPTS:
        policy.clean(source[name])
    dest.mkdir(mode=0o700)
    policy.folder(dest, "project")
    for name, raw in source.items():
        if name in SCRIPTS:
            policy.publish(project / name, raw)
        else:
            policy.publish(dest / name.replace(".toml.example", ".local.toml"), raw)
    return dict(
        created=True,
        registered=False,
        scripts={name: policy.hash_bytes(source[name]) for name in SCRIPTS},
        configs=[
            name.replace(".toml.example", ".local.toml") for name in EXAMPLES if name not in SCRIPTS
        ],
    )
