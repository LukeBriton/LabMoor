"""Review registered working bytes against the local Git index and a historical Run."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from ..execution import codec
from ..inventory import token
from ..private import Record, digest, require
from ..snapshot import source
from . import offline, project_scope, records, source_review, workspace
from . import protocol as wire
from .exposure import Catalog


def tree_ids(root: Path, head: str | None, selected: list[str]) -> dict[str, str]:
    """Read only object IDs for selected paths. Never run a diff or clean filter."""
    committed: dict[str, str] = {}
    if head:
        for i in range(0, len(selected), 16):
            batch = selected[i : i + 16]
            raw = source.git(root, "ls-tree", "-z", head, "--", *batch)
            require(not raw or raw.endswith(b"\0"), "GIT_METADATA", 3)
            for item in raw.split(b"\0")[:-1]:
                metadata, sep, name = item.partition(b"\t")
                path = name.decode()
                require(
                    sep
                    and path in batch
                    and path not in committed
                    and re.fullmatch(
                        rb"[0-7]{6} (blob|tree|commit) (?:[a-f0-9]{40}|[a-f0-9]{64})", metadata
                    ),
                    "GIT_METADATA",
                    3,
                )
                committed[path] = metadata.split()[-1].decode("ascii")
    return committed


def git_state(
    project: Record, info: Record, raw: bytes, selected: list[str], rows: list[Record]
) -> Record | None:
    root = Path(project["root"])
    head, index = workspace.source_index(root, selected)
    require(
        digest(dict(project=project, head=head, index=index)) == info["origin"],
        "PROJECT_CHANGED",
        3,
    )
    if not os.path.lexists(root / ".git"):
        require(not (head or index), "PROJECT_CHANGED", 3)
        return None
    committed = tree_ids(root, head, selected)
    offset = staged = changed = 0
    for row in rows:
        if row["after"] is None:
            continue
        size, path = row["after"]["bytes"], row["path"]
        oid, old = index.get(path), committed.get(path)
        state = None
        if oid != old:
            staged += 1
            state = "removed" if not oid else ("modified" if old else "added")
        same = None
        if oid:
            require(re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", oid), "GIT_METADATA", 3)
            # Object ID compatibility only. Manifest integrity always uses SHA-256.
            blob = f"blob {size}\0".encode() + raw[offset : offset + size]
            same = (
                hashlib.new(
                    "sha1" if len(oid) == 40 else "sha256", blob, usedforsecurity=False
                ).hexdigest()
                == oid
            )
            changed += int(not same)
        row["git"] = dict(staged=state, matches_index=same)
        offset += size
    require(offset == len(raw), "SOURCE_MISMATCH", 5)
    return dict(head=head, staged=staged, changed=changed, untracked=len(selected) - len(index))


def inspect(home: Path, args: Record) -> Record:
    codec.fields(args, "project key files" + (" against" if "against" in args else ""))
    codec.sha(args["key"])
    cat = Catalog(home)
    require(cat.clean(args["project"]), "PRIVATE_INPUT", 3)
    name = token(args["project"])
    project = workspace.stored(home, "projects", name)
    require(digest(project) == args["key"], "PROJECT_CHANGED", 3)
    wire.paths(args["files"])
    selected = sorted(args["files"])
    require(all(cat.clean(path) for path in project["files"]), "PRIVATE_INPUT", 3)
    previous = before = None
    if "against" in args:
        codec.uuid(args["against"])
        with offline.view(home) as db:
            previous = records.load(db, args["against"])[0]
            require(
                previous["settings"]["project"] == name
                and project_scope.associated(db, home, previous) == args["key"],
                "PROJECT_CHANGED",
                3,
            )
        before = source_review.files(cat, previous)
    info, raw = workspace.select(home, project, selected)
    manifest = info["manifest"]
    after = {
        item["path"]: dict(bytes=item["bytes"], sha256=item["sha256"]) for item in manifest["files"]
    }
    review = source_review.difference(after, previous, before)
    git = git_state(project, info, raw, selected, review["files"])
    require(project == workspace.stored(home, "projects", name), "PROJECT_CHANGED", 3)
    return dict(
        current=dict(snapshot=info["snapshot"], count=len(after), bytes=len(raw)),
        working=dict(project=name, origin=info["origin"], git=git, against=args.get("against")),
        **review,
    )


def review(home: Path, name: str, files: list[str] | None, against: str | None) -> Record:
    project = workspace.stored(home, "projects", name)
    args = dict(
        project=name, key=digest(project), files=project["files"] if files is None else files
    )
    if against is not None:
        args["against"] = against
    return inspect(home, args)
