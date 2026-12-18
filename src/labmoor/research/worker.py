"""Typed v3 dispatch from a verified, independently versioned archive."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from pathlib import Path

from ..execution import codec, runtime
from ..private import Problem, Record, digest, require
from . import admission, physical, receipts
from . import protocol as wire
from .receipts import Receipt


def hello(target: Record, proof: Record, node: Record) -> Record:
    return dict(
        version=wire.VERSION,
        capabilities=wire.CAPABILITIES,
        node=node,
        deployment=digest(target),
        proof=digest(proof),
        runner=target["runner"],
        limits=dict(
            source=wire.SOURCE,
            seconds=wire.RUN_LIMIT,
            stream=wire.STREAM,
            chunk=wire.CHUNK,
            artifact=wire.ARTIFACT,
        ),
    )


def launch(receipt: Receipt, archive: int, claim: str) -> None:
    executable = f"/proc/self/fd/{archive}"
    child = subprocess.Popen(
        [sys.executable, "-I", "-S", "-B", executable, receipt.sub["attempt"]],
        pass_fds=(archive,),
        start_new_session=True,
        close_fds=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=dict(PATH="/usr/bin:/bin", LC_ALL="C.UTF-8"),
    )
    assert child.stdin
    with child.stdin:
        child.stdin.write(claim.encode("ascii"))
        child.stdin.flush()


def submit(target: Record, node: Record, archive: int, body: Record) -> Receipt:
    codec.fields(body, "submission source")
    sub = body["submission"]
    wire.submission(sub)
    require(
        sub["contract"]["deployment"] == digest(target) and sub["contract"]["node"] == digest(node),
        "DEPLOYMENT_CHANGED",
        5,
    )
    folder = Path.cwd() / sub["attempt"]
    if os.path.lexists(folder):
        old = Receipt.load(folder)
        require(old.sub == sub, "CONFLICT", 5)
        return old
    source = wire.unb64(body["source"], wire.SOURCE)
    manifest = sub["contract"]["inputs"]["manifest"]
    wire.unpack(manifest, source)
    require(sub["expires"] > codec.now(), "APPROVAL_EXPIRED", 3)
    admission.check(target, sub["contract"])
    claim = secrets.token_hex(32)
    folder.mkdir(mode=0o700)
    runtime.sync(folder.parent)
    receipt = Receipt(folder, target, node, sub, wire.h("claim", claim), [])
    receipt.append("accepted", uid=node["uid"], boot=node["boot"])
    try:
        receipts.save_source(folder, manifest, source)
    except (OSError, Problem):
        receipt.append("rejected", code="SOURCE_PUBLICATION")
        return receipt
    # Anything after this point could involve a live supervisor. Never reject or respawn.
    launch(receipt, archive, claim)
    return receipt


def dispatch(target: Record, proof: Record, node: Record, archive: int, msg: Record) -> Record:
    op = wire.operation(msg)
    if op == "hello":
        return hello(target, proof, node)
    body = msg["body"]
    if op == "preflight":
        codec.fields(body, "contract")
        facts, _ = admission.check(target, body["contract"])
        return dict(contract=wire.h("contract", body["contract"]), observed=facts)
    if op == "submit":
        return submit(target, node, archive, body).status()
    codec.fields(body, "ref reads" if op == "read" else "ref")
    ref = body["ref"]
    wire.reference_fields(ref)
    receipt = Receipt.load(Path.cwd() / ref["attempt"])
    require(
        receipt.node == node and receipt.target == target and ref == wire.reference(receipt.sub),
        "CONFLICT",
        5,
    )
    if op == "cancel":
        receipt.cancel()
    if op == "read":
        reads = body["reads"]
        wire.check(type(reads) is list and 1 <= len(reads) <= 3)
        chunks = [receipts.span(receipt, x) for x in reads]
        wire.check(len({chunk["name"] for chunk in chunks}) == len(chunks))
        return dict(status=receipt.status(), chunks=chunks)
    return receipt.status()


def serve(target: Record, proof: Record, node: Record, archive: int, raw: bytes) -> bytes:
    os.umask(0o077)
    try:
        msg = wire.parse(raw, wire.REQUEST)
        op = wire.operation(msg)
        wire.check(op == "submit" or len(raw) <= wire.CONTROL)
    except (Problem, ValueError, TypeError, KeyError):
        return b""
    try:
        result = dispatch(target, proof, node, archive, msg)
        return wire.reply(msg, result)
    except (Problem, physical.Refused) as exc:
        return wire.reply(msg, dict(code=exc.code), ok=False)
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError):
        return wire.reply(msg, dict(code="UNAVAILABLE"), ok=False)
