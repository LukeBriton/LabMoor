"""Local site review for a separate deployment. Never authorize recovery of a drifted one."""

from __future__ import annotations

import re
import sqlite3
import stat
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_hex

from .. import state
from ..execution import codec, controller, layout, ledger
from ..execution import evidence as legacy
from ..inventory import inventory
from ..private import Problem, Record, decode, digest, encode, require
from ..scheduling import planner, spec, store
from ..snapshot import policy
from . import (
    access,
    bindings,
    compatibility,
    connections,
    deployment,
    limits,
    offline,
    physical,
    planning,
    records,
    requalification,
    storage_budget,
    verification,
    workspace,
)
from . import protocol as wire

_USE = "research-readmission"
_PLAN = "host capacity_group binding bootstrap target node bytes survey version"
_REVIEW = "SITE_REVIEW_REQUIRED"
_INVALID = "READMISSION_EVIDENCE"
_MIN_FREE = 1024**3


@dataclass(frozen=True)
class Review:
    """Private, in-process install inputs. Only summary is suitable for a diagnostic view."""

    previous: Record
    item: Record
    saved: bool
    summary: Record
    scope: str
    authority: str

    @property
    def operations(self) -> list[str]:
        return ["hello"] if self.saved else ["install", "hello"]


def _authority(old: Record, site: str, scope: str) -> str:
    return wire.h("readmission-terminal-v1", [digest(old), site, scope])


def _survey(db: sqlite3.Connection, key: str, old: Record, target: Record) -> Record:
    """Recover the audited observation, including order when several share a UTC second."""
    wire.text(key, re.compile("[0-9a-f]{32}"))
    rows = db.execute(
        "SELECT o.rowid,o.at,o.digest,o.body,a.rowid,a.at FROM research_observations o "
        "JOIN audit a ON a.subject=o.id AND a.operation='research-survey' "
        "WHERE o.id=? AND o.host=? AND o.kind='survey' AND o.binding=? AND o.error IS NULL "
        "AND a.outcome='VERIFIED'",
        (key, old["host"], old["binding"]),
    ).fetchall()
    require(len(rows) == 1, "SURVEY_REQUIRED", 3)
    row, at, checksum, raw, order, audited = rows[0]
    data = decode(raw, _INVALID)
    codec.fields(data, "scope report")
    stamp = spec.timestamp(at)
    require(
        digest(data) == checksum
        and raw == encode(data)
        and data["scope"] == digest(target)
        and stamp <= spec.timestamp(audited) <= state.now()
        and db.execute(
            "SELECT count(*) FROM audit WHERE subject=? AND operation='research-survey'", (key,)
        ).fetchone()
        == (1,),
        "CORRUPT_OBSERVATION",
        5,
    )
    report = data["report"]
    codec.fields(report, "node storage resources environments catalog at")
    require(
        type(report["at"]) is int
        and abs(report["at"] - int(stamp.timestamp())) <= 90
        and report["resources"] == report["environments"] == {}
        and type(report["catalog"]) is dict
        and report["catalog"].keys() == target["catalog"].keys(),
        "INVALID_OBSERVATION",
        5,
    )
    for name, listing in report["catalog"].items():
        require(
            listing["ok"] is True and listing["result"]["physical"] == target["catalog"][name],
            "INVALID_OBSERVATION",
            5,
        )
    node = report["node"]
    codec.fields(node, "uid boot machine python pidfd system arch")
    codec.integer(node["uid"], 1, 2**32 - 2)
    codec.uuid(node["boot"])
    codec.sha(node["machine"])
    bindings.identity(node["python"], stat.S_IFREG)
    require(
        type(node["pidfd"]) is bool
        and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", node["arch"])
        and type(node["system"]) is list
        and len(node["system"]) == 3
        and all(type(x) is int and x >= 0 for x in node["system"])
        and node["system"] >= [3, 11, 0],
        "DEPLOYMENT_UNSUPPORTED",
        3,
    )
    return dict(
        id=key, at=at, order=order, row=row, audited=audited, report=report, digest=checksum
    )


