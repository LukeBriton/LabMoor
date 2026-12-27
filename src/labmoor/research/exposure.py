"""Map local inventory to stable public references. Never serialize a private record whole."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from pathlib import Path, PurePosixPath

from ..execution import codec
from ..inventory import inventory, token
from ..private import Problem, Record, digest, require
from . import access, workspace

_UNSAFE = re.compile(
    r"(?i)(?:[\\@]|(?:^|[ =])(?:[a-z]:|[/~])|://|(?:\d+\.){3}\d+|"
    r"private[ _-]?key|password|api[_-]?key|secret|token|known_hosts|credential|bearer\s|"
    r"gh[pousr]_|sk-[\w-]{8,}|AKIA[A-Z0-9]{16})"
)


def ref(kind: str, identity: str) -> str:
    return digest([kind, identity.lower()])[:20]


def device(identity: str) -> Record:
    return dict(key=ref("device", identity), suffix=identity[-8:].lower())


def code(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[A-Z][A-Z_0-9]{1,80}", value):
        return value
    return "UNAVAILABLE"


def _fold(value: str) -> str:
    """Normalize for privacy checks only. Keep original names for paths and approvals."""
    return unicodedata.normalize("NFKC", value).casefold()


class Catalog:
    """Private inverse mapping is created afresh in the authenticated adapter."""

    def __init__(self, home: Path):
        self.home = home
        self.nodes = inventory(home)
        self.by_key = {ref("node", host.id): host.id for host in self.nodes}
        require(len(self.by_key) == len(self.nodes), "DUPLICATE_HOST")
        self.protected = {
            _fold(value)
            for host in self.nodes
            for value in (host.user, host.address, host.id, host.alias, host.name)
            if value
        }
        for host in self.nodes:
            try:
                profile = workspace.stored(home, "hosts", host.id)
                self.protect_target(profile["target"])
            except (Problem, OSError, KeyError, TypeError, AttributeError):
                continue

    def protect_target(self, target: Record) -> None:
        """Remote paths are POSIX even on a Windows controller."""
        root = PurePosixPath(target["root"])
        if root.name:
            self.protected.add(_fold(root.name))
        paths = [root, *(PurePosixPath(e["prefix"]) for e in target["environments"].values())]
        paths.extend(PurePosixPath(p) for p in target["aliases"].values())
        for path in paths:
            if len(path.parts) >= 3 and path.parts[:2] == ("/", "home"):
                self.protected.add(_fold(path.parts[2]))

    @property
    def blocked(self) -> set[str]:
        return {v for v in self.protected if len(v) >= 3 or re.fullmatch(r"[a-z]\d+", v)}

    def clean(self, name: object) -> bool:
        if not isinstance(name, str) or not name.isprintable():
            return False
        lowered = _fold(name)
        if _UNSAFE.search(lowered):
            return False
        return not any(
            ident in lowered
            if len(ident) >= 3
            else re.search(r"(?<![a-z0-9])" + re.escape(ident) + r"(?![a-z0-9])", lowered)
            for ident in self.protected
        )

    def title(self, value: str) -> str:
        return value if self.clean(value) else "[private]"

    def host(self, key: str) -> str:
        require(isinstance(key, str) and key in self.by_key, "UNKNOWN_HOST")
        return self.by_key[key]

    def placement(self, selected: Record | None) -> Record | None:
        if not selected:
            return None
        return dict(
            host=ref("node", selected["host"]),
            devices=[device(value) for value in selected["devices"]],
        )

    def projects(self) -> list[Record]:
        result = []
        for name, data in workspace.projects(self.home).items():
            if not self.clean(name) or not all(self.clean(path) for path in data["files"]):
                continue
            result.append(dict(name=name, files=data["files"], key=digest(data)))
        return result

    def settings(self, data: Record) -> Record | None:
        if not workspace.settings_keys(data):
            return None
        names = [
            data["project"],
            data["group"],
            *(data.get(key, "") for key in workspace.CONTEXT),
            data["entry"],
            data["environment"] or "",
            *data["files"],
            *data["argv"],
            *data["outputs"],
            *data["checkpoints"],
            *data["imports"],
            *(r["name"] for r in data["references"]),
        ]
        if not all(self.clean(n) for n in names):
            return None
        preferred = data["preferred_host"]
        gpu = data["gpu_uuid"]
        return dict(
            data,
            hosts=[ref("node", name) for name in data["hosts"]],
            preferred_host=ref("node", preferred) if preferred else None,
            gpu_uuid=[ref("device", key) for key in gpu]
            if isinstance(gpu, list)
            else (ref("device", gpu) if gpu else None),
        )

    def private_settings(self, data: Record, db: sqlite3.Connection) -> Record:
        require(
            workspace.settings_keys(data),
            "INVALID_REQUEST",
        )
        for key in ("hosts", "files", "argv", "outputs", "checkpoints", "imports"):
            require(
                type(data[key]) is list
                and len(data[key]) <= 256
                and all(type(v) is str for v in data[key]),
                "INVALID_REQUEST",
            )
        require(type(data["references"]) is list, "INVALID_RESOURCES")
        for item in data["references"]:
            codec.fields(item, "kind name")
            require(
                item["kind"] in ("dataset", "model") and self.clean(item["name"]),
                "INVALID_RESOURCE",
            )
        require(type(data["project"]) is str, "INVALID_PROJECT")
        token(data["project"])
        require(1 <= len(data["hosts"]) <= 32, "INVALID_HOSTS")
        hosts = [self.host(key) for key in data["hosts"]]
        preferred = data["preferred_host"]
        selected = self.host(preferred) if preferred is not None else None

        def identify(identity: str) -> str:
            require(type(identity) is str, "UNKNOWN_DEVICE", 3)
            found = {
                card["uuid"].lower()
                for name in hosts
                if (item := access.latest(db, name, "system"))
                for card in item["body"].get("gpus") or []
                if ref("device", card["uuid"]) == identity
            }
            require(len(found) == 1, "UNKNOWN_DEVICE", 3)
            return str(next(iter(found)))

        identity = data["gpu_uuid"]
        if isinstance(identity, list):
            from .protocol import GPU_MAX

            require(2 <= len(identity) <= GPU_MAX, "INVALID_DEVICE")
            identity = [identify(key) for key in identity]
        elif identity is not None:
            identity = identify(identity)
        private = dict(data, hosts=hosts, preferred_host=selected, gpu_uuid=identity)
        require(self.settings(private) == data, "PRIVATE_INPUT", 3)
        return private
