"""One local writer transaction per decision. Never hold the database across SSH."""

import os
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from ..private import Problem, Record, decode, encode, local_file, require
from ..private import digest as checksum
from ..snapshot import policy, wire
from ..snapshot.policy import BLOCK
from . import layout
from .codec import fingerprint, identifier, now, reference, validate_submission
from .evidence import TERMINAL, observation


def ensure(db: sqlite3.Connection, *tables: str) -> None:
    for name in tables:
        definition = layout.TABLES[name]
        db.execute(f"CREATE TABLE IF NOT EXISTS {name} {definition}")


def actor() -> str:
    if sys.platform == "win32":
        from .._winstate import token_state

        return fingerprint("operator", token_state().operator)
    return fingerprint("operator", os.getuid())


def audit(db: sqlite3.Connection, key: str, op: str, outcome: str) -> None:
    db.execute("INSERT INTO audit VALUES(?,?,?,?,?)", (now(), actor(), key, op, outcome))


@contextmanager
def _write(path: Path) -> Iterator[sqlite3.Connection]:
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=10)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise Problem("LEDGER_UNAVAILABLE", 5) from exc


def _initialize(root: Path) -> None:
    """Publish a committed empty ledger before the first operation can roll back."""
    with tempfile.TemporaryDirectory(prefix=".lm-", dir=root.parent) as folder:
        staged = Path(folder) / "db"
        staged.mkdir(mode=0o700)
        path = staged / "ledger.sqlite3"
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        with _write(path) as db:
            ensure(db, *layout.BASE)
            db.execute(f"PRAGMA user_version={layout.VERSION}")
        policy.durable(staged)
        if os.path.lexists(root):
            return
        try:
            # A completed directory is nonempty, so a concurrent winner cannot be replaced.
            staged.rename(root)
        except OSError:
            if not os.path.lexists(root):
                raise
        else:
            policy.durable(root.parent)


def database(home: Path) -> Path:
    """Only a first use can create the ledger. Losing a file must not reset history."""
    home = local_file(home).absolute()
    require(".." not in home.parts, "INVALID_ROOT", 3)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    policy.tree(home)
    root = home / "execution"
    path = root / "ledger.sqlite3"
    if not os.path.lexists(root):
        retained = ("archives", "snapshots", "downloads", "shares", "studies", "backups")
        research = home / "research"
        if os.path.lexists(research):
            policy.plain(research, directory=True)
        require(
            not any(os.path.lexists(research / key) for key in retained) or os.path.lexists(root),
            "LEDGER_MISSING",
            3,
        )
        _initialize(root)
    policy.plain(root, directory=True)
    require(os.path.lexists(path), "LEDGER_MISSING", 3)
    info = policy.plain(path)
    if sys.platform != "win32":
        for item in (root.stat(), info):
            require(item.st_uid == os.getuid() and item.st_mode & 0o077 == 0, "UNSAFE_LEDGER", 3)
    return path


