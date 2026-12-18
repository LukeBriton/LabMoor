"""Incremental raw logs and terminal, exact-name artifacts. No execution transitions."""

import json
import os
from collections.abc import Callable
from pathlib import Path

from .. import operation
from ..execution import codec as c
from ..execution import controller, ledger
from ..private import Problem, Record, encode, require
from . import wire
from .policy import BLOCK, FILE, clean, durable, folder, hash_bytes, publish, stable

Fetch = Callable[[Record], Record]
STREAMS = ("stdout", "stderr")


def request(sub: Record, kind: str, name: str, offset: int, ceiling: int = FILE) -> Record:
    data = dict(reference=c.reference(sub), kind=kind, name=name, offset=offset)
    if kind == "artifact":
        data["ceiling"] = ceiling
    return data


def checked(part: Record, req: Record, limit: int) -> bytes:
    c.fields(
        part,
        "reference kind name offset generation size boot prefix sha256 block"
        + (" ceiling" if req["kind"] == "artifact" else ""),
    )
    c.uuid(part["boot"])
    for key in ("generation", "prefix", "sha256"):
        c.sha(part[key])
    c.integer(part["size"], 0, min(limit, req.get("ceiling", limit)))
    require(encode({k: part[k] for k in req}) == encode(req), "GAP", 5)
    try:
        return wire.unpack_block(part["block"], req["offset"], part["size"])
    except ValueError as exc:
        raise Problem("CONFLICT", 5) from exc


def location(home: Path, sub: Record) -> Path:
    return folder(home.absolute(), "results", sub["run_id"], sub["attempt_id"])


def append(path: Path, old: Record, chunk: bytes, part: Record) -> None:
    offset = old["offset"]
    existing = stable(path, offset + BLOCK) if os.path.lexists(path) else b""
    require(len(existing) >= offset, "GAP", 5)
    prefix, tail = existing[:offset], existing[offset:]
    require(hash_bytes(prefix) == old["sha256"] and chunk.startswith(tail), "CONFLICT", 5)
    require(hash_bytes(prefix + chunk) == part["prefix"], "CONFLICT", 5)
    if offset + len(chunk) == part["size"]:
        require(part["prefix"] == part["sha256"], "CONFLICT", 5)
    # A previous crash may have left a matching partial or full uncommitted tail.
    with path.open("ab") as stream:
        require(stream.tell() == len(existing), "CONFLICT", 5)
        stream.write(chunk[len(tail) :])
        stream.flush()
        os.fsync(stream.fileno())
    durable(path.parent)
    require(stable(path, offset + len(chunk)) == prefix + chunk, "CONFLICT", 5)


def save_log(home: Path, sub: Record, state: Record, name: str, part: Record) -> bool:
    streams = state["streams"]
    old = streams.get(name, dict(offset=0, sha256=hash_bytes(b"")))
    offset = old["offset"]
    req = request(sub, "log", name, offset)
    chunk = checked(part, req, sub["spec"]["output_bytes"])
    require(
        part["generation"] == state["verified"][name] == old.get("generation", part["generation"]),
        "CONFLICT",
        5,
    )
    size = part["size"]
    require(size >= old.get("size", 0), "TRUNCATED", 5)
    if size == old.get("size"):
        require(part["sha256"] == old["remote_sha256"], "CONFLICT", 5)
    output = state.get("output", {})
    end = output.get(name + "_bytes")
    if end is not None:
        require(size == end, "TRUNCATED" if size < end else "CONFLICT", 5)
    path = location(home, sub) / name
    append(path, old, chunk, part)
    cursor = offset + len(chunk)
    done = cursor == end and not state.get("output_error")
    truncated = output.get(name + "_truncated", False)
    status = "TRUNCATED" if truncated else "COMPLETE" if done else "PARTIAL"
    streams[name] = dict(
        offset=cursor,
        size=size,
        generation=part["generation"],
        sha256=part["prefix"],
        remote_sha256=part["sha256"],
        synced_at=c.now(),
        end=end,
        saved_complete=done,
        status=status,
        path=str(path),
        truncated=truncated,
    )
    state["logs_synced"] = all(streams.get(k, {}).get("status") == "COMPLETE" for k in STREAMS)
    return bool(cursor == size)


