"""Gate D local audit. A private copy runs only for explicitly selected CLI actions."""

import hashlib
import os
import runpy
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from types import FrameType
from uuid import UUID

from labmoor import private
from labmoor.execution import codec, controller, ledger

HERE = Path(__file__).resolve().parent
HELPERS = runpy.run_path(str(HERE / "hello_audit.py"))
save = HELPERS["save"]
require = HELPERS["require"]
utc = HELPERS["utc"]
STEPS = ("apply", "first", "second", "stdout", "stderr")
OPS = ("submit", "reconcile", "reconcile", "logs", "logs")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path: Path) -> dict:
    require(path.resolve(strict=True) == path and path.stat().st_nlink == 1)
    return private.decode(private.read(path, 131072))


def plan_check(old: dict, new: dict) -> None:
    from datetime import datetime

    for item in (old, new):
        require(
            item["ok"] is True and item["plan_digest"] == codec.fingerprint("plan", item["plan"])
        )
    first, second = old["plan"], new["plan"]
    require(first["plan_id"] != second["plan_id"])
    require(first["expires_at"] < second["created_at"])
    changed = {"plan_id", "created_at", "expires_at"}
    require(first.keys() == second.keys())
    require(all(first[k] == second[k] for k in first.keys() - changed))
    duration = datetime.fromisoformat(second["expires_at"]) - datetime.fromisoformat(
        second["created_at"]
    )
    require(duration.total_seconds() == 300)


def intent(root: Path, preview: dict, step: int) -> tuple[dict, dict, dict]:
    """Use a separate read-only connection to see committed intent before SSH starts."""
    path = root / "execution/ledger.sqlite3"
    plan = preview["plan"]
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        [(run, attempt, key, approval)] = db.execute("SELECT id,attempt,plan,approval FROM runs")
        require(key == plan["plan_id"])
        sub, state = ledger.load(db, run)
        token = private.decode(approval)
        require(sub["attempt_id"] == attempt and sub["plan_digest"] == preview["plan_digest"])
        require(sub["spec"] == plan["spec"] and sub["binding"] == plan["binding"])
        require(token["operator"] == plan["operator"] == ledger.actor())
        require(plan["created_at"] <= token["consumed_at"] < plan["expires_at"])
        require(token["host"] == sub["spec"]["host"] == "p10")
        require(token["expires_at"] == plan["expires_at"] and token["generation"] == 1)
        rows = db.execute(
            "SELECT at,actor,operation FROM audit WHERE subject=? "
            "AND outcome='INTENT' ORDER BY rowid",
            (run,),
        ).fetchall()
        require([row[2] for row in rows] == list(OPS[: step + 1]))
        require(all(row[1] == plan["operator"] for row in rows))
        require(state["control"] == "NONE")
        if step == 0:
            require(state["receipt"] is None and state["execution"] == "UNKNOWN")
        return sub, state, dict(at=rows[-1][0], consumed=token["consumed_at"], count=len(rows))


def request(raw: bytes, sub: dict, step: int, second: bool) -> dict:
    require(0 <= step < len(STEPS))
    message = codec.parse(raw)
    key = message["request_id"]
    require(str(UUID(key)) == key and UUID(key).version == 4)
    op = "hello" if not second else OPS[step]
    require(message["operation"] == op)
    if not second:
        HELPERS["check_request"](raw)
    else:
        expected = sub if step == 0 else codec.reference(sub)
        if step >= 3:
            expected.update(stream=STEPS[step], offset=0, limit=4096)
        require(raw == codec.frame(key, op, expected))
    return message


def reply_ok(folder: Path, index: int) -> dict:
    sent = read(folder / f"{index}.in.json")
    done = read(folder / f"{index}.out.json")
    require(done["exit_code"] == 0 and done["started"] is True)
    raw = private.encode(done["response"]) + b"\n"
    require(sha(raw) == done["sha256"] and len(raw) == done["size"])
    return codec.parse(raw, (sent["request_id"], sent["op"]))["payload"]


def check_budget(folder: Path, index: int) -> None:
    require(1 <= index <= 10)
    require({p.name for p in folder.glob("*.in.json")} == {f"{i}.in.json" for i in range(1, index)})
    require(all((folder / f"{i}.out.json").is_file() for i in range(1, index)))


