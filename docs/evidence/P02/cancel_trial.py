"""Gate F. One installed CLI call. Observe transport without injecting any failure."""

import base64
import io
import os
import runpy
import sys
import time
from contextlib import closing, redirect_stdout
from pathlib import Path

from labmoor import cli, operation, private, transport
from labmoor.execution import bundle, codec, controller, evidence, ledger

# Reuse the reviewed file, SQLite snapshot and Popen checks, never E's exchange.
E = runpy.run_path(str(Path(__file__).with_name("lost_ack.py")))
check, mark, read, sha, history = (E[k] for k in ("check", "mark", "read", "sha", "history"))
ORDER = ("plan", "apply", "first", "cancel", "second", "receipt", "events", "stdout", "stderr")
ONLINE = ("apply", "first", "cancel", "second", "stdout", "stderr")
OPS = ("submit", "reconcile", "cancel", "reconcile", "logs", "logs")
OUTPUT = {"stdout": b"started cancel\n", "stderr": b""}
PREFIX = ["accepted", "supervisor", "started"]


def identity(home: Path, preview: dict, count: int) -> tuple[dict, dict, dict]:
    plan = preview["plan"]
    check(1 <= count <= len(OPS) and codec.fingerprint("plan", plan) == preview["plan_digest"])
    with closing(E["connect"](home)) as db:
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
        check([r[2] for r in rows] == list(OPS[:count]))
        check(state["control"] == ("NONE" if count < 3 else "CANCEL_REQUESTED"))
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
    check(p["spec"] == pin["spec"] and p["spec"]["argv"] == ["cancel"])
    check(p["endpoint"] == "external-overlay" and p["spec"]["host"] == "p10")
    check(history(home, p["plan_id"]) == pin["history"])


def live(sub: dict, data: dict, row: dict, boot: str) -> None:
    facts = evidence.observation(sub, data)
    check(data["live"] and not data["cancel_pending"])
    check(row["host"] == "p10" and codec.reference(row) == codec.reference(sub))
    check(data["boot"] == boot == facts["boot"] == row["observed_boot"])
    check(row["observation"] == "FRESH" and row["control"] == "NONE")
    check(row["execution"] == facts["execution"] == "RUNNING")
    check([evt["kind"] for evt in data["events"]] == PREFIX and data["events"] == row["events"])
    check(all(facts[k] and facts[k] == row[k] for k in ("child", "supervisor")))


def terminal(sub: dict, data: dict, row: dict, boot: str) -> None:
    facts = evidence.observation(sub, data)
    check(data["boot"] == facts["boot"] == boot and data["cancel_pending"])
    check(codec.reference(row) == codec.reference(sub) and row["control"] == "CANCEL_REQUESTED")
    check(row["execution"] == facts["execution"] == "CANCELLED" and not data["live"])
    check(row["observation"] == "FRESH" and not row["logs_synced"])
    events = data["events"]
    signals = [15, 9] if len(events) == 9 else [15]
    check(
        [e["kind"] for e in events]
        == PREFIX
        + ["cancel_requested"]
        + ["signal_requested", "signal_sent"] * len(signals)
        + ["exited"]
    )
    check([e["payload"]["signal"] for e in events[4:-1]] == [s for s in signals for _ in range(2)])
    check(facts["exit_code"] == row["exit_code"] and -facts["exit_code"] in signals)
    check(not row["output_error"] and not facts["output_error"])
    check(
        facts["output"]
        == row["output"]
        == dict(
            code=facts["exit_code"],
            stdout_bytes=15,
            stderr_bytes=0,
            stdout_truncated=False,
            stderr_truncated=False,
        )
    )


def output(label: str, block: dict) -> None:
    check(block["stream"] == label and block["offset"] == 0)
    check(base64.b64decode(block["base64"], validate=True) == OUTPUT[label])


