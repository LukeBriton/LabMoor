"""Local-only initialization CLI; remote operations intentionally absent."""

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from labmoor import __version__
from labmoor.manifest import ManifestError, load_manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="labmoor", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="action", required=True)
    validate = commands.add_parser("validate", help="Validate local provisional manifest only")
    validate.add_argument("path", type=Path)
    validate.add_argument("--json", action="store_true", help="Emit machine-readable result")
    args = parser.parse_args(argv)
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
