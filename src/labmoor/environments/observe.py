"""Explicit metadata sources. No activation, interpreter start or live host inspection."""

import os
import platform
import re
import sys
import sysconfig
from email.parser import BytesParser
from pathlib import Path

from .. import state
from ..inventory import inventory
from ..private import Problem, Record, decode, digest, require
from ..snapshot.policy import hash_bytes, plain, stable, tree
from .spec import CUDA, MAX_RESOURCE, VERSION, match


def target() -> Record:
    return dict(
        python=platform.python_version(),
        abi=sysconfig.get_config_var("SOABI") or sys.implementation.cache_tag,
        platform=sysconfig.get_platform(),
    )


def base() -> Path:
    return Path(getattr(sys, "_base_executable", sys.executable)).resolve(strict=True)


def local_identity() -> Record:
    libc = None
    if hasattr(os, "confstr") and "CS_GNU_LIBC_VERSION" in getattr(os, "confstr_names", {}):
        libc = os.confstr("CS_GNU_LIBC_VERSION")
    return dict(
        host=digest(["local", platform.node(), sys.platform, platform.machine()]),
        target=target(),
        implementation=sys.implementation.name,
        machine=platform.machine(),
        os=platform.system(),
        libc=libc,
    )


def cause(exc: OSError | Problem) -> str:
    if isinstance(exc, Problem):
        return exc.code
    return "MISSING" if isinstance(exc, FileNotFoundError) else "INACCESSIBLE"


def resources(d: Record) -> tuple[list[Record], list[Record]]:
    found = []
    issues = []
    for req in d["resources"]:
        key = dict(id=req["id"], kind=req["kind"])
        maps = [
            m
            for m in d["mappings"]
            if all(m[k] == v for k, v in key.items()) and m["host"] == d["host"]
        ]
        try:
            require(maps, "UNMAPPED")
            require(len(maps) == 1, "CONFLICT")
            m = maps[0]
            require(req["version"] == m["version"], "VERSION_MISMATCH")
            require(d["host"] == "local", "UNVERIFIED")
            path = Path(m["root"]) / m["path"]
            raw = stable(path, MAX_RESOURCE)
            require(hash_bytes(raw) == req["sha256"], "CONTENT_CHANGED")
            st = plain(path)
            found.append(
                dict(
                    **key,
                    version=req["version"],
                    bytes=len(raw),
                    sha256=req["sha256"],
                    mapping=digest([m, st.st_dev, st.st_ino]),
                )
            )
        except (OSError, Problem) as exc:
            issues.append(dict(**key, code="RESOURCE_" + cause(exc)))
    return found, issues


def cache(home: Path, d: Record) -> Record:
    """Bind by original approved relative path, never by a guessed environment index."""
    host = next((h for h in inventory(home) if h.id == d["host"]), None)
    if not host:
        raise Problem("UNKNOWN_HOST")
    grant = state.permit(home, host)
    paths = grant["scope"]["envs"]
    root = d["environment"]["root"]
    require(paths.count(root) == 1, "NOT_AUTHORIZED", 3)
    row = state.observe(home, host, False)
    require(row["data"] is not None and row["state"] == "fresh", "CACHE_" + row["state"].upper(), 3)
    data = row["data"]
    entry = data["environments"][paths.index(root)]
    require(entry["kind"] is not None, "ENV_UNVERIFIED", 3)
    facts = {k: data.get(k) for k in ("driver_cuda", "toolkit")}
    facts.update({k: entry[k] for k in ("cuda_runtime", "torch", "torch_cuda")})
    return dict(
        kind=entry["kind"],
        source="p01-cache",
        sampled_at=row["observed_at"],
        python=entry["python"],
        platform=[data["os"], data["arch"]],
        packages={"torch": entry["torch"]} if entry["torch"] else {},
        cuda=facts,
        scope=grant["binding"],
        runtime="unverified",
    )


def entries(path: Path, limit: int = 2048) -> list[str]:
    tree(path)
    names: list[str] = []
    with os.scandir(path) as rows:
        for row in rows:
            require(len(names) < limit, "METADATA_LIMIT")
            names.append(row.name)
    return sorted(names)