class Trial:
    __init__ = E["Trial"].__init__
    audit = E["Trial"].audit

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
        if step == 2:
            check(state["execution"] == "RUNNING" and state["receipt"]["live"])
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
            response=private.decode(raw),
        )
        # Pass the exact response through. The CLI remains responsible for RPC errors.
        if op == "hello":
            result = codec.parse(raw, (key, op))["payload"]
            check(
                result
                == dict(
                    version=codec.RUNNER,
                    runner=sub["runner"],
                    uid=sub["spec"]["uid"],
                    boot=self.pin["boot"],
                )
            )
        return raw


def response(folder: Path, index: int) -> dict:
    start = read(folder, f"{index}-in")
    stop = read(folder, f"{index}-out")
    raw = private.encode(stop["response"]) + b"\n"
    check(stop["exit"] == 0 and sha(raw) == stop["sha"] and len(raw) == stop["size"])
    return codec.parse(raw, (start["key"], start["op"]))["payload"]


def prior(folder: Path, preview: dict, count: int) -> tuple[dict, dict]:
    sub, state, approval = identity(folder.parent.parent, preview, count)
    original = read(folder, "1-in")
    check(approval["token"] == original["approval"] and codec.reference(sub) == original["ref"])
    data = response(folder, 2 * count)
    check(state["receipt"] == {k: v for k, v in data.items() if k != "log"})
    return sub, state


def arguments(folder: Path, label: str, preview: dict, pin: dict) -> list[str]:
    home = folder.parent.parent
    if label == "plan":
        check(history(home) == pin["history"])
        return ["plan", str(folder / "job.toml")]
    if label == "apply":
        verify_plan(home, folder, preview, pin)
        return ["apply", preview["plan"]["plan_id"], "--confirm", preview["plan_digest"]]
    count = ONLINE.index(label) if label in ONLINE else 4
    sub, state = prior(folder, preview, count)
    run = sub["run_id"]
    if label == "cancel":
        row = ledger.view(home, run, events=True)
        check(row == read(folder, "first")["run"])
        live(sub, state["receipt"], row, pin["boot"])
        check(0 <= time.monotonic_ns() - read(folder, "2-out")["end"] < 45_000_000_000)
        return ["cancel", run]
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
    count = ONLINE.index(label) + 1 if label in ONLINE else 4
    sub, state = prior(folder, preview, count)
    row = result["run"]
    check(
        row["host"] == "p10"
        and row["observation"] == "FRESH"
        and row["control"] == state["control"]
    )
    check(codec.reference(sub) == codec.reference(row) and state["execution"] == row["execution"])
    data = state["receipt"]
    check(data["boot"] == data["events"][0]["payload"]["boot"] == pin["boot"])
    if label == "apply":
        check(result.get("repeated") is not True and not data["cancel_pending"])
        check(data["events"][0]["kind"] == "accepted")
    elif label == "first":
        live(sub, data, row, pin["boot"])
    elif label == "cancel":
        check(data["cancel_pending"] and data["events"] == read(folder, "first")["run"]["events"])
        check(row["control"] == "CANCEL_REQUESTED")
    else:
        terminal(sub, data, row, pin["boot"])
        check(data["events"][:3] == read(folder, "first")["run"]["events"])
        if label in OUTPUT:
            check(data["events"] == read(folder, "events")["run"]["events"])
            check(result["log"] == response(folder, 2 * count)["log"])
            output(label, result["log"])
        else:
            check(row["events"] == data["events"] and row["observed_boot"] == pin["boot"])
            if label == "events":
                check(
                    row["events"]
                    == read(folder, "receipt")["run"]["events"]
                    == read(folder, "second")["run"]["events"]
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
    output = io.StringIO()
    with redirect_stdout(output):
        code = cli.main(["--home", str(home), *args, "--json"])
    result = private.decode(output.getvalue().encode())
    operation.exclusive(folder / (label + ".json"), result)
    mark(folder, label + "-exit", code=code, launches=trial.launches)
    check(code == 0 and result["ok"] is True)
    check(trial.launches == trial.calls == (2 if label in ONLINE else 0))
    verify_result(folder, label, preview, pin, result)
    mark(folder, label + "-done", verified=True)
    print(
        "Gate F",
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
            "Gate F stopped",
            type(exc).__name__,
            [t.lineno for t in traceback.extract_tb(exc.__traceback__)],
        )
        sys.exit(5)
