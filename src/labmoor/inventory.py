"""Strict local inventory and a deliberately small OpenSSH import grammar."""

import ipaddress
import os
import re
import shlex
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from .private import Problem, Record, decode, digest, read, require, write
from .snapshot import policy


def token(value: str) -> str:
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", value))
    return value


def local_path(value: str) -> Path:
    require(0 < len(value) <= 512 and value.isprintable())
    require(not any(c in value for c in '"%$#') and not value.startswith(("//", "\\", "~\\")))
    require(value.startswith("~/") or Path(value).is_absolute())
    path = Path(value).expanduser()
    require(".." not in path.parts and not path.as_posix().startswith("//"))
    require("\\" not in path.as_posix())
    return path


@dataclass(frozen=True)
class Host:
    id: str
    name: str
    alias: str
    address: str
    port: int
    user: str
    identity_file: str
    known_hosts: str
    mode: str

    def __post_init__(self) -> None:
        for field in fields(self):
            require(type(getattr(self, field.name)) is (int if field.name == "port" else str))
        token(self.id)
        token(self.alias)
        require(self.name.strip() and len(self.name) <= 80 and self.name.isprintable())
        require(self.mode in ("native", "external-overlay"), "UNSUPPORTED_CONNECTIVITY")
        require(1 <= self.port <= 65535)
        require(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", self.user))
        require(len(self.address) <= 253 and "%" not in self.address)
        try:
            ipaddress.ip_address(self.address)
        except ValueError:
            require(not re.fullmatch(r"[0-9.]+", self.address))
            for label in self.address.split("."):
                require(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label))
        require(local_path(self.identity_file) != local_path(self.known_hosts))

    @property
    def profile(self) -> str:
        return digest({"policy": "p01-direct-2", **asdict(self)})

    def summary(self) -> Record:
        return {
            "id": self.id,
            "name": self.name,
            "alias": self.alias,
            "mode": self.mode,
            "port": self.port,
            "profile": self.profile,
        }


def inventory(root: Path) -> list[Host]:
    file = root / "inventory.json"
    if not file.exists():
        return []
    data = decode(read(file), "INVALID_INVENTORY")
    require(
        set(data) == {"version", "hosts"}
        and type(data["version"]) is int
        and data["version"] == 1
        and isinstance(data["hosts"], list)
        and len(data["hosts"]) <= 32,
        "INVALID_INVENTORY",
    )
    hosts = []
    for row in data["hosts"]:
        require(
            isinstance(row, dict) and set(row) == {f.name for f in fields(Host)},
            "INVALID_INVENTORY",
        )
        hosts.append(Host(**row))
    check_duplicates(hosts)
    return hosts


def check_duplicates(hosts: list[Host]) -> None:
    for attr in ("id", "alias"):
        require(len({getattr(h, attr).lower() for h in hosts}) == len(hosts), "DUPLICATE_HOST")


def trust_bytes(host: Host, root: Path | None = None) -> bytes:
    """Check file identity before reading any bytes of a local trust reference."""
    limit = 1048576
    path = local_path(host.known_hosts)
    try:
        policy.tree(path.parent)
        before = policy.plain(path)
        require(0 < before.st_size <= limit)
        identities = {host.identity_file}
        if root is not None:
            identities.update(h.identity_file for h in inventory(root))
        for value in identities:
            try:
                key = local_path(value).stat()
            except FileNotFoundError:
                # Offline P01 previews may precede provisioning the identity.
                continue
            require(not os.path.samestat(before, key))
        with path.open("rb") as stream:
            actual = os.fstat(stream.fileno())
            require(
                actual.st_nlink == 1 and policy.identity(before)[:4] == policy.identity(actual)[:4]
            )
            data = stream.read(limit + 1)
        require(
            len(data) == before.st_size
            and policy.identity(before) == policy.identity(policy.plain(path))
            and data.strip()
            and b"PRIVATE KEY" not in data
        )
        return data
    except (OSError, Problem) as exc:
        raise Problem("TRUST_UNAVAILABLE", 3) from exc


