"""Local plans, host inspection and approved single-host execution."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, NoReturn, Sequence

from labmoor import __version__, commands
from labmoor.manifest import ManifestError, load_manifest
from labmoor.private import Problem, Record


class _UsageError(Exception):
    """Invalid invocation in machine-readable mode."""


class _Parser(argparse.ArgumentParser):
    def __init__(self, **kwargs: Any) -> None:
        kwargs["allow_abbrev"] = False
        super().__init__(**kwargs)

    def error(self, message: str) -> NoReturn:
        super().error("Invalid arguments. See labmoor -h.")


class _JsonParser(_Parser):
    def error(self, message: str) -> NoReturn:
        # argparse diagnostics can include untrusted arguments and private paths.
        raise _UsageError


def main(argv: Sequence[str] | None = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    options = tokens[: tokens.index("--")] if "--" in tokens else tokens
    parser_type = _JsonParser if "--json" in options else _Parser
    parser = parser_type(prog="labmoor", description=__doc__)
    commands.configure(parser)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="action", required=True)
    commands.register(sub)
    from .controller import commands as local

    local.register(sub)
    validate = sub.add_parser("validate", help="Validate local provisional manifest only")
    validate.add_argument("path", type=Path)
    validate.add_argument("--json", action="store_true", help="Emit machine-readable result")
    try:
        args = parser.parse_args(tokens)
    except _UsageError:
        error = {"code": "INVALID_ARGUMENTS", "message": "Invalid arguments. See labmoor -h."}
        print(json.dumps({"ok": False, "error": error}))
        return 2
    if args.action == "controller":
        return local.run(args)
    if args.action == "agent":
        from .agent import stdio

        return stdio.run(
            args.home,
            args.study or args.live or args.brief,
            sys.stdin.buffer,
            sys.stdout.buffer,
            shared=args.live is not None,
            study_mode=args.study is not None,
            legacy=args.legacy,
        )
    if args.action != "validate":
        return host_command(args)
    try:
        data = load_manifest(args.path)
    except ManifestError as exc:
        if args.json:
            error = {"code": "INVALID_MANIFEST", "message": str(exc)}
            print(json.dumps({"ok": False, "error": error}))
        else:
            print(f"Invalid manifest: {exc}", file=sys.stderr)
        return 2
    result = {"ok": True, "schema_version": data["schema_version"], "execution": "not_submitted"}
    if args.json:
        print(json.dumps(result))
    else:
        print("Valid provisional manifest. No job submitted.")
    return 0


def host_command(args: argparse.Namespace) -> int:
    body: Record
    try:
        body, status = commands.execute(args)
    except (Problem, OSError, ValueError, RuntimeError) as exc:
        code, status = (exc.code, exc.status) if isinstance(exc, Problem) else ("LOCAL_IO", 5)
        body = {
            "error": {"code": code, "message": "Cannot complete the operation.", "retryable": False}
        }
    if status and "error" not in body:
        body["error"] = {
            "code": "PARTIAL" if status == 6 else "INSPECTION_FAILED",
            "message": "Check per-host status.",
            "retryable": False,
        }
    if args.json:
        print(json.dumps({"schema_version": 1, "ok": status == 0, **body}))
    elif args.action == "queue" and not status:
        commands.display_queue(body)
    elif "hosts" in body:
        if not body["hosts"]:
            print("No hosts registered.")
        for row in body["hosts"]:
            show_host(row)
        if status:
            print(body["error"]["code"], file=sys.stderr)
    else:
        for key, value in body.items():
            print(key, json.dumps(value, ensure_ascii=False))
    return status


def show_host(row: Record) -> None:
    if "id" in row:
        print(row["id"], row["name"], row["alias"], row["mode"])
        return
    print(
        row["host"],
        row.get("endpoint", ""),
        row["state"],
        row.get("observed_at") or "never observed",
        "offline" if row.get("cached") else "",
    )
    if row.get("error") or row.get("failure"):
        print("  ", row.get("error") or row["failure"]["code"])
    if row.get("endpoint") == "managed":
        for name in (
            "network_starting",
            "route_ready",
            "ssh_verified",
            "inspection_complete",
            "cleanup_confirmed",
            "windows_audit",
            "review_required",
        ):
            if name in row:
                print("  ", name, row[name])
    if row.get("diagnostic_hint"):
        print("   Diagnostic hint", row["diagnostic_hint"])
    data = row.get("data")
    if not data:
        return
    for key, value in data.items():
        if key == "gpus":
            print("   GPU count", "unknown" if value is None else len(value))
            for gpu in value or []:
                print(
                    "  ",
                    gpu["uuid"],
                    gpu["model"],
                    gpu["free_mib"],
                    "/",
                    gpu["total_mib"],
                    "MiB free, utilization",
                    gpu["utilization"],
                    "%, driver",
                    gpu["driver"],
                )
        elif key == "tools":
            for tool in value:
                print("  ", tool["operation"], tool["category"], tool["duration_ms"], "ms")
                if tool["nvml"]:
                    print("   NVML user-space library", tool["nvml"])
                if tool["category"] == "NVIDIA_DRIVER_LIBRARY_MISMATCH":
                    print("   Ask the server administrator to check driver and NVML versions.")
        elif key != "version":
            print("  ", key, json.dumps(value))
    print("   Runtime usability unverified")
    if row["missing"]:
        print("   Missing", ", ".join(row["missing"]))
