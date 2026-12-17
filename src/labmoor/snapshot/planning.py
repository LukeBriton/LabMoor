"""Offline selection, revalidation, freeze and approved transfer."""

import json
import tomllib
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from .. import operation
from ..execution import bundle, controller, ledger, runtime
from ..execution import codec as c
from ..inventory import Host, local_path
from ..private import Problem, Record, encode, local_file, read, require
from . import source, wire
from .policy import BLOCK, TOTAL, VERSION, folder, hash_bytes, publish, stable, tree, unpack


def proposal(
    home: Path, path: Path, key: str, created: str, run: str, attempt: str
) -> tuple[Record, bytes]:
    try:
        job = tomllib.loads(read(path, 16384).decode("utf-8-sig"))
        c.fields(
            job,
            "project remote_home tracked untracked entry artifacts host uid executable "
            "executable_sha256 argv env seconds output_bytes grace_seconds escalate",
        )
        c.path(job["remote_home"])
        require(isinstance(job["project"], str), "INVALID_ROOT")
        root = local_file(Path(job.pop("project")))
        store = local_file(home).absolute()
        tree(store)
        require(
            root.is_absolute()
            and ".." not in root.parts
            and not store.resolve().is_relative_to(root.resolve())
            and not root.resolve().is_relative_to(store.resolve()),
            "INVALID_ROOT",
        )
        host = controller.target(home, job["host"])
        out = PurePosixPath(job.pop("remote_home")) / runtime.ROOT / ("job-" + attempt)
        info, contents = source.select(
            root,
            job.pop("tracked"),
            job.pop("untracked"),
            protected=(local_path(host.identity_file), local_path(host.known_hosts), path),
        )
        d = dict(
            entry=job.pop("entry"),
            artifacts=job.pop("artifacts"),
            manifest=info.pop("manifest"),
            snapshot=info.pop("snapshot"),
        )
        ids = dict(run_id=run, attempt_id=attempt, runner=bundle.build(snapshot=True)["runner"])
        job.update(
            cwd=str(out / "work"),
            entry=str(out / "launch.py"),
            entry_sha256=hash_bytes(wire.launcher(ids, d)),
        )
        c.validate_spec(job)
        wire.verify_launch(dict(**ids, spec=job), d)
        require(len(encode(d)) <= 21504, "MANIFEST_LIMIT")
    except (ValueError, TypeError, RecursionError) as exc:
        raise Problem("INVALID_SNAPSHOT") from exc
    return dict(
        **info,
        **ids,
        plan_id=key,
        created_at=created,
        expires_at=(datetime.fromisoformat(created) + timedelta(seconds=300)).isoformat(),
        mode="snapshot",
        protocol=2,
        version=VERSION,
        descriptor=d,
        spec=job,
        argv=c.command(job),
        env=c.environment(job),
        input_digest=c.input_digest(job),
        binding=controller.binding(home, host, ids["runner"]),
        profile=host.profile,
        endpoint=host.mode,
        operator=ledger.actor(),
        generation=1,
        changes=[
            "freeze",
            "upload",
            "publish",
            "private work copy",
            "submit once",
            "supervisor",
            "deadline signals",
            "stdout",
            "stderr",
            "work/out",
        ],
        constraints=[
            "single CPU child",
            "stdlib",
            "cooperative UID",
            "no isolation",
            "retrieval, cancellation and cleanup require separate approval",
        ],
        connections=2 + (len(contents) + BLOCK - 1) // BLOCK,
    ), contents


def plan(home: Path, path: Path) -> Record:
    body, _ = proposal(home, path, c.identifier(), c.now(), c.identifier(), c.identifier())
    return ledger.save(home, path, body)


def approve(home: Path, path: Path, body: Record, digest: str) -> bytes:
    def current() -> bytes:
        actual, data = proposal(
            home, path, body["plan_id"], body["created_at"], body["run_id"], body["attempt_id"]
        )
        require(actual == body, "PREVIEW_CHANGED", 3)
        return data

    current()
    operation.confirm(
        json.dumps(dict(plan=body, plan_digest=digest), sort_keys=True)
        + "\nApprove local freeze, bounded transfer and ONE execution with the listed "
        "connection, output and deadline limits. Review the account and project.",
        "UPLOAD AND SUBMIT " + body["spec"]["host"] + " " + body["plan_id"],
    )
    data = current()
    require(data == current(), "PREVIEW_CHANGED", 3)
    require(c.now() < body["expires_at"], "APPROVAL_EXPIRED", 3)
    d = body["descriptor"]
    unpack(d["manifest"], data)
    dest = folder(home.absolute(), "snapshots") / d["snapshot"]
    publish(dest, data)
    raw = stable(dest, TOTAL)
    unpack(d["manifest"], raw)
    return raw


def transfer(home: Path, host: Host, sub: Record, d: Record, raw: bytes, boot: str) -> None:
    unpack(d["manifest"], raw)
    for offset in range(0, len(raw), BLOCK):
        require(c.now() < sub["expires_at"], "APPROVAL_EXPIRED", 3)
        part = wire.block(offset, raw[offset : offset + BLOCK])
        ledger.intent(home, sub["run_id"], f"put/{offset}")
        result = controller._exchange(
            home,
            host,
            sub["binding"],
            sub["runner"],
            "put",
            dict(submission=sub, descriptor=d, block=part),
            snapshot=True,
        )
        end = offset + part["length"]
        expected = dict(
            **c.reference(sub), boot=boot, snapshot=d["snapshot"], end=end, ready=end == len(raw)
        )
        require(encode(result) == encode(expected), "CONFLICT", 5)
    ledger.intent(home, sub["run_id"], "submit")
