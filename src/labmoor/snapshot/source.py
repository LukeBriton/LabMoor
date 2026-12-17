"""Local Git metadata only. Never ask Git to read, filter or export source bytes."""

import os
import re
import subprocess
from pathlib import Path
from threading import Timer

from ..private import Problem, Record, local_file, require
from .policy import FILE, TOTAL, clean, hash_bytes, manifest_id, names, plain, stable, tree


def git(root: Path, *args: str) -> bytes:
    keys = ("SystemRoot", "WINDIR", "PATH", "ProgramFiles", "TEMP", "TMP")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="",
        GIT_TERMINAL_PROMPT="0",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_LITERAL_PATHSPECS="1",
        LC_ALL="C",
    )
    cmd = [
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.untrackedCache=false",
        "--git-dir=.git",
        "--work-tree=.",
        *args,
    ]
    with subprocess.Popen(
        cmd,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        timer = Timer(10, proc.kill)
        timer.start()
        try:
            assert proc.stdout is not None
            data = proc.stdout.read(65537)
            if len(data) > 65536:
                proc.kill()
                raise Problem("GIT_LIMIT")
            result = proc.wait()
            if args[0] == "rev-parse" and result == 1:
                return b""
            require(result == 0, "GIT_METADATA")
            return data
        finally:
            timer.cancel()


def select(
    root: Path, tracked: list[str], untracked: list[str], *, protected: tuple[Path, ...] = ()
) -> tuple[Record, bytes]:
    require(local_file(root).is_absolute() and ".." not in root.parts, "INVALID_ROOT")
    tree(root)
    plain(root / ".git", directory=True)
    require(isinstance(tracked, list) and isinstance(untracked, list), "INVALID_SELECTION")
    names(tracked + untracked)
    head = git(root, "rev-parse", "--verify", "--quiet", "HEAD").strip().decode("ascii")
    require(not head or re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", head), "GIT_METADATA")
    selected = sorted(tracked + untracked)
    require(selected, "EMPTY_SELECTION")
    entries = git(root, "ls-files", "--stage", "-z", "--", *selected)
    index = {}
    for entry in entries.split(b"\0")[:-1]:
        meta, name = entry.decode().split("\t", 1)
        mode, oid, stage = meta.split()
        require(stage == "0" and mode in ("100644", "100755") and name in tracked, "GIT_SELECTION")
        index[name] = oid
    deleted = []
    excluded = []
    files = []
    raw = bytearray()
    for name in selected:
        path = root / name
        try:
            tree(path.parent)
            plain(path)
        except FileNotFoundError:
            if name in tracked:
                if name not in index:
                    require(
                        head
                        and git(root, "ls-files", "--with-tree=HEAD", "-z", "--", name)
                        == name.encode() + b"\0",
                        "MISSING_SOURCE",
                    )
                deleted.append(name)
                continue
            raise Problem("MISSING_SOURCE") from None
        if name in tracked:
            require(name in index, "GIT_SELECTION")
        else:
            result = git(root, "ls-files", "-z", "--others", "--exclude-standard", "--", name)
            if not result:
                excluded.append(name)
                continue
            require(result == name.encode() + b"\0", "GIT_SELECTION")
        require(not any(path.samefile(p) for p in protected), "PROTECTED_FILE", 3)
        data = stable(path, FILE)
        clean(data)
        raw.extend(data)
        require(len(raw) <= TOTAL, "SOURCE_LIMIT")
        files.append(dict(path=name, bytes=len(data), sha256=hash_bytes(data)))
    manifest = dict(version=1, files=files, bytes=len(raw))
    return dict(
        snapshot=manifest_id(manifest),
        manifest=manifest,
        provenance=dict(
            root=str(root),
            head=head or None,
            index=index,
            tracked=tracked,
            untracked=untracked,
            deleted=deleted,
        ),
        exclusions=dict(ignored_or_unlisted=excluded, default="all unselected paths"),
    ), bytes(raw)
