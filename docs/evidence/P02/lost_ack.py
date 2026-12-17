"""One Gate E CLI action per process. Only the private, reviewed copy is used live."""

import base64
import hashlib
import io
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

from labmoor import cli, operation, private, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger

ORDER = ("plan", "apply", "repeat", "first", "second", "receipt", "events", "stdout", "stderr")
ONLINE = ("apply", "first", "second", "stdout", "stderr")
OPS = ("submit", "reconcile", "reconcile", "logs", "logs")
OUTPUT = {"stdout": b"started lost-ack\n", "stderr": b"finished lost-ack\n"}


def check(ok: object) -> None:
    if not ok:
        raise ValueError("Gate E stopped")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(folder: Path, key: str) -> dict:
    path = folder / (key + ".json")
    check(path.resolve(strict=True) == path and path.stat().st_nlink == 1)
    return private.decode(private.read(path, 131072))


def mark(folder: Path, name: str, **data: object) -> None:
    operation.exclusive(folder / (name + ".json"), dict(at=now(), ns=time.monotonic_ns(), **data))


def connect(home: Path) -> sqlite3.Connection:
    path = home / "execution/ledger.sqlite3"
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def history(home: Path, exclude: str = "") -> str:
    """Fingerprint every pre-existing row. Exclude only this plan and its own Run."""
    with closing(connect(home)) as db:
        rows = []
        current = {r[0] for r in db.execute("SELECT id FROM runs WHERE plan=?", (exclude,))}
        for table in ("plans", "runs", "audit"):
            items = db.execute(f"SELECT rowid,* FROM {table} ORDER BY rowid").fetchall()
            for row in items:
                if table == "plans" and row[1] == exclude:
                    continue
                if table == "runs" and row[3] == exclude:
                    continue
                if table == "audit" and row[3] in current | {exclude}:
                    continue
                rows.append([table, *[sha(v) if isinstance(v, bytes) else v for v in row]])
        return private.digest(rows)


def identity(home: Path, preview: dict, count: int) -> tuple[dict, dict, dict]:
    plan = preview["plan"]
    with closing(connect(home)) as db:
        [(run, attempt, approval)] = db.execute(
            "SELECT id,attempt,approval FROM runs WHERE plan=?", (plan["plan_id"],)
        )
        sub, state = ledger.load(db, run)
        token = private.decode(approval)
        check(sub["attempt_id"] == attempt and sub["plan_digest"] == preview["plan_digest"])
        check(token["generation"] == 1 and token["host"] == plan["spec"]["host"] == "p10")
        check(
            plan["created_at"] <= token["consumed_at"] < plan["expires_at"] == token["expires_at"]
        )
        rows = db.execute(
            "SELECT at,actor,operation FROM audit "
            "WHERE subject=? AND outcome='INTENT' ORDER BY rowid",
            (run,),
        ).fetchall()
        check(all(r[1] == token["operator"] for r in rows))
        check([r[2] for r in rows] == list(OPS[:count]) and state["control"] == "NONE")
        return (
            sub,
            state,
            dict(consumed=token["consumed_at"], intent=rows[-1][0], token=sha(approval)),
        )


def verify_plan(home: Path, folder: Path, preview: dict, pin: dict) -> None:
    p = preview["plan"]
    check(preview["ok"] is True and codec.fingerprint("plan", p) == preview["plan_digest"])
    check(p == controller.proposal(home, folder / "job.toml", p["plan_id"], p["created_at"]))
    check(p["binding"] == pin["binding"] and p["runner"] == pin["runner"])
    check(p["spec"] == pin["spec"] and p["spec"]["argv"] == ["lost-ack"])
    check(p["endpoint"] == "external-overlay" and p["spec"]["host"] == "p10")
    check(history(home, p["plan_id"]) == pin["history"])