def _path(report: Record, target: Record, cooperative: bool) -> Record:
    storage = report["storage"]
    require(storage["ok"] is True, "STORAGE_UNVERIFIED", 3)
    codec.fields(storage, "ok result")
    data = storage["result"]
    bindings.storage(target, target["root"], data)
    path = data["path"]
    uid = report["node"]["uid"]
    root = path["chain"][-1]
    require(
        data["owner"] is data["local"] is data["writable"] is True
        and root["identity"][2] == uid
        and root["identity"][4] & 0o300 == 0o300
        and root["mount"]["readonly"] is False
        and not path["aliases"]
        and data["free_bytes"] >= _MIN_FREE,
        "UNSAFE_STORAGE",
        3,
    )
    physical.assessed(path, cooperative, owner=uid)
    mounts: dict[int, tuple[int, Record]] = {}
    for level in path["chain"]:
        mount = level["mount"]
        descriptor = (level["identity"][0], mount)
        require(
            mount["id"] and mounts.setdefault(mount["id"], descriptor) == descriptor,
            "MOUNT_CHAIN_CHANGED",
            3,
        )
    return dict(path)


def _compare(before: Record, after: Record, target: Record, old: Record, out: Record) -> None:
    prior, current = before["report"], after["report"]
    node = current["node"]
    installed = old["target"]
    require(encode(prior["node"]) == encode(old["node"]), "DEPLOYMENT_CHANGED", 3)
    changes = out["changes"]
    for field in prior["node"]:
        if encode(prior["node"][field]) != encode(node[field]):
            changes.append(field.upper() + "_CHANGED")
    reboot = set(changes) == {"BOOT_CHANGED", "MACHINE_CHANGED"}
    require(not set(changes) - {"BOOT_CHANGED", "MACHINE_CHANGED"}, "NODE_REVIEW_REQUIRED", 3)
    first, last = (_path(r, target, installed["cooperative"]) for r in (prior, current))
    require(digest(first) == installed["storage"], "DEPLOYMENT_CHANGED", 3)
    # A split or merge is a mount topology change even if the source hash still matches.
    mapping: dict[int, int] = {}
    inverse: dict[int, int] = {}
    for left, right in zip(first["chain"], last["chain"], strict=True):
        a, b = left["mount"]["id"], right["mount"]["id"]
        require(
            a and b and mapping.setdefault(a, b) == b and inverse.setdefault(b, a) == a,
            "MOUNT_CHAIN_CHANGED",
            3,
        )
        if a != b:
            out["mount_id_changes"] += 1
        if encode(dict(left, mount=dict(left["mount"], id=b))) != encode(right):
            changes.append("STORAGE_CHANGED")
            raise Problem("STORAGE_CHANGED", 3)
    if out["mount_id_changes"]:
        changes.append("MOUNT_ID_CHANGED")
    require(reboot, "NODE_REVIEW_REQUIRED", 3)


def _installations(db: sqlite3.Connection) -> dict[str, Record]:
    """Check the host column against the stored plan before filtering by capacity."""
    items = {}
    for key, host, phase, stamp, raw in db.execute(
        "SELECT id,host,state,digest,body FROM research_deployments ORDER BY rowid"
    ):
        item = decode(raw, _INVALID)
        wire.text(key, wire.TARGET)
        if "capacity_group" in item:
            codec.sha(item["capacity_group"])
        else:
            require(item["version"] == deployment.LEGACY, _INVALID, 5)
        codec.uuid(item["node"]["boot"])
        require(
            item["host"] == host
            and item["target"]["folder"] == key
            and digest(item) == stamp
            and encode(item) == raw
            and "state" not in item,
            "DEPLOYMENT_CHANGED",
            3,
        )
        items[key] = dict(item, state=phase)
    # Transport intents share the install operation name but have a call id as subject.
    audited = [
        row[0]
        for row in db.execute(
            "SELECT subject FROM audit WHERE operation='research-install' AND outcome='IN_FLIGHT'"
        )
    ]
    require(len(audited) == len(items) and set(audited) == items.keys(), _INVALID, 5)
    return items


def _group(home: Path, item: Record) -> str:
    """Early 3.1 installs predate capacity_group. Resolve only the original bound endpoint."""
    if "capacity_group" in item:
        return str(item["capacity_group"])
    require(item["version"] == deployment.LEGACY, _INVALID, 5)
    host = controller.target(home, item["host"])
    require(
        item["binding"] == access.endpoint(home, host) and item["target"]["account"] == host.user,
        "IDENTITY_INVALIDATED",
        3,
    )
    return spec.capacity_group(host.address)


