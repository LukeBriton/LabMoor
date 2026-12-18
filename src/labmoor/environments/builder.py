"""Private final prefixes. Neither pip nor a shell is involved."""

import os
import shutil
import sys
import venv
from pathlib import Path

from ..private import Record, digest, require
from ..snapshot.policy import durable, folder, hash_bytes, plain, stable, tree
from . import observe, wheels
from .spec import MAX_WHEEL

RESERVE = 64 * 1024**2


def platform_issues(d: Record) -> list[Record]:
    actual = observe.target()
    return [
        dict(code=key.upper() + "_MISMATCH", expected=value, actual=actual[key])
        for key, value in d["target"].items()
        if actual[key] != value
    ]


def inputs(d: Record) -> Record:
    require(
        sys.implementation.name == "cpython"
        and sys.platform in ("linux", "win32")
        and not getattr(sys, "abiflags", ""),
        "UNSUPPORTED_RUNTIME",
    )
    return dict(
        adapter="flat-wheel-v1",
        base_sha256=hash_bytes(stable(observe.base(), 128 * 1024**2)),
        base=digest(str(observe.base())),
        runtime=observe.local_identity(),
        target=d["target"],
        packages=d["packages"],
        wheels=d["wheels"],
        cache=digest(d["environment"]["wheelhouse"]),
        options=dict(pip=False, symlinks=False, system_site=False, network=False),
    )


def space(parent: Path) -> None:
    while not parent.exists():
        require(parent != parent.parent, "STORAGE_UNAVAILABLE")
        parent = parent.parent
    tree(parent)
    require(shutil.disk_usage(parent).free >= RESERVE, "INSUFFICIENT_SPACE", 5)


def inventory(prefix: Path) -> str:
    """Include every managed file, even unrequested imports and unexpected additions."""
    hashes: Record = {}
    remaining = 128 * 1024**2
    todo = [prefix]
    while todo:
        root = todo.pop()
        for name in observe.entries(root, 512):
            path = root / name
            key = path.relative_to(prefix).as_posix()
            require(len(hashes) < 512 and len(path.relative_to(prefix).parts) <= 10, "PREFIX_LIMIT")
            if os.name != "nt" and key == "lib64" and path.is_symlink():
                require(os.readlink(path) == "lib", "UNSAFE_PATH")
                hashes[key] = "link:lib"
            elif path.is_dir():
                plain(path, directory=True)
                hashes[key] = "directory"
                todo.append(path)
            else:
                raw = stable(path, remaining)
                remaining -= len(raw)
                hashes[key] = hash_bytes(raw)
    return digest(hashes)


def verify_installation(prefix: Path, d: Record) -> None:
    """Recheck the whole installed payload before taking the initial drift baseline."""
    files, issues = wheels.resolve(d)
    require(not issues, "BUILD_INPUT_CHANGED", 3)
    _, _, site = observe.paths(d["environment"], prefix)
    layout: dict[Path, set[str]] = {}
    for name, data in files.items():
        path = site / name
        layout.setdefault(site, set()).add(name.split("/")[0])
        layout.setdefault(path.parent, set()).add(path.name)
        require(stable(path, MAX_WHEEL) == data, "INSTALL_MISMATCH", 5)
    for parent, names in layout.items():
        require(set(observe.entries(parent)) == names, "INSTALL_MISMATCH", 5)


def install(prefix: Path, d: Record, source: Record) -> None:
    files, issues = wheels.resolve(d)
    require(not issues and inputs(d) == source and not platform_issues(d), "BUILD_INPUT_CHANGED", 3)
    space(prefix.parent)
    tree(prefix.parent)
    prefix.mkdir(mode=0o700)
    durable(prefix.parent)
    venv.EnvBuilder(with_pip=False, symlinks=False).create(str(prefix))
    _, _, site = observe.paths(d["environment"], prefix)
    tree(site)
    for name, data in files.items():
        path = site / name
        folder(site, *name.split("/")[:-1])
        with path.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        require(stable(path, len(data)) == data, "INSTALL_MISMATCH", 5)
        durable(path.parent)
    durable(site)
    durable(prefix)
    require(inputs(d) == source, "BUILD_INPUT_CHANGED", 3)
