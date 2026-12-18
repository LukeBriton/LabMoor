"""Linux v2 Runner. Inbox files are data. Only committed, verified jobs can launch."""

import os
import runpy
import sys
from pathlib import Path

from ..execution import codec as c
from ..execution import runtime as r
from ..private import Problem, Record, decode, encode, require
from . import wire
from .policy import (
    BLOCK,
    FILE,
    TOTAL,
    VERSION,
    clean,
    durable,
    folder,
    hash_bytes,
    identity,
    plain,
    publish,
    stable,
    tree,
    unpack,
)

# Escaped cwd and relative entry can exceed 4 KiB even for valid Linux paths.
PROOF_LIMIT = 8192


def context(job: Path) -> tuple[Record, Record]:
    tree(job)
    r.private(job, directory=True)
    ctx = decode(stable(job / "context.json", c.FRAME_LIMIT))
    c.fields(ctx, "submission descriptor")
    sub, d = ctx["submission"], ctx["descriptor"]
    c.validate_submission(sub)
    wire.verify_launch(sub, d)
    require(
        sub["spec"]["cwd"] == str(job / "work") and sub["spec"]["uid"] == r.uid(),
        "IDENTITY_MISMATCH",
        5,
    )
    return sub, d


def contents(job: Path, d: Record) -> dict[str, bytes]:
    path = job.parent / ("source-" + d["snapshot"])
    r.private(path)
    return unpack(d["manifest"], stable(path, TOTAL))


def verify_work(job: Path, d: Record) -> None:
    files = contents(job, d)
    work = job / "work"
    dirs = {work, work / "out"}
    for name, expected in files.items():
        path = work / name
        require(stable(path, FILE) == expected, "INPUT_CHANGED", 5)
        dirs.update(parent for parent in path.parents if work in parent.parents)
    allowed = dirs | {work / name for name in files}
    for directory in dirs:
        r.private(directory, directory=True)
        with os.scandir(directory) as entries:
            for entry in entries:
                require(Path(entry.path) in allowed, "INPUT_CHANGED", 5)


def put(root: Path, digest: str, payload: Record) -> Record:
    sub, d, part = payload["submission"], payload["descriptor"], payload["block"]
    attempt = sub["attempt_id"]
    job = root / ("job-" + attempt)
    require(
        sub["spec"]["uid"] == r.uid()
        and sub["runner"] == digest
        and sub["spec"]["cwd"] == str(job / "work"),
        "IDENTITY_MISMATCH",
        5,
    )
    require(c.now() < sub["expires_at"], "APPROVAL_EXPIRED", 5)
    require(not os.path.lexists(root / attempt), "CONFLICT", 5)
    size, offset = d["manifest"]["bytes"], part["offset"]
    data = wire.unpack_block(part, offset, size)
    if offset == 0:
        job.mkdir(mode=0o700)
        durable(root)
        publish(job / "context.json", encode(dict(submission=sub, descriptor=d)))
    require(context(job) == (sub, d), "CONFLICT", 5)
    stage = job / "incoming"
    if offset:
        r.private(stage)
    with stage.open("ab" if offset else "xb") as stream:
        require(stream.tell() == offset, "GAP", 5)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    end = offset + len(data)
    if end == size:
        raw = stable(stage, TOTAL)
        unpack(d["manifest"], raw)
        publish(root / ("source-" + d["snapshot"]), raw)
        files = contents(job, d)
        work = job / "work"
        work.mkdir(mode=0o700)
        folder(work, "out")
        for name, content in files.items():
            parts = name.split("/")
            parent = folder(work, *parts[:-1])
            publish(parent / parts[-1], content)
        verify_work(job, d)
        publish(job / "launch.py", wire.launcher(sub, d))
        durable(work)
        durable(job)
    return dict(
        **c.reference(sub), snapshot=d["snapshot"], end=end, ready=end == size, boot=r.boot()
    )


def inode(path: Path, directory: bool = False) -> str:
    r.private(path, directory=directory)
    info = plain(path, directory=directory)
    return c.fingerprint("inode", [info.st_dev, info.st_ino])


def start(job: Path, token: str) -> None:
    """Runs inside the isolated child, immediately before the approved Python entry."""
    sub, d = context(job)
    require(wire.launch_id(sub, d) == token and Path.cwd() == job / "work", "CONFLICT", 5)
    receipt = job.parent / sub["attempt_id"]
    require(r.Receipt.load(receipt).sub == sub, "CONFLICT", 5)
    verify_work(job, d)
    executable = Path(sub["spec"]["executable"])
    require(
        Path(sys.executable) == executable and executable.samefile("/proc/self/exe"),
        "INPUT_CHANGED",
        5,
    )
    proof = dict(
        **c.reference(sub),
        snapshot=d["snapshot"],
        entry=d["entry"],
        input_digest=sub["input_digest"],
        cwd=str(Path.cwd()),
        at=c.now(),
        executable_sha256=r.checked_file(executable, binary=True),
        work=inode(Path.cwd(), True),
        out=inode(Path.cwd() / "out", True),
        stdout=inode(receipt / "stdout"),
        stderr=inode(receipt / "stderr"),
    )
    require(proof["executable_sha256"] == sub["spec"]["executable_sha256"], "INPUT_CHANGED", 5)
    raw = encode(proof)
    require(len(raw) <= PROOF_LIMIT, "FILE_LIMIT", 5)
    publish(receipt / "verified.json", raw)
    entry = Path.cwd() / d["entry"]
    sys.path.extend(dict.fromkeys([str(entry.parent), str(Path.cwd())]))
    sys.argv[0] = str(entry)
    runpy.run_path(str(entry), run_name="__main__")