def _proof(db: sqlite3.Connection, home: Path, item: Record) -> tuple[int, int]:
    fields = _PLAN if "capacity_group" in item else _PLAN.replace(" capacity_group", "")
    codec.fields(item, fields + " state proof installed_at")
    target = item["target"]
    codec.fields(target, "account node root storage folder runner cooperative")
    codec.fields(item["proof"], "binding directory archive bytes")
    codec.timestamp(item["installed_at"])
    require(
        item["bootstrap"] == digest(deployment.command())
        and deployment.supported(item)
        and type(target["cooperative"]) is bool
        and type(item["bytes"]) is int
        and type(item["proof"]["bytes"]) is int,
        "DEPLOYMENT_CHANGED",
        3,
    )
    verification.archive(home, item)
    for field, mode in (("directory", stat.S_IFDIR | 0o700), ("archive", stat.S_IFREG | 0o600)):
        meta = item["proof"][field]
        bindings.identity(meta, stat.S_IFMT(mode))
        require(meta[2] == item["node"]["uid"] and meta[4] == mode, _INVALID, 5)
    events = db.execute(
        "SELECT rowid,operation,outcome,at FROM audit WHERE subject=? "
        "AND operation IN ('research-install','research-handshake') ORDER BY rowid",
        (target["folder"],),
    ).fetchall()
    require(
        [r[1:3] for r in events[:2]]
        == [("research-install", "IN_FLIGHT"), ("research-install", "INSTALLED")]
        and all(r[1:3] == ("research-handshake", "VERIFIED") for r in events[2:])
        and item["state"] == ("VERIFIED" if len(events) > 2 else "INSTALLED")
        and events[0][3] <= item["installed_at"] <= events[1][3]
        and spec.timestamp(events[-1][3]) <= state.now(),
        _INVALID,
        5,
    )
    return events[0][0], events[-1][0]


def _idle(
    db: sqlite3.Connection,
    home: Path,
    items: dict[str, Record],
    related: set[str],
    old: Record,
    template: Record,
    pending: str | None,
) -> str:
    """Replay evidence before distinguishing terminal history from live capacity."""
    name, group = old["host"], _group(home, old)
    groups = {key: _group(home, item) for key, item in items.items()}
    boots = {old["node"]["boot"], template["node"]["boot"]}
    holds = store.reservations(db, "p01-cache")
    require(
        not any(planner.local_holds(holds, name, group, boot) for boot in boots),
        "DEPLOYMENT_BUSY",
        3,
    )
    require(
        not db.execute(
            "SELECT 1 FROM audit a LEFT JOIN queue_runs q ON q.id=a.subject "
            "WHERE a.operation='queue/enqueue' AND q.id IS NULL LIMIT 1"
        ).fetchone(),
        "QUEUE_LEDGER_CONFLICT",
        5,
    )
    history = []
    costs = limits.installed(db, {k for k in related if k != pending})
    if offline.optional(db, "research_runs", "research-reserve"):
        for run in records.keys(db):
            plan, entry = records.load(db, run)
            key = plan["deployment"]
            require(key in items and key != pending, "DEPLOYMENT_CHANGED", 3)
            item = items[key]
            deployment.association(plan, item)
            require(plan["capacity_group"] == groups[key], "DEPLOYMENT_CHANGED", 3)
            if key in related:
                require(entry["phase"] in records.DONE, "DEPLOYMENT_BUSY", 3)
                if "refusal" in entry:
                    verification.archived_refusal(home, db, plan, entry)
                else:
                    verification.approval(db, home, entry, item)
                    verification.preflight(entry, plan["contract"])
                    require(
                        entry["phase"] == "NOT_SENT"
                        or entry["status"]["execution"] == entry["phase"],
                        _INVALID,
                        5,
                    )
                if entry["phase"] != "NOT_SENT":
                    costs.append(limits.charge(plan, entry))
                history.append(digest(entry))
    # Earlier direct and snapshot runs need not own a queue reservation.
    names = {h.id.lower() for h in inventory(home) if spec.capacity_group(h.address) == group}
    names.update(items[k]["host"].lower() for k in related)
    for (key,) in db.execute("SELECT id FROM runs ORDER BY rowid"):
        sub, saved = ledger.load_current(db, key)
        receipt = saved["receipt"]
        if saved.get("local_fixture"):
            continue
        if (
            sub["spec"]["host"].lower() in names
            or saved.get("boot_expected") in boots
            or (receipt and receipt["boot"] in boots)
        ):
            require(
                receipt
                and saved["execution"] in legacy.TERMINAL
                and legacy.observation(sub, receipt)["execution"] == saved["execution"],
                "DEPLOYMENT_BUSY",
                3,
            )
            history.append(digest([sub, saved]))
    storage = limits.storage_totals(costs)["storage"]
    policies = storage_budget.history(db)
    limit = storage_budget.resolve(policies, name, old["binding"], group, boots)
    require(
        storage + template["bytes"] + limits.INSTALL_OVERHEAD <= limit,
        "STORAGE_BUDGET",
        3,
    )
    revision = storage_budget.revision(policies, name, group, boots)
    return digest([history, storage, limit, revision, limits.INSTALL_OVERHEAD])