class Trial:
    def __init__(self, folder: Path, label: str, pin: dict, preview: dict):
        self.folder = folder
        self.home = folder.parent.parent
        self.label = label
        self.preview = preview
        self.pin = pin
        self.calls = self.launches = 0
        self.allowed = None
        self.frame = None
        self.original = transport.bounded

    def audit(self, event: str, args: tuple) -> None:
        if event != "subprocess.Popen":
            return
        check(self.allowed is not None and self.launches < self.calls <= 2)
        program, line, cwd, env = args
        argv = self.allowed
        check(program in (None, argv[0]) and cwd is None)
        check(line == (subprocess.list2cmdline(argv) if os.name == "nt" else argv))
        expected = {
            k: os.environ[k]
            for k in ("SystemRoot", "WINDIR", "ProgramData")
            if os.name == "nt" and k in os.environ
        }
        expected.update(LC_ALL="C", SSH_ASKPASS_REQUIRE="never")
        check(env == expected)
        frame = sys._getframe(1)
        while frame.f_code is not self.original.__code__:
            check(frame.f_back is not None)
            frame = frame.f_back
        self.frame = frame
        self.launches += 1
        self.allowed = None

    def exchange(self, argv: list[str], payload: bytes, *, request_limit: int) -> bytes:
        folder = self.folder
        step = ONLINE.index(self.label)
        check(self.calls < 2 and request_limit == codec.FRAME_LIMIT)
        check(sys._getframe(1).f_code is controller._exchange.__code__)
        check(
            private.digest(argv) == self.pin["argv"]
            and argv[-1] == bundle.command(self.pin["runner"])
        )
        index = 2 * step + self.calls + 1
        op = OPS[step] if self.calls else "hello"
        sub, state, approval = identity(self.home, self.preview, step + 1)
        ref = codec.reference(sub)
        if step == 0:
            check(state["receipt"] is None and state["observation"] == "NEVER_OBSERVED")
        if index > 1:
            check(
                read(folder, "1-in")["ref"] == ref
                and read(folder, "1-in")["approval"] == approval["token"]
            )
            check(read(folder, f"{index - 1}-out")["exit"] == 0)
        request = codec.parse(payload)
        key = request["request_id"]
        expected = {} if op == "hello" else sub if op == "submit" else ref.copy()
        if op == "logs":
            expected.update(stream=self.label, offset=0, limit=4096)
        check(payload == codec.frame(key, op, expected))
        check(all(read(folder, f"{i}-in")["key"] != key for i in range(1, index)))
        mark(
            folder,
            f"{index}-in",
            op=op,
            key=key,
            ref=ref,
            approval=approval["token"],
            intent=approval["intent"],
            consumed=approval["consumed"],
            size=len(payload),
            sha=sha(payload),
        )
        self.calls += 1
        self.allowed = argv.copy()
        raw = self.original(argv, payload, request_limit=request_limit)
        end = time.monotonic_ns()
        check(self.frame is not None and self.launches == self.calls)
        proc = self.frame.f_locals["proc"]
        self.frame = None
        check(proc.returncode == 0)
        mark(
            folder,
            f"{index}-out",
            pid=proc.pid,
            exit=proc.returncode,
            end=end,
            size=len(raw),
            sha=sha(raw),
        )
        result = codec.parse(raw, (key, op))["payload"]
        if op == "hello":
            check(
                result
                == dict(
                    version=codec.RUNNER,
                    runner=sub["runner"],
                    uid=sub["spec"]["uid"],
                    boot=self.pin["boot"],
                )
            )
        else:
            facts = evidence.observation(sub, result, expected if op == "logs" else None)
            check(
                result["boot"] == self.pin["boot"] == facts["boot"] and not result["cancel_pending"]
            )
            events = result["events"]
            if op == "submit":
                check(index == 2 and events[0]["kind"] == "accepted")
                mark(
                    folder,
                    "injected",
                    ref=ref,
                    request=key,
                    response=sha(raw),
                    prefix=private.digest(events),
                    count=len(events),
                    fault="SSH_TIMEOUT",
                )
                raise private.Problem("SSH_TIMEOUT", 4)
            dropped = read(folder, "injected")
            check(private.digest(events[: dropped["count"]]) == dropped["prefix"])
            mark(
                folder,
                self.label + "-observed",
                ref=ref,
                live=result["live"],
                execution=facts["execution"],
                prefix=private.digest(events),
            )
        return raw


def pending(folder: Path, preview: dict) -> dict:
    sub, state, token = identity(folder.parent.parent, preview, 1)
    check(codec.reference(sub) == read(folder, "injected")["ref"] == read(folder, "1-in")["ref"])
    check(token["token"] == read(folder, "1-in")["approval"])
    check(state["execution"] == "UNKNOWN" and state["observation"] == "UNREACHABLE")
    check(state["receipt"] is None and state["cursor"] == 0)
    check(state["reason"] == "SUBMISSION_UNCONFIRMED" and state["failure"]["code"] == "SSH_TIMEOUT")
    return sub


