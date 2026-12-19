"""Prepare an editable private list. Only later registration may read selected source bytes."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ..execution import codec
from ..inventory import token
from ..private import Problem, Record, local_file, require
from ..snapshot import policy, source
from . import discovery, workspace
from . import protocol as wire
from .exposure import Catalog


def tracked(root: Path, directory: str) -> tuple[list[str], int]:
    """One bounded index query per literal subtree, never an untracked directory walk."""
    require(os.path.lexists(root / ".git"), "GIT_REQUIRED", 3)
    policy.plain(root / ".git", directory=True)
    prefix = "" if directory == "." else directory + "/"
    policy.names([prefix + "module.py"])
    policy.tree(root / directory)
    raw = source.git(
        root, "ls-files", "--cached", "--stage", "-z", "--", *([directory] if prefix else [])
    )
    require(not raw or raw.endswith(b"\0"), "GIT_METADATA", 3)
    candidates: list[str] = []
    excluded = 0
    for item in raw.split(b"\0")[:-1]:
        metadata, sep, encoded = item.partition(b"\t")
        require(
            sep and re.fullmatch(rb"[0-7]{6} (?:[0-9a-f]{40}|[0-9a-f]{64}) [0-3]", metadata),
            "GIT_METADATA",
            3,
        )
        if not encoded.endswith(b".py"):
            continue
        if not metadata.startswith((b"100644 ", b"100755 ")) or not metadata.endswith(b" 0"):
            excluded += 1
            continue
        try:
            name = encoded.decode("utf-8")
        except UnicodeDecodeError:
            excluded += 1
            continue
        require(name.startswith(prefix), "GIT_SELECTION", 3)
        candidates.append(name)
    return candidates, excluded


def metadata(root: Path, name: str, protected: list[Path], catalog: Catalog) -> int:
    policy.names([name])
    require(catalog.clean(name), "PRIVATE_NAME", 3)
    info = workspace.source_stat(root / name, protected)
    require(info.st_size <= wire.PER_FILE, "FILE_LIMIT", 3)
    return info.st_size


def render(name: str, root: Path, selected: list[str]) -> bytes:
    text = [
        "# Private draft. Review every entry before registration.",
        "# Registering this list reads the current working files.",
        "project = " + json.dumps(name),
        "root = " + json.dumps(root.as_posix(), ensure_ascii=False),
        "files = [",
        *["  " + json.dumps(path, ensure_ascii=False) + "," for path in selected],
        "]",
    ]
    data = ("\n".join(text) + "\n").encode("utf-8")
    require(len(data) <= 65536, "FILE_LIMIT", 3)
    return data


def prepare(
    home: Path,
    project: str,
    directory: Path,
    files: list[str],
    subtrees: list[str],
    *,
    scan: list[str] | None = None,
) -> Record:
    name = token(project)
    require(not (scan and subtrees), "INCOMPATIBLE_SELECTION", 3)
    subtrees = scan or subtrees
    require(files or subtrees, "EMPTY_SELECTION", 3)
    require(len(files) <= 256 and len(subtrees) <= 8, "SELECTION_LIMIT", 3)
    keys = [value.upper().casefold() for value in subtrees]
    require(len(set(keys)) == len(subtrees), "DUPLICATE_SELECTION", 3)
    require(
        not any(
            left != right and (left == "." or right.startswith(left + "/"))
            for left in keys
            for right in keys
        ),
        "OVERLAPPING_SELECTION",
        3,
    )
    root = local_file(directory).absolute()
    require(str(root).isprintable(), "INVALID_ROOT", 3)
    protected = workspace.source_root(home, root)
    catalog = Catalog(home)
    require(catalog.clean(name), "PRIVATE_NAME", 3)
    if files:
        wire.paths(files)
    sizes = {path: metadata(root, path, protected, catalog) for path in files}
    excluded = skipped = 0
    discovered: dict[str, list[str]] = {}
    if scan:
        discovered, excluded, skipped = discovery.discover(root, subtrees, catalog)
    for subtree in subtrees:
        if scan:
            entries = discovered[subtree]
        else:
            entries, rejected = tracked(root, subtree)
            excluded += rejected
        matched = False
        for path in entries:
            try:
                sizes[path] = metadata(root, path, protected, catalog)
            except (OSError, Problem):
                excluded += 1
                continue
            matched = True
            require(len(sizes) <= 256, "SELECTION_LIMIT", 3)
        require(matched, "NO_DISCOVERED_PYTHON" if scan else "NO_TRACKED_PYTHON", 3)
    selected = sorted(sizes)
    wire.paths(selected)
    # Apply the same manifest and Git limits as registration without opening a source file.
    total = sum(sizes.values())
    require(0 < total <= wire.SOURCE, "SOURCE_LIMIT", 3)
    rows = [dict(path=path, bytes=sizes[path], sha256="0" * 64) for path in selected]
    wire.manifest(dict(version=3, files=rows, bytes=total))
    _, index = workspace.source_index(root, selected)
    if scan:
        require(not index and not discovery.boundary(root), "DISCOVERY_BOUNDARY", 3)
    else:
        require(set(sizes).difference(files) <= index.keys(), "GIT_SELECTION", 3)
    data = render(name, root, selected)
    dest = policy.folder(home, "research", "selections") / (codec.identifier() + ".local.toml")
    require(not os.path.lexists(dest), "DESTINATION_EXISTS", 3)
    policy.publish(dest, data)
    return dict(
        file=dest.relative_to(home).as_posix(),
        files=len(sizes),
        tracked=len(index),
        excluded_python=excluded,
        skipped_directories=skipped,
        estimated_bytes=total,
        registered=False,
        submitted=False,
    )