def _grant_audit(db: sqlite3.Connection, key: str, grant: Record) -> int:
    rows = db.execute(
        "SELECT rowid,at,outcome FROM audit WHERE subject=? AND operation='research-authority'",
        (key,),
    ).fetchall()
    require(
        len(rows) == 1
        and rows[0][2] == digest(grant)
        and grant["issued"] <= rows[0][1] < grant["expires"]
        and spec.timestamp(rows[0][1]) <= state.now(),
        "APPROVAL_MISMATCH",
        3,
    )
    return int(rows[0][0])


def _uses(db: sqlite3.Connection, old: Record, since: int) -> list[Record]:
    """Each consumed declaration changes the next review, including a failed hello."""
    result = []
    rows = db.execute(
        "SELECT a.rowid,a.at,a.subject,a.outcome,g.digest,g.body,g.revoked FROM audit a "
        "LEFT JOIN research_grants g ON g.id=a.subject "
        "WHERE a.operation=? AND a.rowid>? ORDER BY a.rowid",
        (_USE, since),
    )
    for order, at, key, site, stamp, raw, revoked in rows:
        require(raw, _INVALID, 5)
        grant = decode(raw, _INVALID)
        require(digest(grant) == stamp, _INVALID, 5)
        if grant["host"] != old["host"]:
            continue
        codec.sha(site)
        if revoked is not None:
            require(
                at <= revoked
                and spec.timestamp(revoked) <= state.now()
                and db.execute(
                    "SELECT outcome FROM audit WHERE subject=? AND operation='research-revoke' "
                    "AND rowid>?",
                    (key, order),
                ).fetchall()
                == [("REVOKED",)],
                _INVALID,
                5,
            )
        require(
            grant["operator"] == ledger.actor()
            and grant["binding"] == old["binding"]
            and grant["policy"] == "research-v1"
            and grant["recovery"] is None
            and grant["actions"] in (["hello"], ["hello", "install"])
            and grant["authority"] == _authority(old, site, grant["scope"])
            and grant["issued"] <= at < grant["expires"]
            and since < _grant_audit(db, key, grant) < order,
            _INVALID,
            5,
        )
        result.append(dict(order=order, key=key, site=site, grant=grant, revoked=revoked))
    return result


def _calls(db: sqlite3.Connection, use: Record, expected: list[str]) -> None:
    grant = use["grant"]
    rows = db.execute(
        "SELECT id,grant_id,intent,outcome,finished FROM research_calls "
        "WHERE grant_id=? ORDER BY rowid LIMIT 3",
        (use["key"],),
    ).fetchall()
    require(len(rows) == len(expected), _INVALID, 5)
    for row, op in zip(rows, expected, strict=True):
        status, start, end = connections.point(db, grant["host"], row)
        intent = decode(row[2])
        require(
            status == "OK"
            and intent["operation"] == op
            and intent["binding"] == grant["binding"]
            and intent["scope"] == grant["scope"]
            and grant["issued"] <= start <= end < grant["expires"]
            and db.execute(
                "SELECT 1 FROM audit WHERE subject=? AND operation=? AND rowid>?",
                (row[0], "research-" + op, use["order"]),
            ).fetchone(),
            _INVALID,
            5,
        )