def arguments(folder: Path, label: str, preview: dict, pin: dict) -> list[str]:
    home = folder.parent.parent
    if label == "plan":
        check(history(home) == pin["history"])
        return ["plan", str(folder / "job.toml")]
    plan = preview["plan"]
    if label in ("apply", "repeat"):
        if label == "apply":
            verify_plan(home, folder, preview, pin)
        else:
            pending(folder, preview)
        return ["apply", plan["plan_id"], "--confirm", preview["plan_digest"]]
    if label == "first":
        run = pending(folder, preview)["run_id"]
    else:
        run = read(folder, "injected")["ref"]["run_id"]
    if label in ("first", "second"):
        return ["reconcile", run]
    if label in OUTPUT:
        return ["logs", run, "--stream", label, "--offset", "0", "--limit", "4096"]
    return [label, run]


def verify_result(folder: Path, label: str, preview: dict, pin: dict, result: dict) -> None:
    home = folder.parent.parent
    if label == "plan":
        verify_plan(home, folder, result, pin)
        return
    row = result["run"]
    check(row["control"] == "NONE" and row["host"] == "p10")
    check(codec.reference(row) == read(folder, "injected")["ref"])
    if label in ("apply", "repeat"):
        check(codec.reference(row) == codec.reference(pending(folder, preview)))
        check(row["execution"] == "UNKNOWN" and row["observation"] == "UNREACHABLE")
        if label == "apply":
            check(result["error"]["code"] == "SSH_TIMEOUT" and not result["error"]["retryable"])
        else:
            check(result["repeated"] is True and row == read(folder, "apply")["run"])
        return
    check(row["observation"] == "FRESH" and not row["logs_synced"])
    if label in ONLINE:
        actual = read(folder, label + "-observed")
        check(actual["execution"] == row["execution"])
    if label in OUTPUT:
        log = result["log"]
        check(log["offset"] == 0 and log["stream"] == label)
        check(base64.b64decode(log["base64"], validate=True) == OUTPUT[label])
        check(actual["prefix"] == private.digest(read(folder, "second")["run"]["events"]))
    else:
        events = row["events"]
        check(row["observed_boot"] == pin["boot"])
        if label == "first" and row["execution"] == "RUNNING":
            check(actual["live"] is True and row["supervisor"] and row["child"])
            check([e["kind"] for e in events] == ["accepted", "supervisor", "started"])
            return
        check([e["kind"] for e in events] == ["accepted", "supervisor", "started", "exited"])
        if label != "first":
            first = read(folder, "first")["run"]["events"]
            check(events[: len(first)] == first)
        if label in ("receipt", "events"):
            check(events == read(folder, "second")["run"]["events"])
    check(row["execution"] == "SUCCEEDED" and row["exit_code"] == 0 and not row["output_error"])
    check(
        row["output"]
        == dict(
            code=0, stdout_bytes=17, stderr_bytes=18, stdout_truncated=False, stderr_truncated=False
        )
    )


def execute(folder: Path, label: str) -> None:
    index = ORDER.index(label)
    if index:
        check(read(folder, ORDER[index - 1] + "-done")["verified"] is True)
    mark(folder, label + "-begin", pid=os.getpid())
    pin = read(folder, "pin")
    preview = read(folder, "plan") if index else {}
    args = arguments(folder, label, preview, pin)
    home = folder.parent.parent
    trial = Trial(folder, label, pin, preview)
    sys.addaudithook(trial.audit)
    transport.bounded = trial.exchange
    before = history(home) if label == "repeat" else None
    output = io.StringIO()
    with redirect_stdout(output):
        code = cli.main(["--home", str(home), *args, "--json"])
    result = private.decode(output.getvalue().encode())
    operation.exclusive(folder / (label + ".json"), result)
    mark(folder, label + "-exit", code=code, launches=trial.launches)
    check(code == (4 if label == "apply" else 0) and result["ok"] is (code == 0))
    check(trial.launches == trial.calls == (2 if label in ONLINE else 0))
    if label == "repeat":
        check(history(home) == before)
    verify_result(folder, label, preview, pin, result)
    mark(folder, label + "-done", verified=True)
    print(
        "Gate E",
        label,
        "CLI",
        code,
        "SSH",
        trial.launches,
        result.get("run", {}).get("execution", ""),
    )


if __name__ == "__main__":
    try:
        check(sys.flags.isolated and len(sys.argv) == 2)
        execute(Path(__file__).resolve().parent, sys.argv[1])
    except Exception as exc:
        import traceback

        print(
            "Gate E stopped",
            type(exc).__name__,
            [t.lineno for t in traceback.extract_tb(exc.__traceback__)],
        )
        sys.exit(5)
