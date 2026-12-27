"""Prepare a private two-file classification-head validation. Never import the selected tree."""

from __future__ import annotations

import ast
import os
from pathlib import Path

from ..inventory import token
from ..private import Problem, Record, digest, encode, local_file, require
from ..snapshot import policy
from . import configuration, head_probe, selection, survey, workspace
from . import protocol as wire
from .exposure import Catalog


def interface(raw: bytes) -> None:
    """Check shape only. Static analysis cannot establish that external Python is safe."""
    try:
        tree = ast.parse(raw, filename="project_head.py")
    except (ValueError, SyntaxError, RecursionError) as exc:
        raise Problem("HEAD_SIGNATURE", 3) from exc
    heads = [
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "SuperbBaseModel"
    ]
    require(len(heads) == 1, "HEAD_SIGNATURE", 3)
    methods = {n.name: n.args for n in heads[0].body if isinstance(n, ast.FunctionDef)}
    init = methods.get("__init__")
    require(
        init
        and {"input_size", "output_size", "hidden_size"}
        <= {p.arg for p in init.args + init.kwonlyargs}
        and "forward" in methods,
        "HEAD_SIGNATURE",
        3,
    )


def prepare(
    home: Path,
    project: str,
    directory: Path,
    file: str,
    destination: Path,
    host: str,
    environment: str,
    *,
    gpu: bool = False,
    confirm: str | None = None,
) -> Record:
    root = local_file(directory).absolute()
    dest = local_file(destination).absolute()
    policy.names([file])
    require(file.endswith(".py") and type(gpu) is bool, "HEAD_SIGNATURE", 3)
    catalog = Catalog(home)
    require(catalog.clean(token(project)) and catalog.clean(file), "PRIVATE_NAME", 3)
    require(
        not os.path.lexists(home / "research" / "projects" / (project + ".json")),
        "PROJECT_EXISTS",
        3,
    )
    profile = workspace.stored(home, "hosts", token(host))
    survey.validate(profile["target"], extended=True)
    require(token(environment) in profile["target"]["environments"], "UNKNOWN_ENVIRONMENT", 3)
    require(".." not in dest.parts and dest.name and str(dest).isprintable(), "INVALID_ROOT", 3)
    policy.tree(dest.parent)
    require(not os.path.lexists(dest), "DESTINATION_EXISTS", 3)
    for p in (root, home):
        require(not dest.resolve().is_relative_to(p.resolve()), "INVALID_ROOT", 3)
    for p in [*workspace.protected_files(home), Path.home() / ".ssh"]:
        parent = p.parent if p.is_file() else p
        require(not dest.resolve().is_relative_to(parent.resolve()), "PROTECTED_FILE", 3)
    source, module = workspace.select(home, dict(root=str(root), files=[file]), [file])
    require(len(module) <= 262144, "FILE_LIMIT", 3)
    interface(module)
    entry = Path(head_probe.__file__).read_text(encoding="utf-8").encode()
    files = {"check_head.py": entry, "project_head.py": module}
    for raw in files.values():
        policy.clean(raw)
    manifest = dict(
        version=3,
        bytes=sum(map(len, files.values())),
        files=[dict(path=k, bytes=len(v), sha256=policy.hash_bytes(v)) for k, v in files.items()],
    )
    stamp = wire.manifest(manifest)
    settings = workspace.defaults(project, list(files), "check_head.py", [host])
    settings.update(
        group="head-check",
        environment=environment,
        imports=["numpy", "torch"],
        argv=["--device", "cuda" if gpu else "cpu"],
        gpu_count=int(gpu),
        min_free_mib=4096 if gpu else 0,
        cpu=1,
        memory_mib=4096,
        seconds=120,
        outputs=["metrics.json"],
        checkpoints=["head.pt"],
    )
    workspace.job(settings, manifest)
    registration = selection.render(project, dest, list(files))
    config = configuration.render("run", {k: v for k, v in settings.items() if v is not None})
    approval = wire.h(
        "head-check",
        dict(
            home=str(home.absolute()),
            origin=source,
            stamp=stamp,
            project=policy.hash_bytes(registration),
            config=policy.hash_bytes(config),
            binding=digest(profile),
        ),
    )
    result: Record = dict(
        confirm=approval,
        project=project,
        files=2,
        bytes=manifest["bytes"],
        module_sha256=policy.hash_bytes(module),
        entry_sha256=policy.hash_bytes(entry),
        snapshot=stamp,
        git=bool(source["head"]),
        device=settings["argv"][-1],
        validation="synthetic-head-v1",
        seconds=settings["seconds"],
        prepared=False,
        registered=False,
        submitted=False,
    )
    if confirm is None:
        return result
    require(confirm == approval, "REVIEW_REQUIRED", 3)
    folder = policy.folder(home.absolute(), "research", "preparations") / approval
    require(not os.path.lexists(folder), "DESTINATION_EXISTS", 3)
    dest.mkdir(mode=0o700)
    workspace.source_root(home, dest)
    folder.mkdir(mode=0o700)
    for name, data in files.items():
        policy.publish(dest / name, data)
    copied, _ = workspace.select(home, dict(root=str(dest), files=list(files)), list(files))
    require(copied["snapshot"] == stamp, "INPUT_CHANGED", 5)
    for name, data in (
        ("project.local.toml", registration),
        ("run.local.toml", config),
        ("origin.json", encode(dict(source=source, manifest=manifest, confirm=approval))),
    ):
        policy.publish(folder / name, data)
        require(policy.stable(folder / name, len(data)) == data, "OUTPUT_CHANGED", 5)
    return dict(result, prepared=True, records=folder.relative_to(home.absolute()).as_posix())