def _candidate(
    db: sqlite3.Connection,
    home: Path,
    old: Record,
    profile: Record,
    template: Record,
    candidate: Record,
    uses: list[Record],
    latest: Record,
) -> None:
    """Only the exact independent installation created under this association can resume."""
    first, _ = _proof(db, home, candidate)
    target = candidate["target"]
    installed = _survey(db, candidate["survey"], old, profile["target"])
    expected = dict(
        template, survey=installed["id"], target=dict(template["target"], folder=target["folder"])
    )
    require(
        installed["order"] < first
        and installed["order"] <= latest["order"]
        and encode(installed["report"]["node"]) == encode(template["node"])
        and digest(_path(installed["report"], profile["target"], target["cooperative"]))
        == target["storage"]
        and encode({k: candidate[k] for k in _PLAN.split()}) == encode(expected)
        and candidate["proof"]["directory"][:2] != old["proof"]["directory"][:2]
        and candidate["proof"]["archive"][:2] != old["proof"]["archive"][:2],
        "DEPLOYMENT_CHANGED",
        3,
    )
    prior = [
        u
        for u in uses
        if u["grant"]["scope"] == wire.h("install", expected)
        and u["grant"]["actions"] == ["hello", "install"]
        and installed["order"] < u["order"] < first
    ]
    require(len(prior) == 1, "DEPLOYMENT_REVIEW_REQUIRED", 3)
    # A lost handshake is retryable. An install without its own positive result is not.
    install = prior[0]
    row = db.execute(
        "SELECT id,grant_id,intent,outcome,finished FROM research_calls "
        "WHERE grant_id=? ORDER BY rowid LIMIT 1",
        (install["key"],),
    ).fetchone()
    require(row and connections.point(db, old["host"], row)[0] == "OK", _INVALID, 5)
    intent = decode(row[2])
    require(
        intent["operation"] == "install"
        and intent["scope"] == install["grant"]["scope"]
        and intent["binding"] == old["binding"],
        _INVALID,
        5,
    )


def _confirmed(
    db: sqlite3.Connection,
    home: Path,
    review: Review,
    result: Record,
    candidate: Record | None,
    uses: list[Record],
) -> Record | None:
    require(uses and candidate and encode(result) == encode(candidate), _REVIEW, 3)
    use = uses.pop()
    key = result["target"]["folder"]
    require(
        use["site"] == review.summary["digest"]
        and use["revoked"] is None
        and use["grant"]["authority"] == review.authority
        and result["state"] == "VERIFIED"
        and db.execute(
            "SELECT outcome FROM audit WHERE operation='research-handshake' "
            "AND subject=? AND rowid>?",
            (key, use["order"]),
        ).fetchall()
        == [("VERIFIED",)],
        _INVALID,
        5,
    )
    access.check(
        db, home, controller.target(home, result["host"]), use["key"], "hello", review.scope
    )
    _calls(db, use, review.operations)
    if review.saved:
        require(encode(dict(review.item, state="VERIFIED")) == encode(result), _REVIEW, 3)
        return review.item
    require(encode({k: result[k] for k in _PLAN.split()}) == encode(review.item), _REVIEW, 3)
    return None


