"""CLI routing. P01 inspection and P02 execution use separate permissions."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import TypeVar

from . import easytier, managed_cache, operation, provider, transport
from .environments import commands as environments
from .execution import commands as execution
from .inventory import Host, import_ssh, inventory, local_path, save
from .overlay_preview import preview
from .private import Problem, Record, local_file, require
from .research import commands as research
from .scheduling import commands as scheduling
from .state import authorize, observe, record_path, transfer
from .transport import KEEPALIVE_POLICY


def display_queue(body: Record) -> None:
    scheduling.display(body)


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--home",
        type=Path,
        default=Path.home() / ".labmoor",
        help="private inventory and state directory",
    )


Parser = TypeVar("Parser", bound=argparse.ArgumentParser)


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    research.register(commands)
    limits = commands.add_parser("limits", help="Review or edit limits in this local control root")
    limits.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", dest="edits")
    limits.add_argument("--reset", action="store_true")
    limits.add_argument("--confirm")
    limits.add_argument("--edit", action="store_true", help="open the private desktop settings")
    limits.add_argument("--json", action="store_true")
    agent = commands.add_parser("agent", help="local stdio MCP, explicit sharing required")
    agent.add_argument("--legacy", action="store_true", help="require MCP initialize handshake")
    source = agent.add_mutually_exclusive_group(required=True)
    source.add_argument("--brief", help="digest returned by research brief")
    source.add_argument("--live", help="short-lived grant returned by research share")
    source.add_argument("--study", help="isolated preapproved CPU study returned by research study")
    workbench = commands.add_parser("workbench", help="open the authenticated loopback workbench")
    workbench.add_argument("--port", type=int, help="foreground port, default ephemeral")
    workbench.add_argument("--no-open", action="store_true", help="open the private page manually")
    workbench.set_defaults(json=False)
    background = workbench.add_subparsers(dest="operation", title="optional background actions")
    for name, description in (
        ("start", "start a background workbench or report the existing instance"),
        ("status", "check the background instance without starting it"),
        ("revisit", "return to a remembered browser without replacing the pairing"),
        ("pair", "revoke existing browser sessions and pair again"),
        ("stop", "stop the background workbench without cancelling jobs"),
    ):
        op = background.add_parser(name, help=description)
        op.add_argument("--json", action="store_true", help="emit a machine-readable summary")
        op.set_defaults(instance=None, manual=0)
        if name in ("start", "revisit", "pair"):
            op.add_argument(
                "--no-open", action="count", dest="manual", help="do not open a browser"
            )
        if name in ("revisit", "pair", "stop"):
            op.add_argument("--instance", action="append", help="require this exact instance ID")
    environments.register(commands)
    scheduling.register(commands)
    execution.register(commands)
    network = commands.add_parser("network", help="offline provider checks and planning")
    operations = network.add_subparsers(dest="operation", required=True)
    for action in ("import-easytier", "plan-easytier", "status"):
        op = operations.add_parser(action)
        op.add_argument("--json", action="store_true")
        if action != "status":
            op.add_argument("--file", type=Path, required=True)
            op.add_argument("--core-version", required=True)
        if action != "import-easytier":
            op.add_argument("--core", type=Path, required=True)
            op.add_argument("--sha256", required=True)
        if action == "plan-easytier":
            op.add_argument("--host", required=True)
            op.add_argument("--port", type=int, required=True)
            op.add_argument("--rpc-port", type=int, required=True)
            op.add_argument(
                "--profile-policy",
                choices=easytier.POLICIES,
                default="strict",
                help="offline only; paired-tcp omits UDP only for matching TCP endpoints",
            )
    for name in ("register", "provider", "approve", "revoke"):
        op = operations.add_parser(name)
        op.add_argument("--host", required=True)
        op.add_argument("--json", action="store_true")
        if name == "register":
            op.add_argument("--file", required=True, type=Path, help="existing private source TOML")
            op.add_argument(
                "--runtime", required=True, type=Path, help="existing private runtime directory"
            )
            op.add_argument("--route-policy", choices=("direct", "trusted-overlay"), required=True)
            op.add_argument(
                "--privilege", choices=("unprivileged", "elevated-explicit"), required=True
            )
            op.add_argument("--port", type=int, default=50222)
            op.add_argument("--rpc-port", type=int, default=50223)
            op.add_argument("--retain-differences", action="store_true")
            op.add_argument("--confirm", help="registration preview only")
        elif name == "approve":
            op.add_argument("--valid-for", type=int, default=600, metavar="SECONDS")
            op.add_argument("--gpu", action="store_true")
            op.add_argument("--gpu-details", action="store_true")
    hosts = commands.add_parser("hosts", help="local inventory, onboarding and inspection scopes")
    actions = hosts.add_subparsers(dest="operation", required=True)
    for action in ("validate", "list", "add", "import-ssh", "authorize", "revoke"):
        p = actions.add_parser(action)
        if action in ("add", "import-ssh"):
            p.add_argument("--id", required=True)
            p.add_argument("--name")
            p.add_argument("--alias", required=action == "import-ssh")
            p.add_argument("--mode", choices=("native", "external-overlay"), default="native")
            if action == "add":
                for key in ("address", "user", "identity-file", "known-hosts"):
                    p.add_argument("--" + key, required=True)
                p.add_argument("--port", type=int, default=22)
            else:
                p.add_argument("--file", type=Path, required=True)
        if action in ("revoke", "authorize"):
            p.add_argument("--host", required=True)
        if action == "authorize":
            p.add_argument(
                "--known-hosts", required=True, help="independently trusted local reference"
            )
            p.add_argument("--system", action="store_true")
            p.add_argument("--gpu", action="store_true")
            p.add_argument(
                "--gpu-details",
                action="store_true",
                help="also read the kernel driver version and run system nvcc --version",
            )
            p.add_argument(
                "--env", action="append", default=[], help="approved path under remote home"
            )
        if action in ("authorize", "add", "import-ssh"):
            p.add_argument("--confirm", help="exact digest returned by preview")
        p.add_argument("--json", action="store_true")
    doctor = commands.add_parser("doctor", help="inspect cached data or explicitly refresh")
    target = doctor.add_mutually_exclusive_group(required=True)
    target.add_argument("--host")
    target.add_argument("--all", action="store_true")
    mode = doctor.add_mutually_exclusive_group()
    mode.add_argument("--cached", action="store_true", help="offline (default)")
    mode.add_argument("--refresh", action="store_true", help="connect to authorized profiles only")
    doctor.add_argument(
        "--record-transport",
        action="store_true",
        help="strict private evidence for one direct system-only refresh",
    )
    doctor.add_argument("--json", action="store_true")
    gpu = commands.add_parser("gpu", help="offline per-device observations")
    gpu.add_argument("operation", choices=["list"])
    gpu.add_argument("--host")
    gpu.add_argument("--json", action="store_true")
    cache = commands.add_parser("cache")
    cache.add_argument("operation", choices=["backup", "restore"])
    cache.add_argument("--host", required=True)
    cache.add_argument("--json", action="store_true")
    for action_parser in (doctor, gpu, cache):
        action_parser.add_argument(
            "--via",
            choices=("native", "external", "managed"),
            help="explicit single-host path, external requires an already ready network",
        )


def find(hosts: list[Host], identifier: str) -> Host:
    for h in hosts:
        if h.id == identifier:
            return h
    raise Problem("UNKNOWN_HOST")


def onboard(a: argparse.Namespace, root: Path, hosts: list[Host]) -> Record:
    if a.operation == "validate":
        require((root / "inventory.json").is_file(), "INVENTORY_NOT_FOUND")
        return {"count": len(hosts)}
    if a.operation == "list":
        return {"hosts": [h.summary() for h in hosts]}
    if a.operation in ("add", "import-ssh"):
        if a.operation == "add":
            h = Host(
                a.id,
                a.name or a.id,
                a.alias or a.id,
                a.address,
                a.port,
                a.user,
                a.identity_file,
                a.known_hosts,
                a.mode,
            )
        else:
            h = import_ssh(a.file, a.alias, a.id, a.name or a.id, a.mode)
        result = save(root, h, a.confirm)
        if a.operation == "import-ssh":
            result["keepalive_policy_override"] = KEEPALIVE_POLICY
        return result
    h = find(hosts, a.host)
    if a.operation == "revoke":
        record_path(root, h, "permit").unlink(missing_ok=True)
        return {"host": h.id, "authorized": False}
    require(local_path(a.known_hosts) == local_path(h.known_hosts), "TRUST_REFERENCE_MISMATCH", 3)
    scope: Record = {"system": a.system, "gpu": a.gpu, "envs": a.env}
    if a.gpu_details:
        scope["gpu_details"] = True
    return authorize(root, h, scope, a.confirm)


def inspection(
    root: Path, h: Host, refresh: bool, gpu_only: bool, via: str | None
) -> tuple[Record, int]:
    try:
        if via == "managed":
            row = managed_cache.observe(root, h, refresh)
        else:
            row = observe(root, h, refresh)
            row["endpoint"] = h.mode
        status = row.pop("exit_status", 0)
        if row["state"] == "identity_unverified" or (
            row["failure"] and row["failure"]["code"] == "CREDENTIAL_UNAVAILABLE"
        ):
            status = 3
        elif row["state"] == "review_required":
            status = status or 5
        elif row["failure"] or row["data"] is None:
            status = status or (
                5
                if row["failure"]
                and row["failure"]["code"]
                in ("OUTPUT_LIMIT", "INVALID_OBSERVATION", "INCOMPLETE_RESPONSE")
                else 4
            )
        elif row["missing"] or row["state"] == "stale":
            status = 6
        if gpu_only and row["data"]:
            data = row["data"]
            row["data"] = {"gpus": data.get("gpus")}
            if "tools" in data:
                row["data"]["tools"] = data["tools"]
            if not row["scope"]["gpu"]:
                row["missing"].append("gpus:not_authorized")
                status = status or 6
        return row, status
    except Problem as exc:
        return {
            "host": h.id,
            "endpoint": via or h.mode,
            "state": "invalidated" if exc.status == 3 else "unavailable",
            "error": exc.code,
        }, exc.status
    except OSError:
        return {"host": h.id, "state": "unavailable", "error": "LOCAL_IO"}, 5


def execute(a: argparse.Namespace) -> tuple[Record, int]:
    if a.action == "limits":
        from . import operator_limits

        return dict(limits=operator_limits.execute(a.home, a.edits, a.reset, a.confirm, a.edit)), 0
    if getattr(a, "record_transport", False):
        require(
            a.host
            and (
                (a.action == "doctor" and a.refresh and a.via != "managed")
                or (a.action == "runner" and a.operation == "inspect" and a.snapshot)
            ),
            "SINGLE_HOST_REQUIRED",
            3,
        )
        root = local_file(a.home)
        host = find(inventory(root), a.host)
        context = dict(
            operation="hello" if a.action == "runner" else "system", profile=host.profile
        )
        with transport.recording(root, context):
            return _execute(a)
    return _execute(a)


def _execute(a: argparse.Namespace) -> tuple[Record, int]:
    if a.action == "workbench":
        if a.operation:
            require(a.port is None and not a.no_open and a.manual <= 1, "INVALID_ARGUMENTS")
            if a.instance is not None:
                require(
                    len(a.instance) == 1 and re.fullmatch("[a-f0-9]{32}", a.instance[0]),
                    "INVALID_ARGUMENTS",
                )
            from .workbench import managed

            instance = a.instance[0] if a.instance else None
            return managed.run(a.home, a.operation, browser=not a.manual, instance=instance), 0

        from .workbench import server

        if server.run(a.home, a.port or 0, not a.no_open) is True:
            return dict(revisited=True), 0
        return dict(closed=True), 0
    if a.action == "research":
        return research.execute(a)
    if a.action in ("queue", "cpu"):
        return scheduling.execute(a)
    if a.action == "env":
        return environments.execute(a)
    if a.action in execution.ACTIONS:
        return execution.execute(a)
    if a.action == "network":
        if a.operation == "import-easytier":
            return preview(a.file, a.core_version), 0
        if a.operation == "status":
            return easytier.core_status(a.core, a.sha256), 0
        root = local_file(a.home)
        host = find(inventory(root), a.host)
        if a.operation == "register":
            options = dict(
                source=str(a.file),
                runtime=str(a.runtime),
                port=a.port,
                rpc_port=a.rpc_port,
                route=a.route_policy,
                privilege=a.privilege,
                retain=a.retain_differences,
            )
            return provider.register(root, host, options, a.confirm), 0
        if a.operation == "provider":
            return operation.status(root, host), 0
        if a.operation == "revoke":
            return operation.revoke(root, host), 0
        if a.operation == "approve":
            scope: Record = dict(system=True, gpu=a.gpu, envs=[])
            if a.gpu_details:
                scope["gpu_details"] = True
            return operation.approve(root, host, scope, a.valid_for), 0
        require(a.core_version == easytier.VERSION, "UNSUPPORTED_CORE_VERSION")
        return easytier.plan(
            host, a.file, a.core, a.sha256, a.port, a.rpc_port, policy=a.profile_policy
        ).summary(), 0
    root = local_file(a.home)
    hosts = inventory(root)
    if a.action == "hosts":
        return onboard(a, root, hosts), 0
    if a.via:
        require(a.host, "SINGLE_HOST_REQUIRED")
        host = find(hosts, a.host)
        require((a.via == "native") == (host.mode == "native"), "PROVIDER_MISMATCH", 3)
    if a.action == "cache":
        move = managed_cache.transfer if a.via == "managed" else transfer
        return move(root, find(hosts, a.host), a.operation == "restore"), 0
    refresh = a.action == "doctor" and a.refresh
    selected = [find(hosts, a.host)] if a.host else hosts
    if refresh and not a.host:
        selected = [h for h in selected if record_path(root, h, "permit").is_file()]
    require(selected, "NO_ELIGIBLE_HOSTS", 4)
    rows = [inspection(root, h, refresh, a.action == "gpu", a.via) for h in selected]
    statuses = {s for _, s in rows}
    if len(statuses) == 1:
        status = next(iter(statuses))
    elif any(code in (0, 6) for code in statuses):
        status = 6
    else:
        status = 3 if 3 in statuses else max(statuses)
    return {"hosts": [row for row, _ in rows]}, status
