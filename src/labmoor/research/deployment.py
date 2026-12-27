"""Reproducible Runner archive, exclusive install and version-specific SSH gateway."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from pathlib import Path
from secrets import token_hex

from ..execution import codec, controller, ledger
from ..inventory import Host
from ..private import Problem, Record, decode, digest, encode, require
from ..scheduling import spec
from ..snapshot import policy
from . import access, bootstrap, physical, requalification, survey, worker
from . import protocol as wire

LEGACY = "research-3.1"
LEGACY_SHA = "98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547"
MULTICORE = "research-3.2"
BOUNDED = (LEGACY, MULTICORE)
FROZEN = {
    wire.DUAL: "405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc",
    wire.SHARING: "1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf",
    LEGACY: LEGACY_SHA,
    MULTICORE: "528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e",
}
CPU_LIMITS = {
    LEGACY: 2,
    MULTICORE: wire.CPU_MAX,
    wire.SHARING: wire.CPU_MAX,
    wire.DUAL: wire.CPU_MAX,
    wire.VERSION: wire.CPU_MAX,
}
GPU_LIMITS = {
    **dict.fromkeys(BOUNDED + (wire.SHARING,), 1),
    wire.DUAL: 2,
    wire.VERSION: wire.GPU_MAX,
}
MEMORY_LIMITS = {
    version: wire.LEGACY_MEMORY if version in FROZEN else wire.MEMORY_MAX for version in CPU_LIMITS
}
TIME_LIMITS = {
    LEGACY: wire.LEGACY_SECONDS,
    MULTICORE: wire.LEGACY_SECONDS,
    wire.SHARING: None,
    wire.DUAL: None,
    wire.VERSION: None,
}

MODULES = (
    "private",
    "_probe",
    "execution/codec",
    "execution/evidence",
    "execution/runtime",
    "snapshot/policy",
    "research/admission",
    "research/evidence",
    "research/physical",
    "research/protocol",
    "research/receipts",
    "research/supervision",
    "research/worker",
)


def archive(version: str = wire.VERSION) -> bytes:
    require(version in CPU_LIMITS, "RUNNER_CHANGED", 3)
    root = Path(__file__).parent.parent
    child = root / "research" / ("frozen33/entry.py.txt" if version in FROZEN else "entry.py")
    if version == wire.DUAL:
        child = root / "research" / "frozen34/entry.py.txt"
    files = {
        "__main__.py": "from labmoor.research.supervision import main\nmain()\n",
        "labmoor/__init__.py": "",
        "labmoor/execution/__init__.py": "",
        "labmoor/snapshot/__init__.py": "",
        "labmoor/research/__init__.py": "",
        "entry.py": child.read_text(encoding="utf-8"),
    }
    for module in MODULES:
        path = root / (module + ".py")
        # Read the original sources as data. Never import a historical Runner locally.
        if version == wire.DUAL:
            if module in {"research/protocol", "research/admission", "research/evidence"}:
                path = path.parent / "frozen34" / (path.name + ".txt")
        elif version in FROZEN and module in {
            "research/admission",
            "research/evidence",
            "research/protocol",
            "research/supervision",
        }:
            frozen = "frozen32" if version in BOUNDED else "frozen33"
            path = path.parent / frozen / (path.name + ".txt")
        files["labmoor/" + module + ".py"] = path.read_text(encoding="utf-8")
    if version == LEGACY:
        # The complete 3.1 archive must reproduce its frozen digest, including whitespace.
        name = "labmoor/research/protocol.py"
        files[name] = (
            files[name]
            .replace('VERSION = "research-3.2"\nCPU_MAX = 2**20', 'VERSION = "research-3.1"')
            .replace('CAPABILITIES.append("cpu-capacity")\n', "")
            .replace('integer(spec["cpu"], 1, CPU_MAX)', 'integer(spec["cpu"], 1, 2)')
        )
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as bundle:
        for name, source in files.items():
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o600 << 16
            bundle.writestr(entry, source.encode())
    require(data.tell() <= 524288, "BUNDLE_LIMIT", 5)
    if version in FROZEN:
        require(policy.hash_bytes(data.getvalue()) == FROZEN[version], "RECOVERY_FILES_CHANGED", 5)
    return data.getvalue()


def supported(install: Record, current: str | None = None) -> bool:
    version = install["version"]
    if version in FROZEN:
        return bool(install["target"]["runner"] == FROZEN[version])
    return bool(
        version == wire.VERSION
        and install["target"]["runner"] == (current or policy.hash_bytes(archive()))
    )


def hello(install: Record) -> Record:
    expected = worker.hello(install["target"], install["proof"], install["node"])
    version = install["version"]
    if version in FROZEN:
        expected["limits"].update(stream=wire.LEGACY_STREAM, artifact=wire.LEGACY_ARTIFACT)
    if version in (wire.SHARING, wire.DUAL):
        end = -1 if version == wire.DUAL else -2
        expected.update(version=version, capabilities=wire.CAPABILITIES[:end])
    if version in BOUNDED:
        features = ["direct-python", "prefix", "cuda-uuid", "indexed-output", "incremental-read"]
        if version == MULTICORE:
            features.append("cpu-capacity")
        expected.update(version=version, capabilities=features)
        expected["limits"]["seconds"] = wire.LEGACY_SECONDS
    return expected


def command() -> str:
    program = Path(physical.__file__).read_text(encoding="utf-8")
    program += "\n" + Path(bootstrap.__file__).read_text(encoding="utf-8")
    return survey.fixed(program + "\nboot_main()\n")


def header(op: str, target: Record, proof: Record | None) -> bytes:
    wire.text(target["folder"], wire.TARGET)
    codec.sha(target["runner"])
    return wire.frame(dict(op=op, target=target, proof=digest(proof) if proof else None), 4096)


def verified(raw: bytes) -> None:
    if len(raw) <= 512:
        reply = wire.parse(raw)
        if "refused" in reply:
            wire.text(reply["refused"], wire.CODE)
            raise Problem("BOOT_" + reply["refused"], 5)


def rpc(
    home: Path,
    host: Host,
    install: Record,
    grant: str,
    scope: str,
    op: str,
    body: Record,
    *,
    attempt: str | None = None,
) -> Record:
    target = install["target"]
    require(supported(install), "RUNNER_CHANGED", 3)
    require(
        install["host"] == host.id
        and install["binding"] == access.endpoint(home, host)
        and install["bootstrap"] == digest(command()),
        "IDENTITY_INVALIDATED",
        3,
    )
    msg = wire.request(op, body)
    payload = header("rpc", target, install["proof"]) + wire.frame(
        msg, wire.REQUEST if op == "submit" else wire.CONTROL
    )
    raw = access.exchange(
        home,
        host,
        grant,
        op,
        scope,
        command(),
        payload,
        attempt=attempt,
        timeout=90 if op in ("read", "submit") else 35,
    )
    verified(raw)
    result = wire.response(msg, raw)
    if op == "hello":
        expected = hello(install)
        require(encode(result) == encode(expected), "HANDSHAKE_MISMATCH", 5)
    return result


def table(db: sqlite3.Connection) -> None:
    ledger.ensure(db, "research_deployments")


def load(db: sqlite3.Connection, key: str) -> Record:
    table(db)
    row = db.execute(
        "SELECT state,digest,body FROM research_deployments WHERE id=?", (key,)
    ).fetchone()
    require(row, "DEPLOYMENT_MISSING", 3)
    data = decode(row[2])
    require(row[1] == digest(data) and data["target"]["folder"] == key, "DEPLOYMENT_CHANGED", 3)
    return dict(data, state=row[0])


def installations(db: sqlite3.Connection) -> dict[str, Record]:
    """Check the host column against the stored plan before filtering by capacity."""
    items = {}
    for key, host, phase, stamp, raw in db.execute(
        "SELECT id,host,state,digest,body FROM research_deployments ORDER BY rowid"
    ):
        item = decode(raw, "DEPLOYMENT_CHANGED")
        wire.text(key, wire.TARGET)
        if "capacity_group" in item:
            codec.sha(item["capacity_group"])
        else:
            require(item["version"] == LEGACY, "DEPLOYMENT_CHANGED", 5)
        codec.uuid(item["node"]["boot"])
        codec.integer(item["bytes"], 1, 524288)
        require(
            item["host"] == host
            and phase in ("IN_FLIGHT", "INSTALLED", "VERIFIED")
            and item["target"]["folder"] == key
            and digest(item) == stamp
            and encode(item) == raw
            and "state" not in item,
            "DEPLOYMENT_CHANGED",
            3,
        )
        items[key] = dict(item, state=phase)
    # Transport intents share the install operation name but have a call id as subject.
    audited = db.execute(
        "SELECT subject,actor FROM audit WHERE operation='research-install' AND outcome='IN_FLIGHT'"
    ).fetchall()
    actor = ledger.actor()
    require(
        len(audited) == len(items) and set(audited) == {(key, actor) for key in items},
        "DEPLOYMENT_CHANGED",
        5,
    )
    return items


def bound_group(home: Path, item: Record) -> str:
    """Resolve the capacity group of the original account and endpoint, without SSH."""
    host = controller.target(home, item["host"])
    require(
        item["binding"] == access.endpoint(home, host) and item["target"]["account"] == host.user,
        "IDENTITY_INVALIDATED",
        3,
    )
    return spec.capacity_group(host.address)


def association(plan: Record, item: Record) -> None:
    contract = plan["contract"]
    require(
        contract["inputs"]["cpu"] <= CPU_LIMITS.get(item["version"], 0)
        and contract["inputs"]["memory_mib"] <= MEMORY_LIMITS[item["version"]]
        and contract.get("runner") == (None if item["version"] in BOUNDED else item["version"])
        and plan["placement"]["devices"] == [card["uuid"] for card in wire.cards(contract["gpu"])]
        and len(plan["placement"]["devices"]) <= GPU_LIMITS[item["version"]]
        and plan["node"] == item["node"]
        and plan["placement"]["host"] == item["host"]
        and plan["deployment"] == item["target"]["folder"]
        and contract["placement"] == wire.h("placement", plan["placement"])
        and contract["deployment"] == digest(item["target"])
        and contract["node"] == digest(item["node"]),
        "DEPLOYMENT_CHANGED",
        3,
    )


def original(home: Path, item: Record) -> Host:
    """Check the original deployment independently of any later project association."""
    host = controller.target(home, item["host"])
    require(item["state"] == "VERIFIED", "DEPLOYMENT_CHANGED", 3)
    require(item["binding"] == access.endpoint(home, host), "IDENTITY_INVALIDATED", 3)
    require(
        supported(item) and item["bootstrap"] == digest(command()),
        "RUNNER_CHANGED",
        3,
    )
    return host


def recovery_target(home: Path, db: sqlite3.Connection, item: Record) -> Host:
    host = original(home, item)
    requalification.require_original(db, item)
    return host


def preview(
    home: Path, host: Host, *, cooperative: bool = False, version: str = wire.VERSION
) -> Record:
    binding = access.endpoint(home, host)
    with access.transaction(home) as db:
        observation = access.latest(db, host.id, "survey")
    require(
        observation and not observation["error"] and observation["binding"] == binding,
        "SURVEY_REQUIRED",
        3,
    )
    assert observation
    data = observation["body"]["report"]
    node = data["node"]
    require(node["system"] >= [3, 11, 0] and data["storage"]["ok"], "DEPLOYMENT_UNSUPPORTED", 3)
    storage = data["storage"]["result"]
    root = storage["path"]
    require(
        storage["owner"]
        and storage["writable"]
        and storage["local"]
        and storage["free_bytes"] >= 1024**3
        and not root["aliases"],
        "UNSAFE_STORAGE",
        3,
    )
    try:
        physical.assessed(root, cooperative, owner=node["uid"])
    except physical.Refused as exc:
        raise Problem(exc.code, 3) from exc
    package = archive(version)
    target = dict(
        account=host.user,
        node=digest(node),
        root=root["physical"],
        storage=digest(root),
        folder="lm3-" + token_hex(16),
        runner=policy.hash_bytes(package),
        cooperative=cooperative,
    )
    return dict(
        host=host.id,
        capacity_group=spec.capacity_group(host.address),
        binding=binding,
        bootstrap=digest(command()),
        target=target,
        node=node,
        bytes=len(package),
        survey=observation["id"],
        version=version,
    )


def deploy(home: Path, host: Host, plan: Record, grant: str) -> Record:
    """One shot only. Missing installation acknowledgements remain recorded, never retried."""
    from . import limits

    package = archive(plan["version"])
    key = plan["target"]["folder"]
    scope = wire.h("install", plan)
    expected = preview(
        home, host, cooperative=plan["target"]["cooperative"], version=plan["version"]
    )
    expected["target"]["folder"] = key
    require(encode(expected) == encode(plan), "DEPLOYMENT_CHANGED", 3)
    payload = header("install", plan["target"], None) + package
    with access.transaction(home) as db:
        table(db)
        authority = access.check(db, home, host, grant, "install", scope, seconds=90)
        require(
            not db.execute("SELECT id FROM research_deployments WHERE id=?", (key,)).fetchone(),
            "INSTALL_ALREADY_ATTEMPTED",
            3,
        )
        limits.admit_install(db, plan, authority, home=home)
        db.execute(
            "INSERT INTO research_deployments VALUES(?,?,?,?,?)",
            (key, host.id, "IN_FLIGHT", digest(plan), encode(plan)),
        )
        ledger.audit(db, key, "research-install", "IN_FLIGHT")
    raw = access.exchange(home, host, grant, "install", scope, command(), payload, timeout=90)
    verified(raw)
    reply = wire.parse(raw)
    codec.fields(reply, "installed")
    proof = reply["installed"]
    codec.fields(proof, "binding directory archive bytes")
    require(
        proof["binding"] == digest(plan["target"]) and proof["bytes"] == len(package),
        "INSTALL_MISMATCH",
        5,
    )
    for name in ("directory", "archive"):
        identity = proof[name]
        require(
            type(identity) is list
            and len(identity) == 5
            and all(type(v) is int for v in identity)
            and identity[2] == plan["node"]["uid"]
            and identity[4] & 0o077 == 0,
            "INSTALL_MISMATCH",
            5,
        )
    saved = dict(plan, proof=proof, installed_at=codec.now())
    with access.transaction(home) as db:
        db.execute(
            "UPDATE research_deployments SET state=?,digest=?,body=? WHERE id=?",
            ("INSTALLED", digest(saved), encode(saved), key),
        )
        ledger.audit(db, key, "research-install", "INSTALLED")
    folder = policy.folder(home.absolute(), "research", "archives")
    policy.publish(folder / (plan["target"]["runner"] + ".pyz"), package)
    return qualify(home, host, key, grant, scope)


def qualify(home: Path, host: Host, key: str, grant: str, scope: str) -> Record:
    with access.transaction(home) as db:
        saved = load(db, key)
    require(saved["state"] in ("INSTALLED", "VERIFIED"), "INSTALL_UNCONFIRMED", 5)
    rpc(home, host, saved, grant, scope, "hello", {})
    with access.transaction(home) as db:
        db.execute("UPDATE research_deployments SET state='VERIFIED' WHERE id=?", (key,))
        ledger.audit(db, key, "research-handshake", "VERIFIED")
        return load(db, key)