def _assess(
    db: sqlite3.Connection,
    home: Path,
    name: str,
    profile: Record,
    out: Record,
    *,
    completed: tuple[Review, Record] | None = None,
) -> tuple[Record, Record, Record | None]:
    layout.writable(db, ledger.actor())  # Validates the existing schema and actors with SELECTs.
    require(encode(workspace.host_profile(home, name)) == encode(profile), "ASSOCIATION_CHANGED", 3)
    target = profile["target"]
    require(profile["install"], "RUNNER_MISSING", 3)
    require(
        not (target["aliases"] or target["environments"] or target["resources"]),
        "INPUT_REVIEW_REQUIRED",
        3,
    )
    registration = db.execute(
        "SELECT rowid,at,outcome FROM audit WHERE operation='research-hosts' AND subject=? "
        "ORDER BY rowid DESC LIMIT 1",
        (name,),
    ).fetchone()
    require(
        registration
        and registration[2] == digest(profile)
        and spec.timestamp(registration[1]) <= state.now(),
        "ASSOCIATION_CHANGED",
        3,
    )
    items = _installations(db)
    key = profile["install"]
    require(key in items, "DEPLOYMENT_MISSING", 3)
    old = items[key]
    host = deployment.original(home, old)
    group = spec.capacity_group(host.address)
    require(
        old["host"] == name
        and old["binding"] == profile["binding"]
        and _group(home, old) == group
        and old["target"]["account"] == host.user
        and old["target"]["root"] == target["root"],
        "DEPLOYMENT_CHANGED",
        3,
    )
    first, verified = _proof(db, home, old)
    before = _survey(db, old["survey"], old, target)
    latest = access.latest(db, name, "survey")
    require(latest and latest["error"] is None, "SURVEY_REQUIRED", 3)
    assert latest
    after = _survey(db, latest["id"], old, target)
    require(
        before["order"] < first < verified < registration[0] < after["order"]
        and before["row"] < after["row"]
        and before["at"] <= old["installed_at"] <= registration[1] <= after["at"]
        and not db.execute(
            "SELECT 1 FROM audit a LEFT JOIN research_observations o ON a.subject=o.id "
            "LEFT JOIN research_calls c ON c.id=a.subject "
            "WHERE a.operation='research-survey' AND a.rowid>? "
            "AND (o.host=? OR c.host=? OR (o.id IS NULL AND c.id IS NULL)) LIMIT 1",
            (after["order"], name, name),
        ).fetchone(),
        "SURVEY_REQUIRED",
        3,
    )
    sampled = datetime.fromtimestamp(after["report"]["at"], UTC)
    expires = min(spec.timestamp(after["at"]), sampled) + timedelta(seconds=planning.SURVEY_AGE)
    out.update(survey_at=after["at"], expires=expires.isoformat())
    _compare(before, after, target, old, out)
    require(state.now() < expires, "SURVEY_STALE", 3)
    require(requalification.conflicts(db, old), "DEPLOYMENT_DRIFT_REQUIRED", 3)
    report = after["report"]
    node = report["node"]
    boots = {old["node"]["boot"], node["boot"]}
    package = deployment.archive()
    template = dict(
        host=name,
        binding=profile["binding"],
        capacity_group=group,
        bootstrap=old["bootstrap"],
        node=node,
        survey=after["id"],
        version=wire.VERSION,
        bytes=len(package),
        target=dict(
            old["target"],
            folder=None,
            runner=policy.hash_bytes(package),
            node=digest(node),
            storage=digest(report["storage"]["result"]["path"]),
        ),
    )
    related = {
        k
        for k, v in items.items()
        if v["host"].lower() == name.lower()
        or _group(home, v) == group
        or v["node"]["boot"] in boots
    }
    pending = None
    uses = _uses(db, old, registration[0])
    for k in sorted(related - {key}):
        other = items[k]
        if other["host"] == name and other["node"]["boot"] == node["boot"]:
            require(pending is None, "DEPLOYMENT_REVIEW_REQUIRED", 3)
            require(other["state"] in ("INSTALLED", "VERIFIED"), "INSTALL_UNCONFIRMED", 3)
            _candidate(db, home, old, profile, template, other, uses, after)
            pending = k
            continue
        require(other["state"] == "VERIFIED", "INSTALL_UNCONFIRMED", 3)
        _, end = _proof(db, home, other)
        if other["host"].lower() == name.lower():
            require(
                other["host"] == name
                and other["binding"] == old["binding"]
                and end < first
                and _group(home, other) == group
                and other["target"]["root"] == target["root"]
                and other["target"]["account"] == host.user,
                "DEPLOYMENT_REVIEW_REQUIRED",
                3,
            )
    saved = items[pending] if pending else None
    if not saved:
        require(
            all(
                not db.execute(
                    "SELECT 1 FROM research_calls WHERE grant_id=?", (u["key"],)
                ).fetchone()
                for u in uses
            ),
            "INSTALL_UNCONFIRMED",
            3,
        )
    if completed:
        saved = _confirmed(db, home, *completed, saved, uses)
    require(all(u["revoked"] for u in uses), "DEPLOYMENT_REVIEW_REQUIRED", 3)
    history = _idle(db, home, items, related, old, template, pending)
    out.update(
        retry=saved is not None,
        cooperative=old["target"]["cooperative"],
        previous_version=old["version"],
        version=wire.VERSION,
    )
    stamp = wire.h(
        "site-readmission-v1",
        [
            compatibility.identity(home),
            profile,
            registration,
            old,
            before,
            after,
            template,
            [items[k] for k in sorted(related - {pending})],
            history,
            saved,
            uses,
            planning.SURVEY_AGE,
            _MIN_FREE,
            out,
        ],
    )
    require(
        not any(u["site"] == stamp for u in uses) and state.now() < expires,
        _REVIEW,
        3,
    )
    out.update(eligible=True, digest=stamp)
    return old, template, saved


