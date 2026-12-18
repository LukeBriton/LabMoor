"""Compare physical directory chains to explicit controller-side path approvals."""

from __future__ import annotations

import re
import stat

from ..execution import codec
from ..private import Problem, Record, digest, require
from . import physical


def path(value: str) -> str:
    try:
        physical.split(value)
    except physical.Refused as exc:
        raise Problem(exc.code, 3) from exc
    return value


def within(name: str, parent: str) -> bool:
    return name == parent or name.startswith(parent + "/")


def resolve(name: str, aliases: dict[str, str], root: str | None) -> tuple[str, dict[str, str]]:
    """Follow only pins and recompute the next lexical path before any SSH call."""
    current = path(name)
    used: dict[str, str] = {}
    while True:
        require(root is None or within(current, root), "RESOURCE_OUTSIDE_ROOT", 3)
        parts = physical.split(current)
        for i in range(1, len(parts) + 1):
            alias = "/" + "/".join(parts[:i])
            if alias not in aliases:
                continue
            require(alias not in used and len(used) < 3, "ALIAS_CHANGED", 3)
            dest = path(aliases[alias])
            require(root is None or within(dest, root), "RESOURCE_OUTSIDE_ROOT", 3)
            used[alias] = dest
            current = path(dest + current[len(alias) :])
            break
        else:
            return current, used


def validate(target: Record) -> None:
    aliases = target["aliases"]
    root = target["root"]
    require(not any(within(root, alias) for alias in aliases), "ROOT_ALIAS", 3)
    used: dict[str, str] = {}
    for group in ("resources", "catalog", "environments"):
        for value in target[group].values():
            env = group == "environments"
            name = value["prefix"] if env else value
            resolved, links = resolve(
                name, aliases, None if env and not within(name, root) else root
            )
            require(group != "resources" or resolved != root, "RESOURCE_OUTSIDE_ROOT", 3)
            used.update(links)
    require(aliases == used, "UNUSED_ALIAS", 3)


def identity(row: object, kind: int) -> None:
    require(
        type(row) is list
        and len(row) == 5
        and all(type(n) is int and n >= 0 for n in row)
        and stat.S_IFMT(row[4]) == kind,
        "INVALID_OBSERVATION",
        5,
    )


def component(item: Record) -> None:
    codec.fields(item, "identity acl mount writable sticky")
    info = item["identity"]
    identity(info, stat.S_IFDIR)
    require(
        item["writable"] is bool(info[4] & 0o022)
        and item["sticky"] is bool(info[4] & stat.S_ISVTX),
        "INVALID_OBSERVATION",
        5,
    )
    codec.fields(item["acl"], "access default")
    for entry in item["acl"].values():
        if entry is not None:
            codec.sha(entry)
    mount = item["mount"]
    codec.fields(mount, "id fs source readonly noexec")
    if mount["fs"] == "wslfs" and mount["id"] is None:
        require(
            all(mount[k] is None for k in ("source", "readonly", "noexec")),
            "INVALID_OBSERVATION",
            5,
        )
    else:
        codec.integer(mount["id"], 1, 2**64 - 1)
        codec.sha(mount["source"])
        require(
            isinstance(mount["fs"], str)
            and 0 < len(mount["fs"]) <= 128
            and type(mount["readonly"]) is bool
            and type(mount["noexec"]) is bool,
            "INVALID_OBSERVATION",
            5,
        )


