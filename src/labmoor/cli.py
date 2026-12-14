"""Local-only initialization CLI; remote operations intentionally absent."""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn, Sequence

from labmoor import __version__
from labmoor.manifest import ManifestError, load_manifest


class _UsageError(Exception):
    """Invalid invocation in machine-readable mode."""


class _JsonParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse diagnostics can include untrusted arguments and private paths.
        raise _UsageError


def main(argv: Sequence[str] | None = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    options = tokens[: tokens.index("--")] if "--" in tokens else tokens
    parser_type = _JsonParser if "--json" in options else argparse.ArgumentParser
    parser = parser_type(prog="labmoor", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="action", required=True)
    validate = commands.add_parser("validate", help="Validate local provisional manifest only")
    validate.add_argument("path", type=Path)
    validate.add_argument("--json", action="store_true", help="Emit machine-readable result")
    try:
        args = parser.parse_args(tokens)
    except _UsageError:
        error = {"code": "INVALID_ARGUMENTS", "message": "Invalid arguments. See labmoor -h."}
        print(json.dumps({"ok": False, "error": error}))
        return 2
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