def _blank() -> Record:
    return dict(
        eligible=False,
        error=None,
        changes=[],
        mount_id_changes=0,
        digest=None,
        survey_at=None,
        expires=None,
        retry=False,
        cooperative=None,
        previous_version=None,
        version=wire.VERSION,
    )


def diagnose(db: sqlite3.Connection, home: Path, name: str, profile: Record) -> Record:
    """Read one snapshot. No writes, contacts, raw identifiers or remote error strings."""
    out = _blank()
    try:
        _assess(db, home.absolute(), name, profile, out)
    except (*verification.DAMAGED, sqlite3.Error, StopIteration) as exc:
        out["error"] = exc.code if isinstance(exc, (Problem, physical.Refused)) else _INVALID
    return out


def _build(
    db: sqlite3.Connection,
    home: Path,
    name: str,
    profile: Record,
    cooperative: bool,
    site_review: str,
    *,
    prior: Review | None = None,
    result: Record | None = None,
) -> Review:
    summary = _blank()
    completed = (prior, result) if prior is not None and result is not None else None
    try:
        old, template, saved = _assess(db, home, name, profile, summary, completed=completed)
        require(
            type(site_review) is str
            and site_review == summary["digest"]
            and cooperative is summary["cooperative"],
            _REVIEW,
            3,
        )
        if saved:
            item = saved
            scope = digest(item)
        else:
            folder = prior.item["target"]["folder"] if prior else "lm3-" + token_hex(16)
            wire.text(folder, wire.TARGET)
            if not completed:
                require(
                    not db.execute(
                        "SELECT 1 FROM research_deployments WHERE id=?", (folder,)
                    ).fetchone(),
                    "INSTALL_ALREADY_ATTEMPTED",
                    3,
                )
            item = dict(template, target=dict(template["target"], folder=folder))
            scope = wire.h("install", item)
        return Review(old, item, bool(saved), summary, scope, _authority(old, site_review, scope))
    except Problem:
        raise
    except (*verification.DAMAGED, StopIteration) as exc:
        raise Problem(_INVALID, 5) from exc


def prepare(home: Path, name: str, profile: Record, cooperative: bool, site_review: str) -> Review:
    """Require the complete independently reviewed digest. This does not issue authority."""
    with offline.calls(home) as db:
        return _build(db, home.absolute(), name, profile, cooperative, site_review)


def _check(db: sqlite3.Connection, home: Path, review: Review, result: Record | None) -> None:
    name = review.previous["host"]
    expected = _build(
        db,
        home,
        name,
        workspace.host_profile(home, name),
        review.previous["target"]["cooperative"],
        review.summary["digest"],
        prior=review,
        result=result,
    )
    require(encode(vars(expected)) == encode(vars(review)), _REVIEW, 3)


def recheck(home: Path, review: Review, *, result: Record | None = None) -> None:
    """Called after the manual confirmation, then with the verified result before association."""
    with offline.calls(home) as db:
        _check(db, home.absolute(), review, result)


def consume(home: Path, review: Review, key: str) -> None:
    """Under access.writer, after confirmation and grant creation, before the first call."""
    home = home.absolute()
    with ledger.transaction(home) as db:
        _check(db, home, review, None)
        host = controller.target(home, review.previous["host"])
        grant = access.check(
            db,
            home,
            host,
            key,
            review.operations[0],
            review.scope,
            seconds=35 if review.saved else 125,
        )
        _grant_audit(db, key, grant)
        require(
            grant["actions"] == sorted(review.operations)
            and grant["authority"] == review.authority
            and grant["recovery"] is None
            and grant["issued"] >= review.summary["survey_at"]
            and grant["expires"] <= review.summary["expires"]
            and spec.timestamp(grant["expires"]) - spec.timestamp(grant["issued"])
            <= timedelta(minutes=5)
            and not db.execute("SELECT 1 FROM research_calls WHERE grant_id=?", (key,)).fetchone()
            and not db.execute(
                "SELECT 1 FROM audit WHERE operation=? AND (subject=? OR outcome=?)",
                (_USE, key, review.summary["digest"]),
            ).fetchone(),
            "APPROVAL_MISMATCH",
            3,
        )
        ledger.audit(db, key, _USE, review.summary["digest"])
