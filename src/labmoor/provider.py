"""Private registration of a fixed EasyTier installation for an inventory host."""

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from typing import Iterator

from . import _winstate, _wintrust, easytier, observer, state, transport
from .inventory import Host, inventory, local_path
from .private import Problem, Record, decode, digest, read, require, write

PROVIDER = "easytier"
TRANSFORM = "no-tun-paired-tcp"


def path(home: Path, host: Host, kind: str) -> Path:
    return home / "managed" / f"{kind}-{host.id}.json"


def load(file: Path) -> Record:
    _wintrust.file_identity(file)
    return decode(read(file))


def locked(home: Path) -> bool:
    return os.path.lexists(home / "managed" / "controller.lock")


@contextmanager
def writer(home: Path) -> Iterator[None]:
    """Serialize registration, grant decisions, publication and restore in this home."""
    _wintrust.file_identity(home, directory=True)
    directory = home / "managed"
    directory.mkdir(mode=0o700, exist_ok=True)
    _wintrust.file_identity(directory, directory=True)
    lock = directory / "controller.lock"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise Problem("CONTROLLER_LOCKED", 3) from None
    identity = _wintrust.file_identity(lock, directory=True)
    try:
        yield
    finally:
        require(identity == _wintrust.file_identity(lock, directory=True), "LOCK_CHANGED", 5)
        lock.rmdir()


@dataclass(frozen=True, repr=False)
class Provider:
    home: Path
    plan: easytier.Plan
    runtime: observer.Runtime
    operator: str
    directory: str
    registration: str
    file_id: list[int]
    ssh: str

    @property
    def host(self) -> Host:
        return self.plan.host

    @property
    def identity(self) -> str:
        return digest([self.registration, self.file_id])

    def summary(self) -> Record:
        return dict(
            host=self.host.id,
            provider=PROVIDER,
            build=self.runtime.build,
            route_policy=self.runtime.policy,
            privilege=self.runtime.privilege,
            profile_policy=self.plan.policy,
            peer_count=self.plan.peers,
            udp_omitted=self.plan.udp_omitted,
            loopback_port=self.plan.port,
            loopback_rpc=self.plan.rpc_port,
            retain_differences=self.runtime.retain_differences,
        )

    def residual(self) -> bool:
        root = self.runtime.root
        return any(
            os.path.lexists(root / name) for name in ("managed.lock", "core.toml", "easytier.log")
        )

    def check_ready(self) -> None:
        require(not self.residual(), "RESIDUAL_MANAGED_FILES", 5)
        self.runtime.verify_context(self.plan)


def resolve(home: Path, host: Host, options: Record | None = None) -> tuple[Provider, Record]:
    """Reconstruct from reviewed references. Only references and fingerprints persist."""
    file = path(home, host, "provider")
    current = None
    file_id: list[int] = []
    if options is None:
        require(file.is_file(), "PROVIDER_NOT_REGISTERED", 3)
        current = load(file)
        file_id = _wintrust.file_identity(file)
        require(
            type(current.get("version")) is int
            and current["version"] == 1
            and isinstance(current.get("options"), dict)
            and isinstance(current.get("generation"), str)
            and re.fullmatch("[0-9a-f]{32}", current["generation"]),
            "INVALID_PROVIDER",
            5,
        )
        options = current["options"]
    require(
        set(options) == {"source", "runtime", "port", "rpc_port", "route", "privilege", "retain"}
        and isinstance(options["source"], str)
        and isinstance(options["runtime"], str)
        and type(options["retain"]) is bool
        and options["route"] in ("direct", "trusted-overlay")
        and options["privilege"] in ("unprivileged", "elevated-explicit")
        and (not options["retain"] or options["privilege"] == "elevated-explicit"),
        "INVALID_PROVIDER",
        5,
    )
    source = local_path(options["source"])
    root = local_path(options["runtime"])
    base = root.parent
    core, cli, packet = (base / n for n in ("easytier-core.exe", "easytier-cli.exe", "Packet.dll"))
    require(
        source.parent == base
        and source.suffix.lower() == ".toml"
        and root != base
        and host.mode == "external-overlay",
        "INVALID_PROVIDER",
        3,
    )
    token = _winstate.token_state()
    operator = token.operator
    directory = _wintrust.directory_binding(
        root, (core, cli, packet, source), host.identity_file, host.known_hosts, operator
    )
    require(host in inventory(home), "IDENTITY_INVALIDATED", 3)
    plan = easytier.plan(
        host,
        source,
        core,
        observer.CORE_SHA256,
        options["port"],
        options["rpc_port"],
        policy=TRANSFORM,
    )
    elevated = options["privilege"] == "elevated-explicit"
    runtime = observer.Runtime(
        root,
        cli,
        observer.CLI_SHA256,
        observer.BUILD,
        privilege=options["privilege"],
        token=token if elevated else None,
        directory_id=directory if elevated else None,
        route_policy=options["route"],
        retain_differences=options["retain"],
    )
    runtime.check(plan)
    record: Record = dict(
        version=1,
        provider=PROVIDER,
        host=host.id,
        profile=host.profile,
        operator=operator,
        options=options,
        policy=TRANSFORM,
        plan=plan.approval,
        target=state.binding(host, dict(system=True, gpu=False, envs=[])),
        directory=directory,
        core=str(core),
        cli=str(cli),
        packet=str(packet),
        core_sha256=observer.CORE_SHA256,
        cli_sha256=observer.CLI_SHA256,
        packet_sha256=easytier.PACKET_SHA256,
        build=observer.BUILD,
        version_pin=easytier.VERSION,
        ssh=digest(transport.invocation(host, loopback_port=plan.port)),
    )
    if current is not None:
        record["generation"] = current["generation"]
        record["reviewed"] = digest(record)
        require(digest(record) == digest(current), "PROVIDER_CHANGED", 3)
    return Provider(
        home, plan, runtime, operator, directory, digest(record), file_id, record["ssh"]
    ), record


def registered(home: Path, host: Host) -> Provider:
    return resolve(home, host)[0]


def register(home: Path, host: Host, options: Record, confirmation: str | None) -> Record:
    provider, record = resolve(home, host, options)
    saved = confirmation is not None
    if saved:
        with writer(home):
            require(
                confirmation
                == provider.registration
                == resolve(home, host, options)[0].registration,
                "PREVIEW_CHANGED",
                3,
            )
            require(not provider.residual(), "RESIDUAL_MANAGED_FILES", 5)
            record["generation"] = token_hex(16)
            write(path(home, host, "provider"), dict(record, reviewed=digest(record)))
    return dict(
        **provider.summary(),
        saved=saved,
        authorized=False,
        **({} if saved else {"preview": provider.registration}),
    )
