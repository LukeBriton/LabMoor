"""Strict, host-scoped environment and logical resource declarations."""

import re
import sys
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

from ..private import Problem, Record, digest, local_file, require
from ..snapshot.policy import RESERVED, stable

NAME = r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}"
VERSION = r"[0-9][A-Za-z0-9.+_-]{0,63}"
SHA = r"[0-9a-f]{64}"
MODULE = r"[a-z][a-z0-9_]{0,47}"
MAX_WHEEL = 4 * 1024**2
MAX_TOTAL = 16 * 1024**2
MAX_RESOURCE = 64 * 1024**2
CUDA = ("driver_cuda", "toolkit", "cuda_runtime", "torch", "torch_cuda")


def match(value: Any, pattern: str = NAME) -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise Problem("INVALID_DECLARATION")
    return value


def fields(data: Any, keys: str, optional: str = "") -> None:
    require(
        isinstance(data, dict)
        and set(keys.split()) <= set(data) <= set((keys + " " + optional).split()),
        "INVALID_DECLARATION",
    )


def absolute(value: str) -> Path:
    require(
        isinstance(value, str)
        and value.isprintable()
        and len(value) <= 512
        and not value.startswith(("\\", "//")),
        "UNSAFE_PATH",
    )
    path = local_file(Path(value))
    require(
        path.is_absolute() and ".." not in path.parts and "\\" not in path.as_posix(), "UNSAFE_PATH"
    )
    for part in path.parts[1:]:
        component(part)
    return path


def component(part: str) -> None:
    require(
        part not in (".", "..", "")
        and part.isprintable()
        and not part.endswith((" ", "."))
        and not RESERVED.fullmatch(part.split(".")[0])
        and not any(c in part for c in ':\\*?"<>|'),
        "UNSAFE_PATH",
    )


def relative(value: str) -> str:
    require(
        isinstance(value, str) and 0 < len(value) <= 240 and len(value.split("/")) <= 12,
        "UNSAFE_PATH",
    )
    for part in value.split("/"):
        component(part)
    return value


def package_key(name: str) -> str:
    """One comparison key for distribution names, never for import/file paths."""
    value = match(name, r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}")
    return re.sub(r"[-_.]+", "_", value.lower())


def module(name: str) -> str:
    match(name, MODULE)
    component(name)
    require(
        name not in sys.stdlib_module_names and name not in ("sitecustomize", "usercustomize"),
        "UNSAFE_MODULE",
    )
    return name


def wheel(w: Record) -> None:
    fields(w, "name version file bytes sha256 origin")
    module(w["name"])
    match(w["version"], r"[0-9]+(?:\.[0-9]+){0,3}")
    require(
        len(w["version"]) <= 32 and type(w["bytes"]) is int and 0 < w["bytes"] <= MAX_WHEEL,
        "ARTIFACT_LIMIT",
    )
    match(w["sha256"], SHA)
    match(w["origin"])
    component(match(w["file"], r"[A-Za-z0-9_.+-]{1,160}"))
    require(w["file"].endswith(".whl"), "SOURCE_BUILD_DENIED")


