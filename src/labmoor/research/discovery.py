"""Explicit metadata-only discovery under trusted local, non-Git source directories."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from ..private import Problem, require
from ..snapshot import policy
from .exposure import Catalog

MAX_ENTRIES = 4096
MAX_DIRECTORIES = 128
MARKERS = (".git", ".gitignore", ".hg", ".svn", "pyvenv.cfg", "conda-meta")


def boundary(directory: Path) -> bool:
    # Don't silently interpret an unreadable directory as outside a repository.
    for marker in MARKERS:
        try:
            (directory / marker).lstat()
        except FileNotFoundError:
            continue
        return True
    return False


def inspect_directory(directory: Path) -> None:
    info = policy.plain(directory, directory=True)
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN, "UNSAFE_PATH")
    require(not boundary(directory), "DISCOVERY_BOUNDARY", 3)


def discover(
    root: Path, subtrees: list[str], catalog: Catalog
) -> tuple[dict[str, list[str]], int, int]:
    """Fail the entire discovery on a budget overrun, including ignored names."""
    require(
        not any(os.path.lexists(parent / ".git") for parent in root.parents),
        "DISCOVERY_BOUNDARY",
        3,
    )
    results: dict[str, list[str]] = {}
    visited = directories = excluded = skipped = 0
    for subtree in subtrees:
        prefix = "" if subtree == "." else subtree + "/"
        policy.names([prefix + "module.py"])
        require(catalog.clean(prefix + "module.py"), "PRIVATE_NAME", 3)
        current = root
        inspect_directory(root)
        for part in Path(subtree).parts:
            current /= part
            inspect_directory(current)
        results[subtree] = []
        pending = [current]
        while pending:
            folder = pending.pop()
            directories += 1
            require(directories <= MAX_DIRECTORIES, "DISCOVERY_LIMIT", 3)
            policy.tree(folder)
            inspect_directory(folder)
            with os.scandir(folder) as entries:
                for item in entries:
                    visited += 1
                    require(visited <= MAX_ENTRIES, "DISCOVERY_LIMIT", 3)
                    path = folder / item.name
                    name = path.relative_to(root).as_posix()
                    try:
                        if item.is_dir(follow_symlinks=False):
                            policy.names([name + "/module.py"])
                            require(catalog.clean(name + "/module.py"), "PRIVATE_NAME", 3)
                            inspect_directory(path)
                            pending.append(path)
                        elif name.endswith(".py"):
                            policy.names([name])
                            info = policy.plain(path)
                            require(
                                not getattr(info, "st_file_attributes", 0)
                                & stat.FILE_ATTRIBUTE_HIDDEN,
                                "UNSAFE_PATH",
                            )
                            results[subtree].append(name)
                    except (OSError, Problem, UnicodeError):
                        if name.endswith(".py"):
                            excluded += 1
                        else:
                            skipped += 1
    return results, excluded, skipped
