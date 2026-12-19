"""Create a private location record from the original submission. Always offline."""

from __future__ import annotations

import os
from pathlib import Path

from ..execution import codec
from ..private import Record, digest, encode, require
from ..snapshot import policy
from . import access, deployment, offline, records
from .exposure import Catalog


def checkpoint(home: Path, run: str, selection: Record, entry: Record) -> None:
    """Bind the browser's displayed checkpoint to a replayed terminal file list."""
    codec.fields(selection, "run attempt submission name identity bytes")
    require(
        selection["run"] == run
        and selection["attempt"] == entry["submission"]["attempt"]
        and selection["submission"] == entry["submission_digest"]
        and type(selection["bytes"]) is int
        and Catalog(home).clean(selection["name"])
        and entry["phase"] in records.DONE
        and any(
            item["kind"] == "checkpoint"
            and not item["error"]
            and item["identity"]
            and all(item[k] == selection[k] for k in ("name", "identity", "bytes"))
            for item in (entry["status"] or {}).get("files", [])
        ),
        "CHECKPOINT_CHANGED",
        3,
    )


def record(home: Path, run: str, *, selection: Record | None = None) -> Record:
    codec.uuid(run)
    home = home.absolute()
    with access.writer(home):
        with offline.view(home) as db:
            plan, entry = records.load(db, run)
            installed = deployment.load(db, plan["deployment"])
            deployment.association(plan, installed)
            require(installed["state"] == "VERIFIED", "DEPLOYMENT_CHANGED", 3)
            if selection is not None:
                checkpoint(home, run, selection, entry)
        root = installed["target"]["root"] + "/" + installed["target"]["folder"]
        data = dict(
            run=run,
            attempt=plan["attempt"],
            host=installed["host"],
            runner=root,
            output=root + "/" + plan["attempt"] + "/output",
            snapshot=plan["snapshot"],
            submission=entry["submission_digest"],
            files=(entry["status"] or {}).get("files", []),
        )
        raw = encode(data)
        require(len(raw) <= 262144, "FILE_LIMIT", 5)
        folder = policy.folder(home, "research", "locations")
        target = folder / (run + ".json")
        if os.path.lexists(target):
            prior = policy.stable(target, 262144)
            if prior != raw:
                # An operator may already have located this Attempt before its exit.
                require(
                    data["files"] and prior == encode(dict(data, files=[])), "LOCATION_CONFLICT", 5
                )
                target = folder / (run + ".sealed.json")
        policy.publish(target, raw)
        require(policy.stable(target, len(raw)) == raw, "LOCATION_CONFLICT", 5)
        return dict(recorded=True, record=target.relative_to(home).as_posix(), digest=digest(data))