def directory(name: str, desc: Record, target: Record, *, environment: bool = False) -> Record:
    """Validate the chain including restarts at /, then return its direct physical chain."""
    codec.fields(desc, "physical chain aliases")
    root = target["root"]
    expected, links = resolve(
        name, target["aliases"], None if environment and not within(name, root) else root
    )
    chain = desc["chain"]
    require(
        expected == desc["physical"]
        and type(desc["aliases"]) is dict
        and links == desc["aliases"]
        and type(chain) is list
        and 2 <= len(chain) <= 100,
        "PATH_CHANGED",
        3,
    )
    component(chain[0])
    current = name
    last = 0
    for alias, dest in links.items():
        boundary = last + len(physical.split(alias))
        require(boundary < len(chain), "ALIAS_CHANGED", 3)
        for elem in chain[last + 1 : boundary]:
            component(elem)
        link = chain[boundary]
        codec.fields(link, "link target changed")
        identity(link["link"], stat.S_IFLNK)
        require(dest == link["target"] and type(link["changed"]) is int, "ALIAS_CHANGED", 3)
        current = dest + current[len(alias) :]
        # The reader appends a fresh component for / after every absolute symlink.
        last = boundary + 1
        require(last < len(chain) and chain[last] == chain[0], "PATH_CHANGED", 3)
    require(
        expected == current and len(chain) == last + 1 + len(physical.split(expected)),
        "PATH_CHANGED",
        3,
    )
    for elem in chain[last + 1 :]:
        component(elem)
    return dict(physical=expected, chain=[chain[0], *chain[last + 1 :]], aliases={})


def resource(target: Record, name: str, desc: Record, root: Record) -> Record:
    value = target["resources"][name]
    result = directory(value, desc, target)
    require(
        result["physical"].startswith(target["root"] + "/")
        and result["chain"][: len(root["chain"])] == root["chain"],
        "RESOURCE_CHANGED",
        3,
    )
    return result


def environment(target: Record, key: str, result: Record) -> None:
    codec.fields(result, "evidence fingerprint")
    observed = result["evidence"]
    codec.fields(
        observed,
        "prefix shared cooperative conda executable python binary lib version "
        "library_versions site packages core ignored_hooks torch",
    )
    pinned = target["environments"][key]
    prefix = directory(pinned["prefix"], observed["prefix"], target, environment=True)
    exe = observed["python"]
    codec.fields(exe, "name links file")
    version = observed["version"]
    binary = exe["name"]
    require(
        isinstance(version, str)
        and re.fullmatch(r"python3\.[0-9]{1,2}", version)
        and isinstance(binary, str)
        and binary in ("python", "python3", version)
        and observed["cooperative"] is pinned["cooperative"]
        and observed["executable"] == prefix["physical"] + "/bin/" + binary
        and observed["site"] == prefix["physical"] + "/lib/" + version + "/site-packages"
        and type(observed["core"]) is list
        and all(isinstance(k, str) for k in observed["core"])
        and type(observed["shared"]) is list
        and (observed["torch"] is None or type(observed["torch"]) is dict)
        and (observed["conda"] is None or type(observed["conda"]) is dict)
        and result["fingerprint"] == digest(observed),
        "ENVIRONMENT_CHANGED",
        3,
    )
    for k in ("binary", "lib", "packages"):
        codec.sha(observed[k])
    hooks = exe["links"]
    require(type(hooks) is list and len(hooks) <= 4, "INVALID_INTERPRETER", 3)
    current = pinned["python"]
    for hop in hooks:
        codec.fields(hop, "name target identity changed")
        identity(hop["identity"], stat.S_IFLNK)
        require(
            hop["name"] == current
            and isinstance(hop["target"], str)
            and re.fullmatch(r"python(?:3(?:\.[0-9]{1,2})?)?", hop["target"]),
            "INVALID_INTERPRETER",
            3,
        )
        current = hop["target"]
    require(current == binary, "INVALID_INTERPRETER", 3)


def storage(target: Record, name: str, result: Record) -> None:
    codec.fields(result, "path owner writable local free_bytes")
    direct = directory(name, result["path"], target)
    require(
        type(result["owner"]) is bool
        and type(result["writable"]) is bool
        and result["local"] is (direct["chain"][-1]["mount"]["fs"] in physical.LOCAL),
        "INVALID_OBSERVATION",
        5,
    )
    codec.integer(result["free_bytes"], 0, 2**74)
