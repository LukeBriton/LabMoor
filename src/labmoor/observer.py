"""Gate B only. Observe a pinned Windows core via IP Helper and read-only CLI verbs."""

import hashlib
import ipaddress
import os
import re
import stat
import subprocess
import time
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Thread
from typing import Literal

from . import _winstate, _wintrust, easytier
from .easytier import Plan, ipv4
from .private import Problem, Record, decode, digest, local_file, require

BUILD = "2.6.4-8428a89d"
CORE_SHA256 = "da7eb2d24b5416f3d3407636949e964a0750e3f9dc53a828cb6799a57ead445d"
CLI_SHA256 = "d8783e851e944b44a9b71b39fd02f227ec0a2a82b3165c55ead5dd32dcde53a1"
Privilege = Literal["unprivileged", "elevated-explicit"]


@dataclass(frozen=True, repr=False)
class Runtime:
    root: Path
    cli: Path
    cli_sha256: str
    build: str
    via: str | None = None
    privilege: Privilege = "unprivileged"
    token: _winstate.Token | None = None
    directory_id: str | None = None

    def components(self, plan: Plan) -> tuple[Path, ...]:
        return plan.core, self.cli, plan.core.with_name("Packet.dll"), plan.source

    def verify_context(self, plan: Plan) -> None:
        if self.privilege == "unprivileged":
            _winstate.ordinary()
            require(self.token is None and self.directory_id is None, "INVALID_PRIVILEGE", 3)
            return
        require(self.privilege == "elevated-explicit", "INVALID_PRIVILEGE", 3)
        actual = _winstate.token_state()
        require(actual.elevated and actual == self.token, "TOKEN_MISMATCH", 3)
        require(
            self.directory_id
            == _wintrust.directory_binding(
                self.root,
                self.components(plan),
                plan.host.identity_file,
                plan.host.known_hosts,
                actual.operator,
            ),
            "MANAGED_DIRECTORY_CHANGED",
            3,
        )

    def binding(self, plan: Plan, expires: float) -> str:
        return digest(
            [
                "gate-b-v4",
                self.privilege,
                asdict(self.token) if self.token else None,
                self.directory_id,
                easytier.PACKET_SHA256,
                plan.approval,
                str(self.root),
                str(self.cli),
                self.cli_sha256,
                self.build,
                self.via,
                expires,
            ]
        )

    def check(self, plan: Plan) -> None:
        for path in (self.root, self.cli, plan.source, plan.core):
            require(
                local_file(path).is_absolute() and ".." not in path.parts,
                "PRIVATE_LOCATION_REQUIRED",
                3,
            )
            for p in (path, *path.parents):
                info = p.lstat()
                require(
                    not stat.S_ISLNK(info.st_mode)
                    and not getattr(info, "st_file_attributes", 0)
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    "REPARSE_POINT",
                    3,
                )
        require(
            self.root.is_dir()
            and self.cli.parent == plan.core.parent
            and self.cli.name.lower() == "easytier-cli.exe"
            and plan.core.name.lower() == "easytier-core.exe",
            "INVALID_EXECUTABLE_PAIR",
            3,
        )
        require(self.build == BUILD, "UNSUPPORTED_CORE_VERSION", 3)
        require(
            plan.sha256 == CORE_SHA256 and self.cli_sha256 == CLI_SHA256,
            "UNVERIFIED_RUNTIME_COMPONENTS",
            3,
        )
        if self.via is not None:
            require(ipv4(self.via) != plan.host.address, "INVALID_RELAY", 3)
        require(
            self.cli.is_file() and 0 < self.cli.stat().st_size <= 268435456, "CLI_NOT_VERIFIED", 3
        )
        with self.cli.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == self.cli_sha256,
                "CLI_NOT_VERIFIED",
                3,
            )
        plan.recheck()
        peers = tomllib.loads(plan.config.decode())["peer"]
        require(all(peer["uri"].startswith("tcp://") for peer in peers), "TCP_PEERS_REQUIRED", 3)
        require(easytier.packet_verified(plan.core), "PACKET_DLL_NOT_VERIFIED", 3)


@dataclass(frozen=True)
class Evidence:
    pid: int
    plan_id: str
    sampled: float
    local_id: str | None
    mapping_verified: bool
    request: object


