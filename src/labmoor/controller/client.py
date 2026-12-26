"""Signed, bounded loopback calls. No proxy resolution, credential in argv or redirects."""

from __future__ import annotations

import hmac
import http.client
import os
import time
from pathlib import Path

from ..private import Problem, Record, decode, encode, require
from ..snapshot import policy
from . import API, SHARE_SCHEMA, identity
from .identity import OPERATOR, Root, fields, identifier, new_id, number

PATH = "/controller/1"
MAX_FRAME = 131072


def sign(key: bytes, direction: str, body: Record) -> str:
    return hmac.digest(key, encode([API, direction, body]), "sha256").hex()


def authentic(key: bytes, direction: str, body: Record, proof: object) -> bool:
    return (
        isinstance(proof, str)
        and proof.isascii()
        and hmac.compare_digest(sign(key, direction, body), proof)
    )


def endpoint(root: Root) -> Record:
    path = root.home / "runtime.json"
    require(os.path.lexists(path), "SERVICE_UNAVAILABLE", 4)
    identity.private(path)
    data = decode(policy.stable(path, 4096))
    fields(data, "api controller instance port started pid build launch")
    require(data["api"] == API and data["controller"] == root.id, "INCOMPATIBLE", 3)
    identifier(data["instance"])
    number(data["port"], 1024, 65535)
    return data


def exchange(root: Root, address: Record, actor: str, action: str, args: Record) -> Record:
    key = root.key(actor)
    body = dict(
        api=API,
        controller=root.id,
        instance=address["instance"],
        actor=actor,
        nonce=new_id(),
        issued=int(time.time()),
        action=action,
        args=args,
    )
    proof = sign(key, "request", body)
    raw = encode(dict(body=body, proof=proof))
    require(len(raw) <= MAX_FRAME, "REQUEST_LIMIT")
    conn = http.client.HTTPConnection("127.0.0.1", address["port"], timeout=8)
    try:
        conn.request("POST", PATH, raw, {"Content-Type": "application/json", "X-LabMoor": "ipc"})
        response = conn.getresponse()
        data = response.read(MAX_FRAME + 1)
        require(response.status == 200 and len(data) <= MAX_FRAME, "SERVICE_UNAVAILABLE", 4)
        packet = decode(data)
    finally:
        conn.close()
    fields(packet, "body proof")
    reply = packet["body"]
    require(
        type(reply) is dict
        and authentic(key, "response", reply, packet["proof"])
        and reply.get("request") == proof,
        "INVALID_RESPONSE",
        4,
    )
    if "error" in reply:
        raise Problem(reply["error"], reply["status"])
    require(type(reply.get("result")) is dict, "INVALID_RESPONSE", 4)
    return dict(reply["result"])


def call(home: Path, action: str, args: Record, *, grant: str | None = None) -> Record:
    actor = OPERATOR if grant is None else identifier(grant)
    try:
        root = identity.load(home, accept_previous=grant is not None)
        require(root.schema >= SHARE_SCHEMA, "INCOMPATIBLE", 3)
        result = exchange(root, endpoint(root), actor, action, args)
        if grant is not None and action == "health":
            version = result.get("schema")
            require(type(version) is int and version == root.schema, "INCOMPATIBLE", 3)
        return result
    except (OSError, http.client.HTTPException, RecursionError, OverflowError) as exc:
        raise Problem("SERVICE_UNAVAILABLE", 4) from exc