def metadata(site: Path, root: Path, kind: str) -> tuple[Record, str | None, str]:
    """Read only known metadata filenames in explicitly selected directories."""
    hashes: Record = {}
    packages: Record = {}
    total = 0

    def take(path: Path) -> bytes:
        nonlocal total
        raw = stable(path, 2 * 1024**2)
        total += len(raw)
        require(total <= 16 * 1024**2, "METADATA_LIMIT")
        hashes[str(path.relative_to(root))] = hash_bytes(raw)
        return raw

    def add(name: str, version: str) -> None:
        key = match(name, r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}").lower().replace("-", "_")
        value = match(version, VERSION)
        require(key not in packages or packages[key] == value, "PACKAGE_CONFLICT")
        packages[key] = value

    python = None
    if kind == "venv":
        cfg = take(root / "pyvenv.cfg").decode("utf8")
        versions = re.findall(r"(?m)^version\s*=\s*(\d+\.\d+\.\d+)[ \t]*\r?$", cfg)
        require(len(versions) == 1, "MALFORMED_METADATA")
        python = versions[0]
    if kind == "conda":
        meta = root / "conda-meta"
        count = 0
        for file in entries(meta):
            if file.endswith(".json"):
                item = decode(take(meta / file), "MALFORMED_METADATA")
                add(item["name"], item["version"])
                count += 1
        require(count, "MALFORMED_METADATA")
        python = packages.get("python")
    seen: set[str] = set()
    for folder in entries(site):
        if folder.endswith(".dist-info"):
            data = take(site / folder / "METADATA")
            header = BytesParser().parsebytes(data, headersonly=True)
            require(
                not header.defects
                and len(header.get_all("Name", [])) == 1
                and len(header.get_all("Version", [])) == 1,
                "MALFORMED_METADATA",
            )
            name = header["Name"]
            add(name, header["Version"])
            norm = name.lower().replace("-", "_")
            require(norm not in seen, "PACKAGE_CONFLICT")
            seen.add(norm)
    return packages, python, digest(hashes)


def paths(env: Record, prefix: Path | None) -> tuple[Path, Path, Path]:
    if prefix is None:
        root = Path(env["root"])
        return root, root / env["python"], root / env["site"]
    if os.name == "nt":
        return prefix, prefix / "Scripts/python.exe", prefix / "Lib/site-packages"
    return (
        prefix,
        prefix / "bin/python",
        prefix / f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages",
    )


def current(d: Record, prefix: Path | None) -> Record:
    env = d["environment"]
    root, exe, site = paths(env, prefix)
    tree(root)
    tree(exe.parent)
    authorized = exe
    if "python_target" in env:
        # Only a direct link to a second explicitly approved regular file.
        authorized = Path(env["python_target"])
        require(exe.is_symlink() and os.readlink(exe) == str(authorized), "UNSAFE_PATH")
    exe_hash = hash_bytes(stable(authorized, 128 * 1024**2))
    kind = env["kind"] if prefix is None else "venv"
    try:
        packages, python, meta = metadata(site, root, kind)
    except (KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise Problem("MALFORMED_METADATA") from exc
    except Problem as exc:
        if exc.code == "INVALID_DECLARATION":
            raise Problem("MALFORMED_METADATA") from exc
        raise
    markers: Record = {}
    for name in d["imports"]:
        module = site / (name + ".py")
        package = site / name / "__init__.py"
        if os.path.lexists(module):
            require(not os.path.lexists(site / name), "AMBIGUOUS_IMPORT")
            markers[name] = hash_bytes(stable(module, 4194304))
        elif os.path.lexists(site / name):
            markers[name] = hash_bytes(stable(package, 4194304))
        else:
            markers[name] = None
    gpu: Record = dict.fromkeys(CUDA)
    gpu["torch"] = packages.get("torch")
    if gpu["torch"] and "+cu" in gpu["torch"]:
        gpu["torch_cuda"] = gpu["torch"].partition("+cu")[2] or None
    runtimes = [
        v
        for k, v in packages.items()
        if k.startswith("nvidia_cuda_runtime_cu")
        or k in ("cudatoolkit", "cuda_runtime", "cuda_cudart")
    ]
    if len(set(runtimes)) == 1:
        gpu["cuda_runtime"] = runtimes[0]
    st = root.stat()
    return dict(
        kind=kind,
        source="local",
        python=python,
        packages=packages,
        metadata_digest=meta,
        executable_sha256=exe_hash,
        imports=markers,
        cuda=gpu,
        root_identity=digest([st.st_dev, st.st_ino]),
        platform=local_identity(),
        runtime="unverified",
    )


def diagnostics(d: Record, obs: Record) -> list[Record]:
    issues: list[Record] = []
    if obs.get("python") and d["target"]["python"] != obs["python"]:
        partial = d["target"]["python"].startswith(obs["python"] + ".")
        issues.append(dict(code="PYTHON_UNVERIFIED" if partial else "PYTHON_MISMATCH"))
    for name, version in d["packages"].items():
        value = obs["packages"].get(name.replace("-", "_"))
        if value != version:
            issues.append(
                dict(code="PACKAGE_VERSION" if value else "PACKAGE_UNVERIFIED", package=name)
            )
    for name in d["imports"]:
        if not obs.get("imports", {}).get(name):
            issues.append(dict(code="IMPORT_UNVERIFIED", module=name))
    if d["accelerator"] == "cuda":
        for key in CUDA:
            value = obs["cuda"].get(key)
            if value is None:
                issues.append(dict(code="CUDA_UNKNOWN", field=key))
            elif key in d["cuda"] and value != d["cuda"][key]:
                issues.append(dict(code="CUDA_MISMATCH", field=key))
        issues.append(dict(code="GPU_UNVERIFIED"))
    return issues
