"""Create private, editable TOML from one existing association or experiment."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

from ..execution import codec, ledger
from ..inventory import token
from ..private import Record, require
from ..snapshot import policy
from . import access, offline, records, survey, workspace
from . import protocol as wire

GROUPS = ("resources", "aliases", "catalog", "environments")


def revision(home: Path, kind: str, name: str, current: Record) -> str:
    return wire.h("config-base", [str(home.absolute()), ledger.actor(), kind, name, current])


def difference(old: Record, new: Record) -> Record:
    return dict(
        added=len(new.keys() - old.keys()),
        removed=len(old.keys() - new.keys()),
        changed=sum(old[k] != new[k] for k in new.keys() & old.keys()),
    )


def changes(current: Record, data: Record, host: bool) -> Record:
    if host:
        return {name: difference(current["target"][name], data[name]) for name in GROUPS}
    return dict(
        files=difference(dict.fromkeys(current["files"]), dict.fromkeys(data["files"])),
        root=Path(current["root"]) != Path(data["root"]).absolute(),
    )


def checked_counts(data: Record | None, host: bool, *, extended: bool = False) -> Record | None:
    if data is None:
        return None
    codec.fields(data, " ".join(GROUPS) if host else "files root")
    if not host:
        require(type(data["root"]) is bool, "REGISTRATION_CHANGED", 3)
    for group in GROUPS if host else ("files",):
        counts = data[group]
        codec.fields(counts, "added removed changed")
        for n in counts.values():
            codec.integer(n, 0, survey.capacity(group, extended=extended) if host else 256)
    return data


def quoted(value: object) -> str:
    require(isinstance(value, str) and value.isprintable(), "INVALID_REQUEST")
    return json.dumps(value, ensure_ascii=False)


def field(value: object) -> str:
    if isinstance(value, list):
        if not value:
            return "[]"
        return "[\n" + "".join("  " + field(v) + ",\n" for v in value) + "]"
    if type(value) in (int, bool):
        return json.dumps(value)
    if isinstance(value, dict):
        codec.fields(value, "kind name")
        return "{ kind = " + quoted(value["kind"]) + ", name = " + quoted(value["name"]) + " }"
    return quoted(value)


def render(kind: str, data: Record) -> bytes:
    lines = ["# Private LabMoor configuration. Keep this file under the original controller."]
    if kind == "run":
        lines += [
            "# Settings only. A new plan normally reads current working files.",
            "# Use --source-run with the original terminal Run to request its frozen files.",
        ]
    else:
        lines.append("# Keep labmoor_base to detect changes made since this copy was created.")
    for key, value in data.items():
        if kind == "host" and key in GROUPS:
            continue
        lines.append(f"{key} = {field(value)}")
    if kind == "host":
        for group in GROUPS:
            lines += ["", f"[{group}]"]
            for key, value in sorted(data[group].items()):
                if group == "environments":
                    lines += ["", f"[environments.{quoted(key)}]"]
                    lines.extend(
                        f"{k} = {field(value[k])}" for k in ("prefix", "python", "cooperative")
                    )
                else:
                    lines.append(f"{quoted(key)} = {quoted(value)}")
    content = "\n".join(lines) + "\n"
    require(len(content.encode()) <= 65536, "FILE_LIMIT", 3)
    require(tomllib.loads(content) == data, "INVALID_REQUEST", 3)
    return content.encode()


def copy(home: Path, *, host: str | None, project: str | None, run: str | None) -> Record:
    require(sum(v is not None for v in (host, project, run)) == 1, "INVALID_REQUEST", 3)
    home = home.absolute()
    with access.writer(home):
        if host is not None:
            kind = "host"
            current = workspace.host_profile(home, token(host))
            stamp = revision(home, "hosts", host, current)
            data = dict(labmoor_base=stamp, **current["target"])
        elif project is not None:
            kind = "project"
            current = workspace.stored(home, "projects", token(project))
            codec.fields(current, "root files")
            wire.paths(current["files"])
            stamp = revision(home, "projects", project, current)
            data = dict(labmoor_base=stamp, project=project, **current)
        else:
            assert run is not None
            kind = "run"
            codec.uuid(run)
            with offline.view(home) as db:
                plan, _ = records.load(db, run)
            settings = plan["settings"]
            spec = plan["contract"]["inputs"]
            require(
                workspace.job(settings, spec["manifest"], archived=True) == spec,
                "LEDGER_CONFLICT",
                5,
            )
            data = {
                key: settings[key]
                for key in (*workspace.defaults("", [], "", []), *workspace.CONTEXT)
                if settings.get(key) is not None
            }
        raw = render(kind, data)
        folder = policy.folder(home, "research", "configs")
        dest = folder / (codec.identifier() + ".local.toml")
        require(not os.path.lexists(dest), "DESTINATION_EXISTS", 3)
        policy.publish(dest, raw)
        require(policy.stable(dest, 65536) == raw, "OUTPUT_CHANGED", 5)
        return dict(
            kind=kind, file=dest.relative_to(home).as_posix(), sha256=policy.hash_bytes(raw)
        )
