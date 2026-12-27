"""Private host associations, reviewed project lists and exact source snapshots."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..execution import codec, controller, ledger
from ..inventory import inventory, local_path, token
from ..private import Problem, Record, decode, digest, local_file, require, write
from ..snapshot import policy, source
from . import access, deployment, survey
from . import protocol as wire

REFERENCE_LIMIT = 8


def directory(home: Path, kind: str) -> Path:
    require(kind in ("hosts", "projects", "snapshots", "results"), "INVALID_SCOPE")
    return policy.folder(home.absolute(), "research", kind)


def stored(home: Path, kind: str, name: str) -> Record:
    require(kind in ("hosts", "projects", "snapshots", "results"), "INVALID_SCOPE")
    path = home.absolute() / "research" / kind / (token(name) + ".json")
    try:
        policy.tree(path.parent)
    except FileNotFoundError as exc:
        raise Problem("ASSOCIATION_MISSING", 3) from exc
    require(path.exists(), "ASSOCIATION_MISSING", 3)
    row = decode(policy.stable(path, 262144))
    codec.fields(row, "operator name digest data")
    require(
        row["operator"] == ledger.actor()
        and row["name"] == name
        and row["digest"] == digest(row["data"]),
        "ASSOCIATION_CHANGED",
        3,
    )
    return dict(row["data"])


def save(home: Path, kind: str, name: str, body: Record) -> str:
    ident = token(name)
    path = directory(home, kind) / (ident + ".json")
    if os.path.lexists(path):
        stored(home, kind, name)
    fingerprint = digest(body)
    row = dict(operator=ledger.actor(), name=name, digest=fingerprint, data=body)
    with access.transaction(home) as db:
        ledger.audit(db, ident, "research-" + kind, fingerprint)
        write(path, row)
    return fingerprint


def associate(home: Path, name: str, target: Record, *, install: str | None = None) -> str:
    host = controller.target(home, name)
    binding = access.endpoint(home, host)
    from .. import operator_limits

    survey.validate(target, extended=True)
    operator_limits.check_directories(home, target)
    if install is not None:
        with access.transaction(home) as db:
            candidate = deployment.load(db, install)
        require(
            candidate["state"] == "VERIFIED"
            and candidate["host"] == name
            and candidate["binding"] == binding
            and candidate["target"]["root"] == target["root"],
            "DEPLOYMENT_CHANGED",
            3,
        )
    return save(home, "hosts", name, dict(target=target, binding=binding, install=install))


def host_profile(home: Path, name: str) -> Record:
    profile = stored(home, "hosts", name)
    codec.fields(profile, "target binding install")
    survey.validate(profile["target"], extended=True)
    require(
        profile["binding"] == access.endpoint(home, controller.target(home, name)),
        "IDENTITY_INVALIDATED",
        3,
    )
    return profile


def projects(home: Path) -> dict[str, Record]:
    root = home.absolute() / "research" / "projects"
    try:
        policy.tree(root)
    except FileNotFoundError:
        return {}
    return {p.stem: stored(home, "projects", p.stem) for p in sorted(root.glob("*.json"))}


def register(home: Path, name: str, root: Path, files: list[str]) -> Record:
    """Local operator registration is the only path from an absolute directory to the UI."""
    token(name)
    root = local_file(root).absolute()
    record = dict(root=str(root), files=sorted(files))
    info, _ = select(home, record, files)
    save(home, "projects", name, record)
    return dict(
        project=name, snapshot=info["snapshot"], files=len(files), bytes=info["manifest"]["bytes"]
    )


def source_root(home: Path, root: Path) -> list[Path]:
    local_file(root)
    require(
        root.is_absolute() and ".." not in root.parts and root.parent != root, "INVALID_ROOT", 3
    )
    policy.tree(root)
    store = home.absolute()
    policy.tree(store)
    require(
        not root.resolve().is_relative_to(store.resolve())
        and not store.resolve().is_relative_to(root.resolve()),
        "INVALID_ROOT",
        3,
    )
    return protected_files(home)


def protected_files(home: Path) -> list[Path]:
    from . import route_registry

    return route_registry.protected(home) + [
        local_path(value) for h in inventory(home) for value in (h.identity_file, h.known_hosts)
    ]


def source_stat(path: Path, protected: list[Path]) -> os.stat_result:
    policy.tree(path.parent)
    info = policy.plain(path)
    require(
        not any(item.exists() and path.samefile(item) for item in protected), "PROTECTED_FILE", 3
    )
    return info


def source_index(root: Path, selected: list[str]) -> tuple[str | None, dict[str, str]]:
    head = None
    index: dict[str, str] = {}
    if os.path.lexists(root / ".git"):
        policy.plain(root / ".git", directory=True)
        head = source.git(root, "rev-parse", "--verify", "--quiet", "HEAD").strip().decode("ascii")
        require(not head or re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", head), "GIT_METADATA")
        for i in range(0, len(selected), 16):
            batch = selected[i : i + 16]
            raw = source.git(root, "ls-files", "--stage", "-z", "--", *batch)
            for item in raw.split(b"\0")[:-1]:
                meta, name = item.decode().split("\t", 1)
                mode, oid, stage = meta.split()
                require(
                    stage == "0" and mode in ("100644", "100755") and name in batch, "GIT_SELECTION"
                )
                index[name] = oid
            others = source.git(
                root, "ls-files", "-z", "--others", "--exclude-standard", "--", *batch
            )
            require(
                set(batch) == (set(batch) & set(index)) | set(others.decode().split("\0")[:-1]),
                "IGNORED_OR_MISSING",
                3,
            )
    return head or None, index


def select(home: Path, project: Record, files: list[str]) -> tuple[Record, bytes]:
    wire.paths(files)
    require(set(files) <= set(project["files"]), "FILE_NOT_REGISTERED", 3)
    root = local_file(Path(project["root"]))
    protected = source_root(home, root)
    selected = sorted(files)
    head, index = source_index(root, selected)
    data = bytearray()
    rows = []
    for name in selected:
        path = root / name
        source_stat(path, protected)
        chunk = policy.stable(path, wire.PER_FILE)
        policy.clean(chunk)
        require(len(data) + len(chunk) <= wire.SOURCE, "SOURCE_LIMIT")
        rows.append(dict(path=name, bytes=len(chunk), sha256=policy.hash_bytes(chunk)))
        data.extend(chunk)
    manifest = dict(version=3, files=rows, bytes=len(data))
    return dict(
        snapshot=wire.manifest(manifest),
        manifest=manifest,
        origin=digest(dict(project=project, head=head, index=index)),
        head=head or None,
    ), bytes(data)


def frozen(home: Path, inputs: Record) -> bytes:
    manifest = inputs["manifest"]
    key = wire.manifest(manifest)
    raw = policy.stable(directory(home, "snapshots") / key, wire.SOURCE)
    wire.unpack(manifest, raw)
    return raw


def freeze(home: Path, inputs: Record, raw: bytes) -> None:
    manifest = inputs["manifest"]
    wire.unpack(manifest, raw)
    policy.publish(directory(home, "snapshots") / wire.manifest(manifest), raw)
    require(frozen(home, inputs) == raw, "INPUT_CHANGED", 5)


def defaults(project: str, files: list[str], entry: str, hosts: list[str]) -> Record:
    return dict(
        project=project,
        files=files,
        entry=entry,
        argv=[],
        group=project,
        hosts=hosts,
        environment=None,
        imports=[],
        libraries=False,
        references=[],
        preferred_host=None,
        gpu_count=0,
        gpu_uuid=None,
        min_free_mib=0,
        cpu=1,
        memory_mib=1024,
        seconds=0,
        log_bytes=4194304,
        artifact_bytes=1048576,
        outputs=[],
        checkpoints=[],
    )


# Keep the original field set and digest for older plans and for jobs without notes.
CONTEXT = {"description": 240, "dataset_label": 96}


def settings_keys(data: Record) -> bool:
    return type(data) is dict and set(data).difference(CONTEXT) == set(defaults("", [], "", []))


def author_fields(spec: Record) -> None:
    for key, size in CONTEXT.items():
        value = spec.get(key, "")
        require(
            type(value) is str
            and value == value.strip()
            and value.isprintable()
            and len(value) <= size
            and not any(c in value for c in ("<", ">", "/", "\\")),
            "INVALID_DESCRIPTION",
        )


def job(
    spec: Record, manifest: Record, *, home: Path | None = None, archived: bool = False
) -> Record:
    require(settings_keys(spec), "INVALID_REQUEST")
    author_fields(spec)
    for key in ("project", "group"):
        token(spec[key])
    hosts = spec["hosts"]
    require(
        type(hosts) is list
        and 1 <= len(hosts) <= 32
        and len({token(x).lower() for x in hosts}) == len(hosts),
        "INVALID_HOSTS",
    )
    protected = spec["preferred_host"]
    require(protected is None or protected in hosts, "INVALID_HOSTS")
    codec.integer(spec["gpu_count"], 0, wire.GPU_MAX)
    codec.integer(spec["min_free_mib"], 0, 2**32)
    env = spec["environment"]
    require(
        type(spec["libraries"]) is bool and (env is not None or not spec["libraries"]),
        "INVALID_ENVIRONMENT",
    )
    if env is not None:
        token(env)
    else:
        require(not spec["imports"] and not spec["gpu_count"], "ENVIRONMENT_REQUIRED", 3)
    if spec["gpu_count"]:
        require(spec["min_free_mib"] > 0, "VRAM_REQUIRED")
        key = spec["gpu_uuid"]
        if key is not None:
            if spec["gpu_count"] == 1:
                wire.text(key, wire.GPU)
            else:
                require(type(key) is list and len(key) == spec["gpu_count"], "INVALID_DEVICE")
                for item in key:
                    wire.text(item, wire.GPU)
                require(len(set(key)) == len(key), "INVALID_DEVICE")
    else:
        require(spec["gpu_uuid"] is None and not spec["min_free_mib"], "INVALID_DEVICE")
    require(
        type(spec["references"]) is list
        and len(spec["references"])
        <= (wire.REFERENCE_MAX if archived or home is not None else REFERENCE_LIMIT),
        "INVALID_RESOURCES",
    )
    for item in spec["references"]:
        codec.fields(item, "kind name")
        require(item["kind"] in ("dataset", "model"), "INVALID_RESOURCE")
        wire.text(item["name"], wire.SHORT)
    require(
        sorted(spec["files"]) == [file["path"] for file in manifest["files"]], "INPUT_CHANGED", 3
    )
    result = {
        k: spec[k]
        for k in (
            "entry",
            "argv",
            "imports",
            "outputs",
            "checkpoints",
            "cpu",
            "memory_mib",
            "seconds",
            "log_bytes",
            "artifact_bytes",
        )
    }
    result["manifest"] = manifest
    wire.inputs(result)
    if home is not None:
        from .. import operator_limits

        operator_limits.check_job(home, spec)
    return result


def from_toml(home: Path, path: Path) -> Record:
    import tomllib

    path = local_file(path).absolute()
    policy.tree(path.parent)
    policy.plain(path)
    for protected in protected_files(home):
        require(not protected.exists() or not path.samefile(protected), "PROTECTED_FILE", 3)
    try:
        return tomllib.loads(policy.stable(path, 65536).decode("utf-8-sig"))
    except (ValueError, RecursionError, TypeError) as exc:
        raise Problem("INVALID_REQUEST") from exc