def proof_for(folder: Path) -> Record | None:
    path = folder / "verified.json"
    return decode(stable(path, PROOF_LIMIT)) if os.path.lexists(path) else None


def artifact(job: Path, proof: Record, policy: Record, name: str) -> tuple[bytes, str]:
    work = job / "work"
    out = work / "out"
    require(name in policy["paths"], "ARTIFACT_DENIED", 5)
    require(
        inode(work, True) == proof["work"] and inode(out, True) == proof["out"],
        "ARTIFACT_CHANGED",
        5,
    )
    total = 0
    for relative in policy["paths"]:
        path = out / relative
        tree(path.parent)
        r.private(path)
        size = plain(path).st_size
        total += size
        require(
            size <= policy["file_bytes"] and total <= policy["total_bytes"], "ARTIFACT_LIMIT", 5
        )
    path = out / name
    before = identity(plain(path))
    raw = stable(path, policy["file_bytes"])
    clean(raw)
    require(before == identity(plain(path)), "ARTIFACT_CHANGED", 5)
    return raw, c.fingerprint("artifact", [before, hash_bytes(raw)])


def pull(root: Path, digest: str, p: Record) -> Record:
    ref, kind, name, offset = p["reference"], p["kind"], p["name"], p["offset"]
    receipt = r.Receipt.load(root / ref["attempt_id"])
    sub = receipt.sub
    require(c.reference(sub) == ref and sub["runner"] == digest, "CONFLICT", 5)
    job = root / ("job-" + sub["attempt_id"])
    disk, d = context(job)
    require(disk == sub, "CONFLICT", 5)
    proof = proof_for(receipt.folder)
    require(proof, "LOG_UNAVAILABLE", 5)
    assert proof is not None
    wire.verify_proof(sub, d, proof)
    if kind == "artifact":
        require(receipt.events[-1]["kind"] == "exited", "ARTIFACT_DENIED", 5)
        raw, generation = artifact(job, proof, d["artifacts"], name)
        require(len(raw) <= p["ceiling"], "ARTIFACT_LIMIT", 5)
    else:
        path = receipt.folder / name
        generation = inode(path)
        require(generation == proof[name], "CONFLICT", 5)
        with path.open("rb") as stream:
            length = os.fstat(stream.fileno()).st_size
            require(length <= sub["spec"]["output_bytes"], "LOG_UNAVAILABLE", 5)
            raw = stream.read(length)
        require(len(raw) == length and inode(path) == generation, "TRUNCATED", 5)
    require(offset <= len(raw), "TRUNCATED", 5)
    chunk = raw[offset : offset + BLOCK]
    return dict(
        **p,
        generation=generation,
        size=len(raw),
        boot=r.boot(),
        prefix=hash_bytes(raw[: offset + len(chunk)]),
        sha256=hash_bytes(raw),
        block=wire.block(offset, chunk),
    )


def dispatch(root: Path, digest: str, op: str, p: Record) -> Record:
    if op == "put":
        return put(root, digest, p)
    if op == "pull":
        return pull(root, digest, p)
    if op == "hello":
        return {**r.dispatch(root, digest, op, p), "version": VERSION}
    attempt = p["attempt_id"]
    if op == "submit" and not os.path.lexists(root / attempt):
        job = root / ("job-" + attempt)
        sub, d = context(job)
        require(sub == p, "CONFLICT", 5)
        verify_work(job, d)
    status = r.dispatch(root, digest, op, p)
    return dict(**status, verified=proof_for(root / attempt))


def serve(root: Path, digest: str, raw: bytes) -> bytes:
    key, op = c.identifier(), "hello"
    try:
        msg = wire.parse(raw)
        key, op = msg["request_id"], msg["operation"]
        return wire.frame(key, op, dispatch(root, digest, op, msg["payload"]), reply=True)
    except Problem as exc:
        code = exc.code if exc.code in wire.ERRORS else "UNKNOWN"
    except OSError:
        code = "PERSISTENCE"
    except (KeyError, IndexError, TypeError, ValueError, RecursionError):
        code = "INVALID_MESSAGE"
    return wire.frame(key, op, {}, reply=True, error=code)


def main() -> None:
    if len(sys.argv) != 1:
        r.main()
        return
    os.umask(0o077)
    root = Path.home() / r.ROOT
    archive = Path(sys.argv[0])
    require(r.uid() != 0 and root.resolve(strict=True) == root, "UNSUPPORTED_RUNTIME", 5)
    r.private(root, directory=True)
    r.private(archive)
    digest = hash_bytes(stable(archive, 262144))
    require(archive == root / (digest + ".pyz"), "INCOMPATIBLE", 5)
    sys.stdout.buffer.write(serve(root, digest, sys.stdin.buffer.read(c.FRAME_LIMIT + 1)))