@contextmanager
def transaction(home: Path) -> Iterator[sqlite3.Connection]:
    with _write(database(home)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        require(version != 0, "LEDGER_SCHEMA", 3)
        require(version == layout.VERSION, "LEDGER_VERSION", 5)
        layout.writable(db, actor())
        yield db


def save(home: Path, source: Path, plan: Record) -> Record:
    with transaction(home) as db:
        digest = fingerprint("plan", plan)
        db.execute(
            "INSERT INTO plans VALUES(?,?,?,?)",
            (plan["plan_id"], digest, str(source.absolute()), encode(plan)),
        )
        audit(db, plan["plan_id"], "preview", digest)
    return dict(plan=plan, plan_digest=digest)


def preview(home: Path, key: str, confirm: str) -> tuple[Record, Path, str | None]:
    with transaction(home) as db:
        row = db.execute("SELECT body,source,digest FROM plans WHERE id=?", (key,)).fetchone()
        require(row, "UNKNOWN_PLAN")
        plan = decode(row[0])
        require(confirm == row[2] == fingerprint("plan", plan), "APPROVAL_MISMATCH", 3)
        prior = db.execute("SELECT id FROM runs WHERE plan=?", (key,)).fetchone()
    return plan, Path(row[1]), prior[0] if prior else None


def check_frames(sub: Record, descriptor: Record) -> None:
    """Exercise the production encoder before spending approval or creating a Run."""
    key = sub["attempt_id"]  # Same encoded width as every fresh request UUID.
    wire.frame(key, "hello", {})
    wire.frame(key, "submit", sub)
    full, tail = divmod(descriptor["manifest"]["bytes"], BLOCK)
    # Base64 and hex never need JSON escaping. The last full block has the
    # widest full-block offset. The final partial block can have one more digit.
    for offset, length in (((full - 1) * BLOCK, BLOCK if full else 0), (full * BLOCK, tail)):
        if length:
            block = wire.block(offset, bytes(length))
            wire.frame(key, "put", dict(submission=sub, descriptor=descriptor, block=block))


def consume(home: Path, plan: Record, confirm: str) -> tuple[str, bool]:
    key = plan["plan_id"]
    with transaction(home) as db:
        row = db.execute("SELECT digest,body FROM plans WHERE id=?", (key,)).fetchone()
        require(
            row and confirm == row[0] == fingerprint("plan", plan) and encode(plan) == row[1],
            "APPROVAL_MISMATCH",
            3,
        )
        prior = db.execute("SELECT id FROM runs WHERE plan=?", (key,)).fetchone()
        if prior:
            return prior[0], False
        require(plan["mode"] in ("snapshot", "existing"), "LOCAL_FIXTURE_ONLY", 3)
        approval, sub, state = build_intent(plan, confirm)
        run = sub["run_id"]
        db.execute(
            "INSERT INTO runs VALUES(?,?,?,?,?,?)",
            (run, sub["attempt_id"], key, encode(approval), encode(sub), encode(state)),
        )
        audit(db, run, approval["action"], "INTENT")
        return run, True


def build_intent(plan: Record, confirm: str) -> tuple[Record, Record, Record]:
    require(fingerprint("plan", plan) == confirm, "APPROVAL_MISMATCH", 3)
    at = now()
    require(plan["created_at"] <= at < plan["expires_at"], "APPROVAL_EXPIRED", 3)
    require(plan["operator"] == actor(), "APPROVAL_MISMATCH", 3)
    approval = dict(
        approval_id=identifier(),
        operator=plan["operator"],
        plan_digest=confirm,
        consumed_at=at,
        generation=1,
        host=plan["spec"]["host"],
        expires_at=plan["expires_at"],
        action="submit",
    )
    snapshot = plan["mode"] in ("snapshot", "queue-fixture", "queue-cpu")
    if snapshot:
        approval.update(action="freeze-upload-submit", connections=plan["connections"])
    if plan["mode"] == "queue-fixture":
        approval["action"] = "local-fixture"
    run = plan["run_id"] if snapshot else identifier()
    sub: Record = dict(
        run_id=run,
        attempt_id=plan["attempt_id"] if snapshot else identifier(),
        approval_id=approval["approval_id"],
        plan_digest=confirm,
        binding=plan["binding"],
        runner=plan["runner"],
        input_digest=plan["input_digest"],
        spec=plan["spec"],
        expires_at=plan["expires_at"],
    )
    sub["submission_digest"] = fingerprint("submission", sub)
    validate_submission(sub)
    state: Record = dict(
        execution="UNKNOWN",
        control="NONE",
        observed_at=None,
        observation="NEVER_OBSERVED",
        reason="SUBMISSION_UNCONFIRMED",
        receipt=None,
        cursor=0,
        logs_synced=False,
    )
    if snapshot:
        wire.verify_launch(sub, plan["descriptor"])
        check_frames(sub, plan["descriptor"])
        state.update(workflow=plan["descriptor"], verified=None, streams={}, artifacts={})
    return approval, sub, state


def load(db: sqlite3.Connection, run: str) -> tuple[Record, Record]:
    sub, state = load_current(db, run)
    if state.get("local_fixture") or state.get("queue_cpu"):
        from ..scheduling import store

        store.load(db, run)
    return sub, state


def load_current(db: sqlite3.Connection, run: str) -> tuple[Record, Record]:
    """Validate the active execution row. Queue readers also check the entire lineage."""
    row = db.execute(
        "SELECT submission,state,approval,body FROM runs JOIN plans ON runs.plan=plans.id "
        "WHERE runs.id=?",
        (run,),
    ).fetchone()
    require(row, "UNKNOWN_RUN")
    sub, state, approval, plan = map(decode, row)
    validate_submission(sub)
    fixture = plan.get("mode") == "queue-fixture"
    require(state.get("local_fixture", False) is fixture, "CONFLICT", 5)
    cpu = plan.get("mode") == "queue-cpu"
    require(state.get("queue_cpu", False) is cpu, "CONFLICT", 5)
    if fixture or cpu or plan.get("mode") == "snapshot":
        require(
            plan.get("protocol") == 2
            and state.get("workflow") == plan["descriptor"]
            and plan["run_id"] == run
            and plan["attempt_id"] == sub["attempt_id"]
            and approval.get("action") == ("local-fixture" if fixture else "freeze-upload-submit"),
            "CONFLICT",
            5,
        )
        wire.verify_launch(sub, plan["descriptor"])
        if state.get("verified") is not None:
            wire.verify_proof(sub, plan["descriptor"], state["verified"])
    else:
        require(
            plan.get("mode") == "existing"
            and "workflow" not in state
            and approval.get("action") == "submit",
            "CONFLICT",
            5,
        )
    require(
        sub["run_id"] == run
        and approval.get("approval_id") == sub["approval_id"]
        and approval.get("plan_digest") == sub["plan_digest"] == fingerprint("plan", plan)
        and approval.get("operator") == plan.get("operator")
        and all(
            plan.get(key) == sub[key]
            for key in ("binding", "runner", "input_digest", "spec", "expires_at")
        ),
        "CONFLICT",
        5,
    )
    require(plan.get("operator") == actor(), "OPERATOR_MISMATCH", 3)
    if fixture or cpu:
        row = db.execute("SELECT digest,body FROM queue_runs WHERE id=?", (run,)).fetchone()
        require(row, "QUEUE_LEDGER_CONFLICT", 5)
        item = decode(row[1])
        linked = [a for a in item.get("attempts", []) if "intent" in a]
        require(
            checksum(item) == row[0]
            and item.get("run_id") == run
            and linked
            and linked[-1]["attempt_id"] == sub["attempt_id"]
            and linked[-1]["intent"]["record_digest"] == checksum([approval, sub, state])
            and linked[-1]["intent"]["submission_digest"] == sub["submission_digest"]
            and linked[-1]["binding"] == plan["reservation"],
            "QUEUE_LEDGER_CONFLICT",
            5,
        )
    return sub, state


def read_run(home: Path, run: str) -> tuple[Record, Record]:
    with transaction(home) as db:
        return load(db, run)


def view(home: Path, run: str, *, events: bool = False) -> Record:
    return render(*read_run(home, run), events=events)


def render(sub: Record, state: Record, *, events: bool = False) -> Record:
    state = state.copy()
    receipt = state.pop("receipt")
    if state["observation"] == "FRESH":
        age = (
            datetime.fromisoformat(now()) - datetime.fromisoformat(state["observed_at"])
        ).total_seconds()
        if not 0 <= age < 60:
            state["observation"] = "STALE"
    result = dict(**reference(sub), host=sub["spec"]["host"], **state)
    if events:
        result["events"] = receipt["events"] if receipt else []
        result["observed_boot"] = receipt["boot"] if receipt else None
    return result


def runs(home: Path) -> list[Record]:
    with transaction(home) as db:
        keys = [row[0] for row in db.execute("SELECT id FROM runs ORDER BY rowid DESC")]
    return [view(home, key) for key in keys]


def standalone(state: Record) -> None:
    require(not state.get("local_fixture"), "LOCAL_FIXTURE_ONLY", 3)
    require(not state.get("queue_cpu"), "QUEUE_CONTROL_REQUIRED", 3)


def intent(home: Path, run: str, op: str) -> None:
    with transaction(home) as db:
        _, state = load(db, run)
        standalone(state)
        if op == "cancel":
            require(
                state["execution"] == "RUNNING"
                and state["control"] == "NONE"
                and state["observation"] == "FRESH"
                and 0
                <= (
                    datetime.fromisoformat(now()) - datetime.fromisoformat(state["observed_at"])
                ).total_seconds()
                < 60,
                "RECONCILE_FIRST",
                3,
            )
            state["control"] = "CANCEL_REQUESTED"
            db.execute("UPDATE runs SET state=? WHERE id=?", (encode(state), run))
        audit(db, run, op, "INTENT")


def failure(home: Path, run: str, op: str, code: str) -> None:
    with transaction(home) as db:
        _, state = load(db, run)
        standalone(state)
        state.update(
            observation="UNREACHABLE" if code.startswith("SSH_") else "STALE",
            failure=dict(code=code, at=now()),
        )
        db.execute("UPDATE runs SET state=? WHERE id=?", (encode(state), run))
        audit(db, run, op, code)


def record(home: Path, run: str, op: str, data: Record, log: Record | None = None) -> None:
    with transaction(home) as db:
        sub, state = load(db, run)
        standalone(state)
        merge_observation(sub, state, op, data, log)
        db.execute("UPDATE runs SET state=? WHERE id=?", (encode(state), run))
        audit(db, run, op, state["execution"])


def merge_observation(
    sub: Record, state: Record, op: str, data: Record, log: Record | None = None
) -> None:
    """Validate the entire event prefix before persisting any controller state."""
    if "workflow" in state:
        data = data.copy()
        proof = data.pop("verified", None)
        if proof is not None:
            wire.verify_proof(sub, state["workflow"], proof)
        require(not state["verified"] or state["verified"] == proof, "CONFLICT", 5)
        state["verified"] = proof
    facts = observation(sub, data, log)
    if "workflow" in state and facts["execution"] == "SUCCEEDED":
        require(state["verified"], "INPUT_CHANGED", 5)
    if op == "cancel":
        require(data["cancel_pending"], "CANCEL_UNCONFIRMED", 5)
    old = state["receipt"]
    if old:
        require(data["events"][: state["cursor"]] == old["events"], "CONFLICT", 5)
    if state["execution"] in TERMINAL:
        require(facts["execution"] == state["execution"], "CONFLICT", 5)
    if state["control"] == "CANCEL_REQUESTED":
        facts["control"] = "CANCEL_REQUESTED"
    receipt = {k: v for k, v in data.items() if k != "log"}
    state.update(
        facts,
        receipt=receipt,
        observed_at=now(),
        observation="FRESH",
        failure=None,
        cursor=len(data["events"]),
    )