def environment() -> dict[str, str]:
    return {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ProgramData") if k in os.environ}


def query(exe: Path, args: list[str], deadline: float) -> bytes:
    require(time.monotonic() < deadline, "NETWORK_READINESS_TIMEOUT", 4)
    try:
        proc = subprocess.Popen(
            [str(exe), *args],
            cwd=exe.parent,
            env=environment(),
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        raise Problem("OBSERVER_UNAVAILABLE", 4) from None
    assert proc.stdout
    pipe = proc.stdout
    result: list[bytes] = []

    def drain() -> None:
        try:
            with pipe:
                result.append(pipe.read(65537))
        except OSError:
            return

    reader = Thread(target=drain, daemon=True)
    try:
        reader.start()
        reader.join(max(0, deadline - time.monotonic()))
        require(result, "OBSERVER_TIMEOUT", 4)
        require(len(result[0]) <= 65536, "OBSERVER_OUTPUT_LIMIT", 5)
        require(proc.wait(timeout=max(0, deadline - time.monotonic())) == 0, "OBSERVER_FAILED", 4)
        return result[0]
    except subprocess.TimeoutExpired:
        raise Problem("OBSERVER_TIMEOUT", 4) from None
    finally:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                raise Problem("OBSERVER_CLEANUP_UNCONFIRMED", 5) from None


def mapping(plan: Plan, raw: bytes) -> bool:
    def address(ip: str, port: int) -> Record:
        return dict(ip={"Ipv4": {"addr": int(ipaddress.IPv4Address(ip))}}, port=port)

    require(len(raw) <= 65536, "OBSERVER_OUTPUT_LIMIT", 5)
    data = decode(raw, "INVALID_FORWARDING")
    if data == {"cfgs": []}:
        return False
    expected = dict(
        cfgs=[
            dict(
                socket_type=0,
                bind_addr=address("127.0.0.1", plan.port),
                dst_addr=address(plan.host.address, plan.host.port),
            )
        ]
    )
    require(digest(data) == digest(expected), "INVALID_FORWARDING", 3)
    return True


def route(plan: Plan, runtime: Runtime, raw: bytes) -> str | None:
    # Non-verbose route list excludes NodeInfo.config, which may contain secrets.
    require(len(raw) <= 65536, "OBSERVER_OUTPUT_LIMIT", 5)
    rows = decode(b'{"routes":' + raw + b"}", "INVALID_ROUTES")
    table = rows["routes"]
    require(
        set(rows) == {"routes"}
        and isinstance(table, list)
        and 1 <= len(table) <= 256
        and all(isinstance(r, dict) for r in table),
        "INVALID_ROUTES",
        5,
    )
    local = table[0]
    require(
        local.get("version") == runtime.build
        and local.get("hostname") == "labmoor"
        and type(local.get("path_len")) is int
        and local["path_len"] == 0
        and local.get("next_hop_ipv4") == "-",
        "WRONG_CORE",
        3,
    )
    routes = {}
    for row in table:
        addr = row.get("ipv4")
        if addr == "":
            continue
        require(
            isinstance(addr, str)
            and re.fullmatch(r"[0-9.]{7,15}(?:/(?:[0-9]|[12][0-9]|3[0-2]))?", addr),
            "INVALID_ROUTES",
            5,
        )
        key = ipv4(addr.partition("/")[0])
        require(key not in routes, "AMBIGUOUS_ROUTE", 3)
        routes[key] = row
    if not local.get("ipv4") or plan.host.address not in routes:
        return None
    dest = routes[plan.host.address]

    def direct(row: Record) -> bool:
        return (
            type(row.get("path_len")) is int
            and row["path_len"] == 1
            and row.get("next_hop_ipv4") == "DIRECT"
        )

    if runtime.via is None:
        require(direct(dest), "UNAPPROVED_ROUTE", 3)
    else:
        hop = dest.get("next_hop_ipv4")
        require(
            runtime.via in routes
            and direct(routes[runtime.via])
            and type(dest.get("path_len")) is int
            and dest["path_len"] == 2
            and isinstance(hop, str)
            and hop.split("/")[0] == runtime.via,
            "UNAPPROVED_ROUTE",
            3,
        )
    return digest(local["ipv4"])


def owned(plan: Plan, pid: int | None) -> bool:
    ports = {plan.port, plan.rpc_port}
    seen = set()
    for row in _winstate.listeners():
        if row.pid == pid:
            require(
                row.tcp
                and row.address == "127.0.0.1"
                and row.port in ports
                and row.port not in seen,
                "UNEXPECTED_LISTENER",
                3,
            )
            seen.add(row.port)
        else:
            require(not row.tcp or row.port not in ports, "NETWORK_CONFLICT", 3)
    return seen == ports


class Observer:
    def __init__(self, plan: Plan, runtime: Runtime):
        self.plan = plan
        self.runtime = runtime

    def preflight(self) -> None:
        self.runtime.verify_context(self.plan)
        self.runtime.check(self.plan)
        require(not _winstate.instances(), "NETWORK_CONFLICT", 3)
        owned(self.plan, None)
        for exe in (self.plan.core, self.runtime.cli):
            banner = query(exe, ["--version"], time.monotonic() + 2)
            require(
                banner.strip() == f"{exe.stem.lower()} {self.runtime.build}".encode(),
                "UNSUPPORTED_CORE_VERSION",
                3,
            )
        require(not _winstate.instances(), "NETWORK_CONFLICT", 3)
        owned(self.plan, None)

    def sample(self, child: subprocess.Popen[bytes], deadline: float, request: object) -> Evidence:
        start = time.monotonic()
        limit = min(deadline, start + 2)
        plan = self.plan

        def live() -> bool:
            require(child.poll() is None, "CORE_EXITED", 4)
            require(_winstate.instances() == {child.pid}, "NETWORK_CONFLICT", 3)
            return owned(plan, child.pid)

        if not live():
            return Evidence(child.pid, plan.approval, start, None, False, request)
        args = ["--rpc-portal", f"127.0.0.1:{plan.rpc_port}", "--output", "json"]
        identity = route(
            plan, self.runtime, query(self.runtime.cli, [*args, "route", "list"], limit)
        )
        require(live(), "NETWORK_EVIDENCE_CHANGED", 3)
        valid = mapping(plan, query(self.runtime.cli, [*args, "port-forward", "list"], limit))
        require(live(), "NETWORK_EVIDENCE_CHANGED", 3)
        return Evidence(child.pid, plan.approval, start, identity, valid, request)

    def stopped(self, pid: int) -> None:
        require(
            not any(
                r.pid == pid or (r.tcp and r.port in (self.plan.port, self.plan.rpc_port))
                for r in _winstate.listeners()
            ),
            "RESIDUAL_LISTENER",
            5,
        )
