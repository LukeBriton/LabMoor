"""Check offline transfer review in fresh CLI processes with one synthetic ledger.

Use python -I -B tools/check-transfer-review.py --source or --require-wheel.
Only the test fixture supplies in-memory transport replies. The CLI receives no
interactive input, network, host credentials or test package dependencies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import timedelta
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

if TYPE_CHECKING:
    from labmoor.transport import Capture

Record = dict[str, Any]
SOURCE = Path(__file__).resolve().parents[1] / "src"
MODEL, METRICS = "epoch.pt", "metrics.json"
# Load the same package as the parent. No nested process or socket is needed for local review.
ENTRY = """
import os, runpy, sys
from pathlib import Path
def offline(event, args):
    if event in ("subprocess.Popen", "os.system", "os.posix_spawn") or event.startswith("socket."):
        os._exit(91)
sys.addaudithook(offline)
source, expected = sys.argv[1:3]
del sys.argv[1:3]
if source:
    sys.path.insert(0, source)
import labmoor
assert Path(labmoor.__file__).resolve() == Path(expected)
runpy.run_module("labmoor", run_name="__main__")
"""


def select(wheel: bool) -> Path:
    if not wheel:
        sys.path.insert(0, str(SOURCE))
    import labmoor

    path = Path(labmoor.__file__).resolve()
    if wheel:
        dist = metadata.distribution("labmoor")
        assert dist.read_text("WHEEL") and dist.version == labmoor.__version__
        assert path == Path(str(dist.locate_file("labmoor/__init__.py"))).resolve()
        assert path.is_relative_to(Path(sys.prefix).resolve()) and SOURCE not in path.parents
    else:
        assert path == SOURCE / "labmoor/__init__.py"
    return path


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Peer:
    """Feed real ledger, receipt, grant and cursor code without running a job or SSH."""

    def __init__(self, home: Path):
        from labmoor.execution import codec
        from labmoor.private import encode
        from labmoor.research import checkpoint_claim
        from labmoor.research import protocol as wire

        self.home = home
        self.node = dict(uid=101, boot=codec.identifier(), system=[3, 12, 3], pidfd=True)
        self.capacity: Record = dict(
            cpu=4, memory_mib=8192, environment=None, gpu=None, references=[]
        )
        self.commands: list[str] = []
        self.status: Record = {}
        model = bytes(range(256)) * 32
        metrics = encode(
            {
                checkpoint_claim.FIELD: {MODEL: dict(bytes=len(model), sha256="0" * 64)},
                "loss": 0.5,
                "extra": "private-marker",
            }
        ).ljust(wire.CHUNK + 17, b" ")
        self.data = {"stdout": b"private-log\n", "stderr": b"", METRICS: metrics, MODEL: model}

    def setup(self) -> tuple[str, str]:
        from labmoor import inventory, state
        from labmoor.execution import codec
        from labmoor.private import digest
        from labmoor.research import (
            access,
            actions,
            control,
            deployment,
            records,
            survey,
            workspace,
        )
        from labmoor.research import protocol as wire

        home = self.home
        home.mkdir(mode=0o700)
        reference, trust = home / "reference", home / "trust"
        reference.write_text("fixture", encoding="utf8")
        trust.write_text("fixture-trust", encoding="utf8")
        host = inventory.Host(
            "worker",
            "Worker",
            "worker",
            "node.invalid",
            22,
            "fixture",
            str(reference),
            str(trust),
            "external-overlay",
        )
        inventory.save(home, host, host.profile)
        endpoint = access.endpoint(home, host)
        profile = dict(root="/fixture", catalog={}, resources={}, aliases={}, environments={})
        component = dict(identity=[1, 42, 101, 1, 0o40700], writable=False, acl={})
        storage = dict(
            path=dict(chain=[component], physical="/fixture", aliases={}),
            owner=True,
            writable=True,
            local=True,
            free_bytes=8 * 1024**3,
        )
        report = dict(
            node=self.node, storage=dict(ok=True, result=storage), resources={}, environments={}
        )
        access.keep(home, host, "system", endpoint, dict(cpu=4, memory_mib=16384, gpus=None))
        access.keep(
            home, host, "survey", endpoint, dict(scope=survey.validate(profile), report=report)
        )
        plan = deployment.preview(home, host)
        self.target = plan["target"]
        self.proof = dict(
            binding=digest(self.target),
            directory=[1, 2, 101, 1, 0o40700],
            archive=[1, 5, 101, 1, 0o100600],
            bytes=plan["bytes"],
        )
        now = state.now()
        grant = access.record(
            home,
            access.declaration(
                home,
                host,
                ["install", "hello"],
                now.isoformat(),
                (now + timedelta(hours=1)).isoformat(),
                digest(codec.identifier()),
                wire.h("install", plan),
            ),
        )
        try:
            deployment.deploy(home, host, plan, grant)
        finally:
            access.revoke(home, grant)
        workspace.associate(home, host.id, profile, install=self.target["folder"])
        project = home.parent / "合成项目"
        project.mkdir(mode=0o700)
        (project / "run.py").write_bytes(b"pass\n")
        workspace.register(home, "sample", project, ["run.py"])
        settings = workspace.defaults("sample", ["run.py"], "run.py", [host.id])
        settings.update(outputs=[METRICS], checkpoints=[MODEL], seconds=30, memory_mib=64)
        launch = control.prepare(home, settings)
        args = dict(plan=launch["id"], confirm=records.plan_digest(launch))
        review = actions.preview(home, "launch", args)
        result = actions.perform(home, review, actions.approved(review, "terminal"))
        assert result["execution"] == "SUCCEEDED"
        return launch["run"], launch["attempt"]

    def finish(self, ref: Record) -> Record:
        from labmoor.private import digest
        from labmoor.research import evidence

        files = []
        for name, data in self.data.items():
            kind = {MODEL: "checkpoint", METRICS: "artifact"}.get(name, "log")
            files.append(
                dict(
                    name=name,
                    kind=kind,
                    bytes=len(data),
                    identity=digest(name),
                    sha256=None if name == MODEL else sha(data),
                    truncated=False,
                    error=None,
                )
            )
        events: list[Record] = []
        sequence: list[tuple[str, Record]] = [
            ("accepted", dict(uid=101, boot=self.node["boot"])),
            ("supervisor", dict(pid=234, uid=101, start=1)),
            (
                "spawn",
                dict(
                    child=dict(pid=235, uid=101, start=2), executable=[2, 3], capacity=self.capacity
                ),
            ),
            ("ready", dict(pid=235, executable=[2, 3], python=[3, 11, 1], packages=[], gpu=None)),
            ("started", {}),
            ("exited", dict(files=files, output_error=False, code=0)),
        ]
        for kind, body in sequence:
            events.append(evidence.event(ref, events, kind, body))
        return dict(ref=ref, events=events, live=False, pending=False, boot=self.node["boot"])

    def rpc(self, payload: bytes) -> bytes:
        from labmoor.private import digest
        from labmoor.research import deployment, worker
        from labmoor.research import protocol as wire

        header, data = payload.split(b"\n", 1)
        if json.loads(header)["op"] == "install":
            assert data == deployment.archive()
            self.commands.append("install")
            return wire.frame(dict(installed=self.proof))
        msg = wire.parse(data, wire.REQUEST)
        op = wire.operation(msg)
        self.commands.append(op)
        if op == "hello":
            answer = worker.hello(self.target, self.proof, self.node)
        elif op == "preflight":
            answer = dict(
                contract=wire.h("contract", msg["body"]["contract"]), observed=self.capacity
            )
        elif op == "submit":
            assert not self.status
            self.status = self.finish(wire.reference(msg["body"]["submission"]))
            answer = self.status
        else:
            assert op == "read" and msg["body"]["ref"] == self.status["ref"]
            chunks = []
            for req in msg["body"]["reads"]:
                name, offset = req["name"], req["offset"]
                block = self.data[name][offset : offset + wire.CHUNK]
                chunks.append(
                    dict(
                        req,
                        identity=digest(name),
                        length=len(block),
                        available=len(self.data[name]),
                        sha256=sha(block),
                        data=wire.b64(block),
                    )
                )
            answer = dict(status=self.status, chunks=chunks)
        return wire.reply(msg, answer)

    def exchange(
        self, argv: list[str], payload: bytes, timeout: float, **options: Any
    ) -> tuple[SimpleNamespace, Capture]:
        from labmoor import transport
        from labmoor.private import decode, digest, encode
        from labmoor.research import deployment, object_reader, object_wire

        assert "StrictHostKeyChecking=yes" in argv and "node.invalid" in " ".join(argv)
        if options.get("object_limit"):
            assert argv[-1] == object_wire.command()
            req = decode(payload)
            object_reader.validate(req)
            assert req["ref"] == self.status["ref"] and req["offset"] == 0
            data = self.data[req["object"]["name"]]
            assert req["length"] == len(data)
            header = dict(
                version="object-1", request=digest(req), source=digest("source"), sha256=sha(data)
            )
            self.commands.append("download")
            raw = encode(header) + b"\n" + data
        else:
            assert argv[-1] == deployment.command()
            raw = self.rpc(payload)
        return SimpleNamespace(pid=97), transport.Capture(raw, b"", 0, "OK", sent=True)


def fingerprint(home: Path) -> dict[Path, tuple[int, int, str]]:
    return {
        p.relative_to(home): (p.stat().st_ino, p.stat().st_mtime_ns, sha(p.read_bytes()))
        for p in home.rglob("*")
        if p.is_file()
    }


class Case:
    def __init__(self, folder: Path, package: Path, wheel: bool):
        self.home = folder / "离线核对 & 样本"
        self.stage = "setup"
        self.peer = Peer(self.home)
        self.entry = ["-c", ENTRY, "" if wheel else str(SOURCE), str(package)]
        self.env = {
            k: os.environ[k]
            for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
            if k in os.environ
        }
        for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "TMPDIR"):
            self.env[key] = str(folder)
        self.env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), os.defpath])
        self.calls = 0

    def call(self, op: str, *args: str, error: str | None = None, status: int = 0) -> Record:
        self.stage = op
        self.calls += 1
        before = fingerprint(self.home) if op != "download-finalize" else None
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                *self.entry,
                "--home",
                self.home,
                "research",
                op,
                "--run",
                self.run,
                *args,
                "--json",
            ],
            cwd=self.home.parent,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
        )
        assert before is None or fingerprint(self.home) == before
        assert not proc.stderr and 0 < len(proc.stdout) <= 131072
        for marker in (
            b"private-marker",
            b"private-log",
            b"node.invalid",
            b"fixture-trust",
            self.home.parent.name.encode(),
        ):
            assert marker not in proc.stdout
        body = json.loads(proc.stdout)
        assert (
            isinstance(body, dict) and proc.returncode == status and body["ok"] is (error is None)
        )
        if error is not None:
            assert body["error"]["code"] == error
        return body

    def page(self, mode: str, *args: str) -> Record:
        page = self.call("files", "--filter", mode, *args)["files"]
        assert isinstance(page, dict) and page["available"] and page["run"] == self.run
        assert page["mode"] == mode and page["count"] == len(page["items"]) == page["counts"][mode]
        assert all(
            (row["run"], row["attempt"]) == (self.run, self.attempt) for row in page["items"]
        )
        assert ("recommendation" in page) == (mode == "next")
        return page

    def batch(self, names: list[str], action: str | None = None, size: int = 0) -> None:
        page = self.page("next", "--project", "sample", "--page", "4")
        assert page["last"] == page["page"] == 0
        assert [row["name"] for row in page["items"]] == names
        assert page["recommendation"] == (
            dict(
                run=self.run,
                attempt=self.attempt,
                action=action,
                bytes=size,
                network=action != "finalize",
            )
            if action
            else None
        )

    def health(
        self, name: str, state: str, claim: str, review: str, error: str | None = None
    ) -> None:
        key = self.keys[name]
        report = self.call("object-health", "--key", key)["health"]
        size = len(self.peer.data[name])
        indexed = state == "INDEXED"
        assert report == dict(
            format="object-health-1",
            run=self.run,
            attempt=self.attempt,
            key=key,
            kind="checkpoint" if name == MODEL else "artifact",
            bytes=size,
            offset=0 if indexed else size,
            ranges=0 if indexed else 1,
            remaining=size if indexed else 0,
            transfer=state,
            claim=claim,
            next=review,
            error=error,
            range_error=None,
            source_error=None,
            sha256=None if indexed or state == "DAMAGED" else sha(self.peer.data[name]),
            required_bytes=2 * size + 64 * 1024**2 if indexed else None,
            shortfall_bytes=0 if indexed else None,
        )

    def supply(
        self,
        names: list[str],
        size: int,
        *,
        download: bool = False,
        seal: bool = False,
        pause: bool = False,
    ) -> None:
        """Take one manual fixture step. A recommendation never authorizes this step."""
        from labmoor.research import actions, object_files, object_transfer, reading

        self.stage = "synthetic transfer"
        args = (
            dict(run=self.run, key=self.keys[names[0]])
            if download
            else dict(run=self.run, names=names)
        )
        proposal = actions.preview(self.home, "download" if download else "collect", args)
        reader = reading.Reader(self.home)
        try:
            first = reader.start(proposal, actions.approved(proposal, "terminal"))
            if seal:
                # Stop after the real SEALED receipt, before a publication or a failure receipt.
                assert isinstance(reader.current, object_transfer.Download)
                interrupt = OSError("fixture interruption")
                with patch.object(object_files, "release", side_effect=interrupt):
                    try:
                        reader.current.advance(self.home)
                    except OSError as exc:
                        assert exc is interrupt and reader.current.offset == size
                    else:
                        raise AssertionError
                return
            result = reader.step(first["ticket"])
            assert result["bytes"] == size and result["completed"] == 1
            if pause:
                assert result["outcome"] == "CONTINUE"
                result = reader.step(result["ticket"], stop=True)
                assert result["outcome"] == "STOPPED"
            else:
                assert result["outcome"] == "VERIFIED"
            assert result["ticket"] is None
        finally:
            reader.close()

    def exercise(self) -> Record:
        import labmoor
        from labmoor.private import Problem
        from labmoor.research import object_files, sync_tasks
        from labmoor.research import protocol as wire

        self.run, self.attempt = self.peer.setup()
        first = self.page("all")
        rows = {row["name"]: row for row in first["items"]}
        assert rows.keys() == self.peer.data.keys()
        self.keys = {name: row["key"] for name, row in rows.items()}
        key = self.keys[MODEL]
        model = object_files.destination(self.home, key)
        artifact = object_files.destination(self.home, self.keys[METRICS])
        model_size, text_size = len(self.peer.data[MODEL]), len(self.peer.data[METRICS])
        logs = ["stderr", "stdout"]
        log_size = len(self.peer.data["stdout"])
        assert rows[MODEL]["analysis"] is None and rows[MODEL]["state"] == "INDEXED"
        assert rows["stderr"]["analysis"] == dict(
            offset=0, remaining=0, verified=False, next_bytes=0, warning=None
        )
        assert first["totals"]["pending"] == 3 and first["counts"]["pending"] == 4
        self.batch([])
        self.health(MODEL, "INDEXED", "PENDING", "REVIEW_DOWNLOAD")
        self.call(
            "object-health", "--key", self.keys["stdout"], error="OBJECT_UNAVAILABLE", status=3
        )
        self.call("object-health", "--key", "bad", error="INVALID_REQUEST", status=2)
        self.call("object-health", "--key", "f" * 64, error="UNKNOWN_OBJECT", status=3)
        self.call("files", "--project-scope", "0" * 64, error="PROJECT_CHANGED", status=3)

        # Saved tasks must still be approved. Withdrawal excludes the object from the batch.
        stamps = {
            name: sync_tasks.change(self.home, self.run, self.keys[name], None, True)["stamp"]
            for name in [MODEL, *logs]
        }
        self.batch(logs, "collect", log_size)
        sync_tasks.change(self.home, self.run, self.keys["stderr"], stamps["stderr"], False)
        self.batch(["stdout"], "collect", log_size)
        self.call("collect", "--name", "stdout", error="OPERATOR_REQUIRED", status=3)
        self.supply(["stdout"], log_size)
        self.batch([MODEL], "download", model_size)
        self.call("download", "--key", key, error="OPERATOR_REQUIRED", status=3)
        self.supply([MODEL], model_size, download=True, seal=True)
        self.health(MODEL, "SEALED", "PENDING", "REVIEW_FINALIZE")
        self.batch([MODEL], "finalize")
        assert not model.exists()
        final = self.call("download-finalize", "--key", key)
        assert final["verified"] and not final["metrics_matched"]
        assert model.read_bytes() == self.peer.data[MODEL]
        self.health(MODEL, "VERIFIED", "PENDING", "REVIEW_METRICS")

        # Only a fresh manual decision starts the analysis copy of a complete raw object.
        self.supply(["stderr"], 0)
        sync_tasks.change(self.home, self.run, self.keys[METRICS], None, True)
        self.supply([METRICS], text_size, download=True)
        assert artifact.read_bytes() == self.peer.data[METRICS]
        self.batch([])
        self.health(METRICS, "VERIFIED", "NOT_APPLICABLE", "NONE")
        self.health(MODEL, "VERIFIED", "PENDING", "REVIEW_METRICS")
        self.analysis(0, text_size)
        self.supply([METRICS], wire.CHUNK, pause=True)
        self.analysis(wire.CHUNK, 17)
        self.batch([METRICS], "collect", 17)
        self.health(MODEL, "VERIFIED", "PENDING", "REVIEW_METRICS")
        # A shorter reply cannot discharge the saved text cursor or invalidate the raw copy.
        with patch.dict(self.peer.data, {METRICS: self.peer.data[METRICS][:-1]}):
            try:
                self.supply([METRICS], 16)
            except Problem as exc:
                assert exc.code == "GENERATION_CHANGED" and exc.status == 5
            else:
                raise AssertionError
        self.analysis(wire.CHUNK, 17, warning="GENERATION_CHANGED")
        checked = self.page("log")["items"]
        assert {row["name"] for row in checked} == {"stdout", "stderr"}
        assert all(
            row["analysis"]["verified"] and row["analysis"]["warning"] is None for row in checked
        )
        self.batch([])
        assert artifact.read_bytes() == self.peer.data[METRICS]
        self.supply([METRICS], 17)
        self.batch([])
        assert not self.page("analysis")["items"]
        complete = self.page("verified")
        assert complete["count"] == 4 and complete["totals"]["complete"]
        for row in complete["items"]:
            if row["name"] != MODEL:
                assert row["analysis"] == dict(
                    offset=row["bytes"], remaining=0, verified=True, next_bytes=0, warning=None
                )

        # Late producer conflict and a separately damaged publication must remain distinguishable.
        self.health(MODEL, "VERIFIED", "MISMATCH", "CHECK", "CHECKPOINT_MISMATCH")
        self.call("download-check", "--key", key, error="CHECKPOINT_MISMATCH", status=5)
        assert artifact.read_bytes() == self.peer.data[METRICS]
        artifact.write_bytes(b"x" * text_size)
        self.health(METRICS, "DAMAGED", "NOT_APPLICABLE", "CHECK", "LOCAL_OBJECT_CHANGED")
        assert (
            artifact.read_bytes() == b"x" * text_size
            and model.read_bytes() == self.peer.data[MODEL]
        )
        start = ["install", "hello", "hello", "preflight", "submit"]
        read = ["hello", "read"]
        assert self.peer.commands == start + (read + ["download"]) * 2 + read * 3
        return dict(
            version=labmoor.__version__,
            cli_calls=self.calls,
            synthetic=True,
            finalized=True,
            resumed_bytes=17,
            changed_source_excluded=True,
            claim="MISMATCH",
            damaged="LOCAL_OBJECT_CHANGED",
        )

    def analysis(self, offset: int, remaining: int, *, warning: str | None = None) -> None:
        from labmoor.research import protocol as wire

        page = self.page("analysis")
        assert page["counts"]["verified"] == 4 and page["counts"]["pending"] == 0
        assert page["totals"]["complete"] and page["totals"]["pending_bytes"] == 0
        (row,) = page["items"]
        assert row["key"] == self.keys[METRICS] and row["verified"] and not row["saved_copy"]
        assert row["offset"] == row["bytes"] == offset + remaining and row["pending"] == 0
        assert row["analysis"] == dict(
            offset=offset,
            remaining=remaining,
            verified=False,
            next_bytes=min(remaining, wire.CHUNK),
            warning=warning,
        )


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true", help="Use this checkout")
    mode.add_argument("--require-wheel", action="store_true", help="Use the installed wheel")
    args = parser.parse_args()
    case = None
    try:
        package = select(args.require_wheel)
        from labmoor import transport

        with TemporaryDirectory(prefix="lm-transfer-review-") as folder:
            case = Case(Path(folder).resolve(), package, args.require_wheel)
            with patch.object(transport, "_run", case.peer.exchange):
                result = case.exercise()
    except Exception as error:
        stage = case.stage if case else "installation"
        tb = error.__traceback__
        line = 0
        while tb is not None:
            if tb.tb_frame.f_code.co_filename == __file__:
                line = tb.tb_lineno
            tb = tb.tb_next
        raise SystemExit(f"Transfer check failed during {stage} (line {line})") from None
    print(json.dumps(dict(edition="wheel" if args.require_wheel else "source", **result)))


if __name__ == "__main__":
    main()