def record_return(folder: Path, index: int, frame: FrameType) -> None:
    start = time.monotonic_ns()
    begin = utc()

    def completed(current: FrameType, kind: str, result: object) -> None:
        if kind != "return" or current is not frame:
            return
        end = time.monotonic_ns()
        sys.setprofile(None)
        proc = current.f_locals.get("proc")
        raw = result if isinstance(result, bytes) else b""
        response = None
        if raw:
            try:
                response = private.decode(raw)
            except (private.Problem, ValueError, RecursionError):
                pass
        save(
            folder / f"{index}.out.json",
            dict(
                begin=begin,
                end=utc(),
                start_ns=start,
                end_ns=end,
                started=proc is not None,
                ssh_pid=proc.pid if proc else None,
                exit_code=proc.returncode if proc else None,
                size=len(raw),
                sha256=sha(raw),
                response=response,
            ),
        )

    require(sys.getprofile() is None)
    sys.setprofile(completed)


def before(folder: Path, step: int, second: bool, frame: FrameType, args: tuple) -> None:
    root = folder.parent.parent
    index = 2 * step + 1 + int(second)
    check_budget(folder, index)
    caller = frame.f_back
    require(caller is not None and caller.f_code is controller._exchange.__code__)
    client = frame.f_locals
    require(client["timeout"] == 20 and client["request_limit"] == 65536)
    HELPERS["check_launch"](client["argv"], os.environ["LABMOOR_Q6_ARGV"], args)
    preview = read(folder / "plan.json")
    plan_check(read(root / "state/handshake-P02-Q6-p10/plan.json"), preview)
    sub, state, committed = intent(root, preview, step)
    binding = sub["binding"]
    require(caller.f_locals["host"].id == "p10" and caller.f_locals["bound"] == binding)
    require(caller.f_locals["home"] == root and caller.f_locals["digest"] == sub["runner"])
    if step:
        require(codec.reference(sub) == read(folder / "1.in.json")["ref"])
    if step >= 3:
        require(state["execution"] == "SUCCEEDED" and state["exit_code"] == 0)
    wire = client["payload"]
    msg = request(wire, sub, step, second)
    key = msg["request_id"]
    require(key == caller.f_locals["request"] and msg["operation"] == caller.f_locals["op"])
    require(all(key != read(folder / f"{n}.in.json")["request_id"] for n in range(1, index)))
    if second:
        hello = reply_ok(folder, index - 1)
        boot = read(root / "state/preflight-P02-Q3-p10.json")["observed"]["boot"]
        require(
            hello
            == dict(version=codec.RUNNER, runner=sub["runner"], uid=sub["spec"]["uid"], boot=boot)
        )
        require(os.getpid() == read(folder / f"{index - 1}.in.json")["cli_pid"])
    save(
        folder / f"{index}.in.json",
        dict(
            at=utc(),
            time_ns=time.monotonic_ns(),
            cli_pid=os.getpid(),
            request_id=key,
            op=msg["operation"],
            size=len(wire),
            sha256=sha(wire),
            ref=codec.reference(sub),
            intent=committed,
        ),
    )
    record_return(folder, index, frame)


def observe(folder: Path, step: int) -> None:
    from labmoor import transport

    count = 0

    def audit(event: str, args: tuple) -> None:
        nonlocal count
        if event != "subprocess.Popen":
            return
        require(count < 2 and sys.stdin.isatty() and sys.stderr.isatty())
        count += 1
        frame = sys._getframe(1)
        while frame.f_code is not transport.bounded.__code__:
            require(frame.f_back is not None)
            frame = frame.f_back
        before(folder, step, count == 2, frame, args)

    sys.addaudithook(audit)


if __name__ == "sitecustomize" and os.environ.get("LABMOOR_Q7_ACTION"):
    try:
        observe(HERE.parent, STEPS.index(os.environ["LABMOOR_Q7_ACTION"]))
        print("Gate D local audit active.", file=sys.stderr, flush=True)
    except Exception:
        sys.exit("Gate D audit unavailable")
