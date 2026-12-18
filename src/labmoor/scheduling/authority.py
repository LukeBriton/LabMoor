"""Explicit per-Run CPU capability. A probe permit alone never authorizes execution."""

import re
from datetime import datetime, timedelta
from pathlib import Path

from .. import operation, state
from ..execution import bundle, controller, ledger
from ..execution import codec as c
from ..inventory import Host, inventory, local_path
from ..private import Record, decode, digest, encode, local_file, require
from ..snapshot import policy
from . import store

RUNNER = "aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604"


def production(plan: Record) -> None:
    job = plan["input"]["job"]
    require(
        plan["observation_source"] == "p01-cache"
        and plan["fixture"] is None
        and not any(
            job[k] for k in ("gpu_count", "gpu_uuids", "min_free_mib", "environment", "resources")
        )
        and not plan["selected"]["devices"],
        "UNSUPPORTED_BINDING",
        3,
    )
    require(plan["input_digest"] == digest(["queue-input-v1", plan["input"]]), "INPUT_CHANGED", 5)


def endpoint(home: Path, plan: Record) -> tuple[Host, str]:
    production(plan)
    target = plan["selected"]
    host = controller.target(home, target["host"])
    require(host.profile == target["profile"] and host.mode == target["mode"], "TARGET_CHANGED", 3)
    require(
        not local_path(host.identity_file).samefile(local_path(host.known_hosts)),
        "PROTECTED_FILE",
        3,
    )
    grant = state.permit(home, host)
    require(grant["scope"]["system"], "NOT_AUTHORIZED", 3)
    require(bundle.build(snapshot=True)["runner"] == RUNNER, "INCOMPATIBLE", 5)
    binding = controller.binding(home, host, RUNNER)
    require(digest([grant["binding"], binding]) == target["binding"], "TARGET_CHANGED", 3)
    return host, binding


def contract(home: Path, path: Path, plan: Record) -> Record:
    path = local_file(path).absolute()
    for host in inventory(home):
        for key in (host.identity_file, host.known_hosts):
            ref = local_path(key)
            require(not ref.exists() or not path.samefile(ref), "PROTECTED_FILE", 3)
    data = decode(policy.stable(path, 8192), "INVALID_CAPABILITY")
    c.fields(
        data,
        "host profile boot uid remote_home executable "
        "executable_sha256 runner artifacts connections",
    )
    h, binding = endpoint(home, plan)
    require(
        data["host"] == h.id and data["profile"] == h.profile and data["runner"] == RUNNER,
        "TARGET_CHANGED",
        3,
    )
    c.uuid(data["boot"])
    c.integer(data["uid"], 1, 2**32 - 2)
    c.path(data["remote_home"])
    c.path(data["executable"])
    require(re.fullmatch(r"/usr/bin/python3\.\d{2}", data["executable"]), "INVALID_CAPABILITY", 3)
    c.sha(data["executable_sha256"])
    c.integer(data["connections"], 1, 96)
    policy.policy(data["artifacts"])
    return dict(
        **data,
        binding=binding,
        run_id=plan["run_id"],
        queue_digest=store.plan_hash(plan),
        input_digest=plan["input_digest"],
        target=plan["selected"],
        seconds=30,
        output_bytes=65536,
        env={"OMP_NUM_THREADS": "1"},
        grace_seconds=2,
        escalate=False,
    )


def authorize(home: Path, run: str, path: Path) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        body = contract(home, path, plan)
        require(not item.get("grants") or body == item["contract"], "REPLAN_REQUIRED", 3)
        require(body["connections"] <= item.get("connection_limit", 96), "CONNECTION_LIMIT", 3)
        require(item["phase"] != "PREPARING", "ABORT_FIRST", 3)
        review = dict(
            contract=body,
            used=item.get("spent", 0),
            operator=ledger.actor(),
            grant_id=c.identifier(),
            created_at=c.now(),
        )
        review["expires_at"] = (
            datetime.fromisoformat(review["created_at"]) + timedelta(hours=1)
        ).isoformat()
    operation.confirm(
        encode(review).decode()
        + "\nConfirm site, account, host key, boot, HOME and interpreter evidence. "
        "One cooperative CPU child. Separate approval per operation. No budget reset.",
        "AUTHORIZE CPU " + run,
    )
    with store.transaction(home) as db:
        require(
            store.load(db, run) == (plan, item) and contract(home, path, plan) == body,
            "PREVIEW_CHANGED",
            3,
        )
        now = c.now()
        require(
            0
            <= (
                datetime.fromisoformat(now) - datetime.fromisoformat(review["created_at"])
            ).total_seconds()
            < 300,
            "APPROVAL_EXPIRED",
            3,
        )
        item.update(contract=body, spent=review["used"])
        item.setdefault("grants", []).append(dict(**review, approved_at=now))
        item.pop("preview", None)
        store.save(db, plan, item, "authorize-cpu")
        return review


def revoke(home: Path, run: str) -> Record:
    with store.transaction(home) as db:
        plan, item = store.load(db, run)
        require(item.get("grants"), "NOT_AUTHORIZED", 3)
        grant = item["grants"][-1]
        grant.setdefault("revoked_at", c.now())
        item.pop("preview", None)
        store.save(db, plan, item, "revoke-cpu")
        return dict(grant_id=grant["grant_id"], revoked_at=grant["revoked_at"])


def check(
    home: Path, plan: Record, item: Record, count: int, expected: str | None = None
) -> tuple[Host, Record]:
    production(plan)
    require(item.get("grants"), "NOT_AUTHORIZED", 3)
    grant = item["grants"][-1]
    body = item["contract"]
    require(
        "revoked_at" not in grant
        and grant["approved_at"] <= c.now() < grant["expires_at"]
        and grant["operator"] == ledger.actor()
        and (expected is None or expected == grant["grant_id"])
        and grant["contract"] == body
        and body["queue_digest"] == store.plan_hash(plan),
        "NOT_AUTHORIZED",
        3,
    )
    require(0 <= item["spent"] <= body["connections"] - count, "CONNECTION_LIMIT", 3)
    host, binding = endpoint(home, plan)
    require(binding == body["binding"], "TARGET_CHANGED", 3)
    return host, grant
