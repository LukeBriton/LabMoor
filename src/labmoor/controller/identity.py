"""Installation and root identities. Discovery must never initialize or repair a root."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from secrets import token_hex

from ..execution import ledger
from ..private import Problem, Record, decode, digest, encode, local_file, require
from ..snapshot import policy
from . import API, PREVIOUS, READABLE, SCHEMA, TARGET

OPERATOR = "operator"


def new_id() -> str:
    return token_hex(16)


def identifier(value: object) -> str:
    if isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value):
        return value
    raise Problem("INVALID_REQUEST")


def label(value: object) -> str:
    """Shared display-name limits for local projects and operator measurements."""
    if (
        not isinstance(value, str)
        or value.strip() != value
        or not re.fullmatch(r"[a-zA-Z0-9\u4e00-\u9fff_. -]{1,48}", value)
        or not any(c.isalnum() for c in value)
        or policy.SECRET.search(value.encode())
    ):
        raise Problem("INVALID_NAME")
    return value


def number(value: object, minimum: int, maximum: int) -> int:
    if type(value) is int and minimum <= value <= maximum:
        return value
    raise Problem("INVALID_REQUEST")


def fields(args: Record, required: str = "", optional: str = "") -> None:
    keys = set(required.split())
    require(keys <= args.keys() <= keys.union(optional.split()), "INVALID_REQUEST")


@lru_cache(maxsize=1)
def build() -> str:
    """Content identity for the shipped implementation, independent of its absolute path."""
    package = Path(__file__).absolute().parents[1]
    files = {
        file.relative_to(package).as_posix(): policy.hash_bytes(file.read_bytes())
        for file in package.rglob("*")
        if file.suffix in {".py", ".js", ".css", ".svg", ".html", ".txt"} and file.is_file()
    }
    return digest(files)


def private(path: Path, *, directory: bool = False) -> None:
    st = policy.plain(path, directory=directory)
    if sys.platform != "win32":
        require(st.st_uid == os.getuid() and not st.st_mode & 0o077, "UNSAFE_ROOT", 3)


def location(home: Path) -> Path:
    home = local_file(home).absolute()
    require(".." not in home.parts and home.name, "INVALID_ROOT", 3)
    policy.tree(home.parent)
    return home


@dataclass(frozen=True)
class Root:
    home: Path
    id: str
    capacity: int
    owner: str
    schema: int = SCHEMA

    @property
    def db(self) -> Path:
        return self.home / "execution" / "ledger.sqlite3"

    def config(self) -> Record:
        return dict(
            api=API,
            schema=self.schema,
            target=TARGET,
            controller=self.id,
            capacity=self.capacity,
            owner=self.owner,
            binding=digest(os.path.normcase(str(self.home))),
        )

    def credential(self, actor: str) -> Path:
        name = OPERATOR if actor == OPERATOR else identifier(actor)
        return self.home / "credentials" / (name + ".key")

    def key(self, actor: str) -> bytes:
        path = self.credential(actor)
        private(path.parent, directory=True)
        private(path)
        raw = policy.stable(path, 32)
        require(len(raw) == 32, "INVALID_CREDENTIAL", 3)
        return raw


def load(home: Path, *, accept_previous: bool = False) -> Root:
    home = location(home)
    path = home / "controller.json"
    require(os.path.lexists(path), "CONTROLLER_MISSING", 3)
    private(home, directory=True)
    private(path)
    data = decode(policy.stable(path, 4096))
    version = data.get("schema")
    require(
        data.get("api") == API
        and type(version) is int
        and (version == SCHEMA or (accept_previous and version in READABLE)),
        "INCOMPATIBLE",
        3,
    )
    root = Root(
        home,
        identifier(data.get("controller")),
        number(data.get("capacity"), 1, 4),
        ledger.actor(),
        number(version, PREVIOUS, SCHEMA),
    )
    require(encode(data) == encode(root.config()), "CONTROLLER_CHANGED", 3)
    private(root.db.parent, directory=True)
    private(root.db)
    return root