def declaration(d: Record) -> None:
    fields(
        d,
        "version host project source_sha256 entry test_version imports accelerator target "
        "environment packages",
        "wheels resources mappings cuda argv_sha256",
    )
    require(type(d["version"]) is int and d["version"] == 1, "INVALID_DECLARATION")
    for key in ("host", "project", "test_version"):
        match(d[key])
    match(d["source_sha256"], SHA)
    match(d.setdefault("argv_sha256", digest([])), SHA)
    relative(d["entry"])
    imports = d["imports"]
    require(
        isinstance(imports, list)
        and len(imports) <= 8
        and len({module(x) for x in imports}) == len(imports),
        "INVALID_IMPORTS",
    )
    require(d["accelerator"] in ("cpu", "cuda"), "INVALID_DECLARATION")
    fields(d["target"], "python abi platform")
    match(d["target"]["python"], r"3\.[0-9]{1,2}\.[0-9]{1,3}")
    for key in ("abi", "platform"):
        match(d["target"][key], r"[\w.-]{1,96}")
    cuda = d.setdefault("cuda", {})
    fields(cuda, "", " ".join(CUDA))
    for value in cuda.values():
        match(value, VERSION)
    require(not cuda or d["accelerator"] == "cuda", "INVALID_DECLARATION")
    packages = d["packages"]
    require(isinstance(packages, dict) and len(packages) <= 32, "INVALID_DECLARATION")
    for key, value in packages.items():
        match(key, r"[a-z0-9_][a-z0-9_.-]{0,63}")
        match(value, VERSION)
    require(len({package_key(k) for k in packages}) == len(packages), "PACKAGE_CONFLICT")
    for group in ("wheels", "resources", "mappings"):
        items = d.setdefault(group, [])
        require(isinstance(items, list) and len(items) <= 32, "INVALID_DECLARATION")
    env = d["environment"]
    require(isinstance(env, dict) and isinstance(env.get("kind"), str), "INVALID_DECLARATION")
    kind = env["kind"]
    if kind == "managed":
        require(imports, "INVALID_IMPORTS")
        fields(env, "id kind wheelhouse")
        absolute(env["wheelhouse"])
        seen = set()
        for w in d["wheels"]:
            wheel(w)
            require(
                w["name"] not in seen and packages.get(w["name"]) == w["version"], "LOCK_CONFLICT"
            )
            seen.add(w["name"])
        require(sum(w["bytes"] for w in d["wheels"]) <= MAX_TOTAL, "ARTIFACT_LIMIT")
        require(set(imports) <= set(packages), "UNDECLARED_IMPORT")
    elif kind == "cached":
        fields(env, "id kind root")
        relative(env["root"])
    else:
        fields(env, "id kind root python site", "python_target")
        require(kind in ("system", "venv", "conda"), "INVALID_DECLARATION")
        absolute(env["root"])
        relative(env["site"])
        match(PurePosixPath(relative(env["python"])).name, r"python(?:3(?:\.\d+)?)?(?:\.exe)?")
        if "python_target" in env:
            require(sys.platform == "linux" and kind == "venv", "UNSAFE_PATH")
            match(absolute(env["python_target"]).name, r"python3(?:\.\d+)?")
    match(env["id"])
    require((d["host"] == "local") == (kind != "cached"), "HOST_MISMATCH")
    require(kind == "managed" or not d["wheels"], "INVALID_DECLARATION")
    for group in ("resources", "mappings"):
        for row in d[group]:
            fields(
                row, "id kind version" + (" host root path" if group == "mappings" else " sha256")
            )
            match(row["id"])
            match(row["version"], r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
            require(row["kind"] in ("dataset", "model"), "INVALID_DECLARATION")
            if group == "resources":
                match(row["sha256"], SHA)
            else:
                match(row["host"])
                if row["host"] == "local":
                    absolute(row["root"])
                else:
                    # Check foreign drive/POSIX syntax without resolving it on the controller.
                    value = row["root"]
                    require(isinstance(value, str), "UNSAFE_PATH")
                    if re.match(r"^[a-zA-Z]:[\\/]", value):
                        relative(value[3:].replace("\\", "/"))
                    else:
                        require(value.startswith("/"), "UNSAFE_PATH")
                        relative(value[1:])
                relative(row["path"])
    keys = [(x["id"], x["kind"]) for x in d["resources"]]
    require(len(keys) == len(set(keys)), "RESOURCE_CONFLICT")


def load(path: Path) -> Record:
    try:
        file = absolute(str(local_file(path).absolute()))
        d = tomllib.loads(stable(file, 65536).decode("utf-8-sig"))
        declaration(d)
        return d
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise Problem("INVALID_DECLARATION") from exc


def independent(home: Path, d: Record) -> None:
    """Private writes must never target an input or cache tree."""
    store = absolute(str(local_file(home).absolute())) / "environments"
    env = d["environment"]
    roots = [r["root"] for r in d["mappings"] if r["host"] == "local"]
    if env["kind"] != "cached":
        roots.append(env.get("root") or env["wheelhouse"])
    for value in roots:
        path = absolute(value)
        require(
            not store.is_relative_to(path) and not path.is_relative_to(store), "OVERLAPPING_ROOTS"
        )
    if "python_target" in env:
        require(not absolute(env["python_target"]).is_relative_to(store), "OVERLAPPING_ROOTS")


def declaration_id(d: Record) -> str:
    return digest(
        [
            "environment-v1",
            {
                k: d[k]
                for k in (
                    "project",
                    "source_sha256",
                    "argv_sha256",
                    "entry",
                    "test_version",
                    "imports",
                    "accelerator",
                    "packages",
                    "resources",
                    "cuda",
                )
            },
        ]
    )