def commit_log(home: Path, run: str, name: str, part: Record) -> bool:
    with ledger.transaction(home) as db:
        sub, state = ledger.load(db, run)
        ledger.standalone(state)
        done = save_log(home, sub, state, name, part)
        status = state["streams"][name]["status"]
        db.execute("UPDATE runs SET state=? WHERE id=?", (encode(state), run))
        ledger.audit(db, run, "sync/" + name, status)
        return done


def read_artifact(
    sub: Record, p: Record, name: str, fetch: Fetch, used: int = 0
) -> tuple[bytes, Record]:
    require(name in p["paths"], "ARTIFACT_DENIED", 5)
    body = bytearray()
    stamp = None
    for _ in range((p["file_bytes"] + BLOCK - 1) // BLOCK):
        req = request(
            sub, "artifact", name, len(body), min(p["file_bytes"], p["total_bytes"] - used)
        )
        part = fetch(req)
        body.extend(checked(part, req, p["file_bytes"]))
        current = {key: part[key] for key in ("generation", "sha256", "size")}
        require(not stamp or stamp == current, "ARTIFACT_CHANGED", 5)
        stamp = current
        require(hash_bytes(body) == part["prefix"], "CONFLICT", 5)
        if len(body) == part["size"]:
            break
    require(
        stamp and len(body) == stamp["size"] and hash_bytes(body) == stamp["sha256"],
        "ARTIFACT_CHANGED",
        5,
    )
    assert stamp is not None
    clean(bytes(body))
    # Require a fresh observation even for an artifact that fit in one response.
    seal = request(sub, "artifact", name, len(body), len(body))
    last = fetch(seal)
    require(
        all(last.get(k) == v for k, v in stamp.items())
        and not checked(last, seal, p["file_bytes"])
        and last["prefix"] == stamp["sha256"],
        "ARTIFACT_CHANGED",
        5,
    )
    return bytes(body), stamp


def save_artifact(
    home: Path, sub: Record, state: Record, p: Record, name: str, body: bytes, stamp: Record
) -> None:
    saved = state["artifacts"]
    previous = saved.get(name, {})
    require(
        not previous or all(previous.get(k) == v for k, v in stamp.items()),
        "ARTIFACT_CHANGED",
        5,
    )
    size = sum(item["size"] for key, item in saved.items() if key != name) + len(body)
    require(size <= p["total_bytes"], "ARTIFACT_LIMIT", 5)
    parts = name.split("/")
    path = folder(location(home, sub), "artifacts", *parts[:-1]) / parts[-1]
    publish(path, bytes(body))
    require(stable(path, len(body)) == body, "CONFLICT", 5)
    saved[name] = dict(**stamp, path=str(path), synced_at=c.now(), status="VERIFIED")


def retrieve(home: Path, sub: Record, p: Record, name: str, fetch: Fetch, used: int = 0) -> int:
    body, stamp = read_artifact(sub, p, name, fetch, used)
    run = sub["run_id"]
    with ledger.transaction(home) as db:
        _, state = ledger.load(db, run)
        ledger.standalone(state)
        save_artifact(home, sub, state, p, name, body, stamp)
        db.execute("UPDATE runs SET state=? WHERE id=?", (encode(state), run))
        ledger.audit(db, run, "artifacts/" + name, "VERIFIED")
    return len(body)


def mark_failed(state: Record, action: str, name: str, code: str) -> None:
    state["retrieval_error"] = dict(operation=action, name=name, at=c.now(), code=code)
    if action == "sync":
        state["logs_synced"] = False
        for key in [name] if name else STREAMS:
            cursor = state["streams"].setdefault(key, dict(offset=0, sha256=hash_bytes(b"")))
            cursor.update(
                status=code if code in ("GAP", "TRUNCATED", "CONFLICT") else "UNAVAILABLE",
                saved_complete=False,
            )


def failure(home: Path, run: str, action: str, name: str, code: str) -> None:
    with ledger.transaction(home) as db:
        _, state = ledger.load(db, run)
        ledger.standalone(state)
        mark_failed(state, action, name, code)
        db.execute("UPDATE runs SET state=? WHERE id=?", (encode(state), run))
        ledger.audit(db, run, action, code)


def synchronize(home: Path, run: str, action: str, blocks: int = 4) -> tuple[Record, int]:
    sub, state = ledger.read_run(home, run)
    ledger.standalone(state)
    c.integer(blocks, 1, 16)
    require("workflow" in state and state["verified"], "RECONCILE_SNAPSHOT_FIRST", 3)
    p = state["workflow"]["artifacts"]
    logs = action == "sync"
    if logs:
        count = 2 * blocks
    else:
        require(action == "artifacts" and state.get("output") and p["paths"], "ARTIFACT_DENIED", 3)
        count = len(p["paths"]) * (1 + (p["file_bytes"] + BLOCK - 1) // BLOCK)
    spec = sub["spec"]
    review = dict(
        operation=action,
        **c.reference(sub),
        host=spec["host"],
        binding=sub["binding"],
        runner=sub["runner"],
        connections=1 + count,
        selection=STREAMS if logs else p,
        bytes=BLOCK * count if logs else p["total_bytes"],
    )
    operation.confirm(
        json.dumps(review) + "\nApprove this bounded download to private results.",
        action.upper() + " " + run,
    )
    ledger.intent(home, run, action)
    name = ""
    try:
        host = controller.target(home, spec["host"])
        hello = controller._hello(home, host, sub["binding"], sub["runner"], snapshot=True)
        require(hello["uid"] == spec["uid"], "IDENTITY_MISMATCH", 3)

        def fetch(req: Record) -> Record:
            result = controller._exchange(
                home, host, sub["binding"], sub["runner"], "pull", req, snapshot=True
            )
            require(result.get("boot") == hello["boot"], "BOOT_CHANGED", 5)
            return result

        if logs:
            for name in STREAMS:
                for _ in range(blocks):
                    _, current = ledger.read_run(home, run)
                    offset = current["streams"].get(name, {}).get("offset", 0)
                    part = fetch(request(sub, "log", name, offset))
                    if commit_log(home, run, name, part):
                        break
        else:
            used = 0
            for name in p["paths"]:
                used += retrieve(home, sub, p, name, fetch, used)
        with ledger.transaction(home) as db:
            _, current = ledger.load(db, run)
            if current.get("retrieval_error", {}).get("operation") == action:
                current.pop("retrieval_error", None)
            db.execute("UPDATE runs SET state=? WHERE id=?", (encode(current), run))
            ledger.audit(db, run, action, "OK")
    except (Problem, OSError, ValueError) as exc:
        problem = exc if isinstance(exc, Problem) else Problem("LOCAL_IO", 5)
        failure(home, run, action, name, problem.code)
        return dict(
            run=ledger.view(home, run),
            error=dict(
                code=problem.code,
                retryable=False,
                message="Check local storage and source identity before another pull.",
            ),
        ), problem.status
    return dict(run=ledger.view(home, run)), 0


def summary(home: Path, run: str) -> Record:
    view = ledger.view(home, run)
    d = view.pop("workflow", None)
    if d:
        root = home.absolute() / "results" / run / view["attempt_id"]
        for name, stream in view["streams"].items():
            require(name in STREAMS, "CONFLICT", 5)
            try:
                content = stable(root / name, stream["offset"] + BLOCK)
                require(
                    len(content) == stream["offset"] and hash_bytes(content) == stream["sha256"],
                    "CONFLICT",
                    5,
                )
            except (Problem, OSError):
                stream.update(status="LOCAL_UNVERIFIED", saved_complete=False)
                view["logs_synced"] = False
        for name, item in view["artifacts"].items():
            require(name in d["artifacts"]["paths"], "CONFLICT", 5)
            try:
                content = stable(root / "artifacts" / name, item["size"])
                require(
                    len(content) == item["size"] and hash_bytes(content) == item["sha256"],
                    "CONFLICT",
                    5,
                )
            except (Problem, OSError):
                item.update(status="LOCAL_UNVERIFIED")
        view.update(
            snapshot=d["snapshot"],
            entry=d["entry"],
            files=len(d["manifest"]["files"]),
            source_bytes=d["manifest"]["bytes"],
            expected_artifacts=d["artifacts"]["paths"],
        )
    return dict(run=view)