def save(root: Path, host: Host, confirm: str | None) -> Record:
    hosts = inventory(root) + [host]
    check_duplicates(hosts)
    require(len(hosts) <= 32, "INVENTORY_LIMIT")
    if confirm is not None:
        require(confirm == host.profile, "PREVIEW_CHANGED", 3)
        write(root / "inventory.json", {"version": 1, "hosts": [asdict(h) for h in hosts]})
    return {**host.summary(), "saved": confirm is not None, "authorized": False}


def ssh_fields(line: str) -> tuple[str, str]:
    require(len(line) <= 2048 and "#" not in line, "UNSUPPORTED_SSH_CONFIG")
    # shlex would consume literal Windows path separators as shell escapes.
    if "\\" in line:
        match = re.fullmatch(
            r'(?i)(identityfile|userknownhostsfile)[ \t]+("[^"]+"|[^\s"\']+)', line.strip()
        )
        if not match:
            raise Problem("UNSUPPORTED_SSH_CONFIG")
        value = match[2].strip('"')
        require(
            re.fullmatch(r"[A-Za-z]:\\[^\\:\s][^:]*", value)
            and not any(seq in value for seq in ("\\\\", "\\ ", "\\\t", "/", "'"))
            and not value.endswith("\\"),
            "UNSUPPORTED_SSH_CONFIG",
        )
        return match[1].lower(), value.replace("\\", "/")
    parts = shlex.split(line, comments=False)
    require(len(parts) == 2, "UNSUPPORTED_SSH_CONFIG")
    return parts[0].lower(), parts[1]


def import_ssh(
    path: Path, alias: str, host_id: str, name: str, mode: str, *, explicit_trust: bool = False
) -> Host:
    """First matching scalar wins. Multiple additive identities are ambiguous."""
    token(alias)
    selected = False
    active = True
    options: dict[str, Any] = {}
    try:
        lines = read(path).decode("utf-8-sig").splitlines()
        for line in lines:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, value = ssh_fields(line)
            if key == "host":
                match = value
                if match != "*":
                    # Other literal Host sections may use dotted DNS names.
                    require(
                        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,252}", match),
                        "UNSUPPORTED_SSH_CONFIG",
                    )
                exact = match.lower() == alias.lower()
                selected |= exact
                active = exact or match == "*"
                continue
            if key == "tcpkeepalive":
                require(value.lower() in {"yes", "no"}, "UNSUPPORTED_SSH_CONFIG")
            elif key in {"serveraliveinterval", "serveralivecountmax"}:
                require(
                    re.fullmatch(r"0|[1-9][0-9]{0,9}", value) and int(value) <= 2147483647,
                    "UNSUPPORTED_SSH_CONFIG",
                )
            else:
                require(
                    key in {"hostname", "user", "port", "identityfile", "userknownhostsfile"},
                    "UNSUPPORTED_SSH_CONFIG",
                )
            if active:
                require(key != "identityfile" or key not in options, "AMBIGUOUS_IDENTITY")
                options.setdefault(key, value)
        require(selected, "ALIAS_NOT_FOUND")
        require({"hostname", "user", "identityfile"} <= options.keys(), "INCOMPLETE_SSH_CONFIG")
        require(not explicit_trust or "userknownhostsfile" in options, "ROUTE_TRUST", 3)
        port = options.get("port", "22")
        require(re.fullmatch("[0-9]{1,5}", port))
        return Host(
            host_id,
            name,
            alias,
            options["hostname"],
            int(port),
            options["user"],
            options["identityfile"],
            options.get("userknownhostsfile", "~/.ssh/known_hosts"),
            mode,
        )
    except ValueError as exc:
        raise Problem("INVALID_SSH_CONFIG") from exc
