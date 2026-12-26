"""Explicit Linux-only check of object-1 across fresh Workbench clients.

A temporary non-root fixture uses pipes for CPU setup and OpenSSH to one pinned
loopback listener for downloads. Requires the test helpers and isolated Paramiko.
No destination, executable, identity or controller can be supplied by the caller.
"""

import base64
import hashlib
import json
import logging
import multiprocessing
import os
import re
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch

RANGE = 32 * 1024**2
TAIL = 65537
SIZE = RANGE + TAIL
DISCONNECTED = "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}
PROGRAM = b"""import hashlib, json, os
from pathlib import Path
out = Path(os.environ["LABMOOR_OUTPUT_DIR"])
table = {}
for seed, name in enumerate(["steady.pt", "drift.pt", "closed.pt"]):
    block = bytes((i + seed) % 256 for i in range(256)) * 4096
    h = hashlib.sha256()
    with (out / name).open("xb") as dst:
        for i in range(33):
            part = block if i < 32 else block[:65537]
            h.update(part)
            dst.write(part)
        table[name] = dict(bytes=dst.tell(), sha256=h.hexdigest())
(out / "metrics.json").write_text(json.dumps(dict(labmoor_checkpoints_v1=table)))
"""


def fixed(command):
    argv = shlex.split(command)
    assert argv[:6] == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c"] and len(argv) == 7
    return argv[1:]


def execute(command, payload):
    result = subprocess.run(
        fixed(command), input=payload, capture_output=True, timeout=20, check=True, env=ENV
    )
    assert not result.stderr
    return result.stdout


def prepare(home, host):
    from test_research_control import authorize, capacity, register
    from test_research_worker import local_boot

    from labmoor import inventory, transport
    from labmoor.execution import codec
    from labmoor.research import access, actions, control, deployment, records, survey, workspace
    from labmoor.research import protocol as wire

    home.mkdir(mode=0o700)
    inventory.save(home, host, host.profile)
    root = home.parent / "work"
    root.mkdir(mode=0o700)
    config = dict(root=str(root), resources={}, aliases={}, catalog={}, environments={})
    query = dict(account=host.user, nonce=codec.identifier(), target=config)
    report = survey.verify(execute(survey.command(), wire.frame(query)), query)
    storage = report["storage"]["result"]
    fs = storage["path"]["chain"][-1]["mount"]["fs"]
    boot = local_boot(fs)
    storage["local"] = True  # Only the synthetic WSL/CI fixture admits its test mount.
    endpoint = access.endpoint(home, host)
    access.keep(home, host, "survey", endpoint, dict(scope=survey.validate(config), report=report))
    access.keep(home, host, "system", endpoint, capacity())
    invoke = transport._run
    steps = []

    def pipes(argv, payload, timeout, **options):
        assert argv == [*transport.client_args(host), boot]
        header, body = payload.split(b"\n", 1)
        kind = json.loads(header)["op"]
        steps.append(kind if kind == "install" else json.loads(body)["op"])
        return invoke(fixed(boot), payload, timeout, **options)

    with (
        patch.object(deployment, "command", return_value=boot),
        patch.object(transport, "_run", side_effect=pipes),
    ):
        candidate = deployment.preview(home, host, cooperative=True)
        assert candidate["version"] == "research-3.4"
        grant = authorize(home, host, ["install", "hello"], wire.h("install", candidate))
        try:
            info = deployment.deploy(home, host, candidate, grant)
        finally:
            access.revoke(home, grant)
        workspace.associate(home, host.id, config, install=info["target"]["folder"])
        project = home.parent / "project"
        settings = register(home, project, host)
        settings["checkpoints"] = ["steady.pt", "drift.pt", "closed.pt"]
        (project / "run.py").write_bytes(PROGRAM)
        plan = control.prepare(home, settings)
        assert plan["ready"]
        review = actions.preview(
            home, "launch", dict(plan=plan["id"], confirm=records.plan_digest(plan))
        )
        actions.perform(home, review, actions.approved(review, "terminal"))
        run = plan["run"]
        entry = control.existing(home, run)[1]
        grant = authorize(
            home, host, ["hello", "status", "read"], control.recovery_scope(entry), plan["attempt"]
        )
        try:
            for _ in range(20):
                result = control.recover(home, run, "status", grant)
                if not result["held"]:
                    break
                time.sleep(0.1)
            assert result["execution"] == "SUCCEEDED" and not result["held"]
            control.recover(home, run, "read", grant, names=["metrics.json"])
        finally:
            access.revoke(home, grant)
        entry = control.existing(home, run)[1]
        assert entry["copies"]["metrics.json"]["verified"] and steps.count("submit") == 1
        output = root / info["target"]["folder"] / plan["attempt"] / "output"
        return info, entry, output, fs


def client(home, host, fs, params, start, expected):
    """One process per approval. Check the exact invocation before allowing OpenSSH."""
    from test_research_worker import local_boot

    from labmoor import transport
    from labmoor.private import Problem
    from labmoor.research import deployment, object_wire
    from labmoor.workbench.service import Service

    args = transport.client_args(host)
    assert args[:4] == ["/usr/bin/ssh", "-F", "none", "-T"]
    assert args[-5:] == ["-p", str(host.port), "-l", host.user, "127.0.0.1"]
    assert {
        "StrictHostKeyChecking=yes",
        "GlobalKnownHostsFile=none",
        "IdentityAgent=none",
        "ProxyCommand=none",
        "ForwardAgent=no",
        "IdentitiesOnly=yes",
        f'IdentityFile="{home.parent / "client"}"',
        f'UserKnownHostsFile="{home.parent / "known"}"',
    } <= set(args)
    invoke = transport._run
    calls = []

    def pinned(argv, payload, timeout, **options):
        assert argv == [*args, object_wire.command()] and options["object_limit"]
        assert len(calls) < len(expected)
        calls.append(len(payload))
        return invoke(argv, payload, timeout, **options)

    with (
        patch.object(deployment, "command", return_value=local_boot(fs)),
        patch.object(transport, "_run", side_effect=pinned),
    ):
        app = Service(home)
        try:
            review = app.handle("review", dict(operation="download", params=params))
            assert review["download"]["offset"] == start
            step = app.handle("approve", dict(id=review["id"], digest=review["digest"]))["window"]
            assert step["offset"] == start and not calls
            for outcome in expected:
                ticket = dict(ticket=step["ticket"])
                try:
                    step = app.handle("pull", ticket)
                except Problem as exc:
                    assert exc.code == outcome and app.reader.current is None
                    try:
                        app.handle("pull", ticket)
                    except Problem as replay:
                        assert replay.code == "SERIES_CLOSED"
                    else:
                        raise AssertionError
                else:
                    assert step["outcome"] == outcome
            assert len(calls) == len(expected)
        finally:
            app.reader.close()


def incomplete(home, req):
    """Hold the last byte until a separate read-only view confirms the previous boundary."""
    from labmoor.private import decode, encode
    from labmoor.research import object_files, object_ledger, offline
    from labmoor.research import protocol as wire

    ref, item = req["ref"], req["object"]
    key = wire.h("object", [ref["submission"], item["kind"], item["name"]])
    with offline.view(home) as db:
        trace = object_ledger.load(db, ref["run"], key)
        calls = db.execute("SELECT intent FROM research_calls WHERE outcome IS NULL").fetchall()
    assert len(calls) == 1
    assert decode(calls[0][0])["stdin"] == hashlib.sha256(encode(req) + b"\n").hexdigest()
    assert trace.offset == RANGE and trace.error == "OBJECT_LENGTH" and not trace.sealed
    assert not os.path.lexists(object_files.destination(home, key))


def exchange(home, peer, future, expected, outcome, replies):
    import paramiko

    from labmoor.private import decode, encode
    from labmoor.research import object_reader, object_wire

    command = object_wire.command()
    ready = threading.Event()

    class Server(paramiko.ServerInterface):
        def get_allowed_auths(self, username):
            return "publickey"

        def check_auth_publickey(self, username, key):
            ok = username == peer.user and key.asbytes() == peer.public
            return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

        def check_channel_request(self, kind, chanid):
            if kind == "session" and chanid == 0:
                return paramiko.OPEN_SUCCEEDED
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

        def check_channel_exec_request(self, channel, requested):
            if ready.is_set() or requested != command.encode():
                return False
            ready.set()
            return True

    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            link, addr = peer.listener.accept()
            break
        except TimeoutError:
            if future.done():
                future.result()
                raise AssertionError
    else:
        raise TimeoutError

    with link, paramiko.Transport(link) as session:
        assert addr[0] == "127.0.0.1"
        session.add_server_key(peer.key)
        session.start_server(server=Server())
        channel = session.accept(10)
        assert channel and ready.wait(6)
        channel.settimeout(15)
        raw = b""
        while len(raw) <= object_reader.REQUEST:
            block = channel.recv(8192)
            if not block:
                break
            raw += block
        assert len(raw) <= object_reader.REQUEST
        expected["nonce"] = decode(raw)["nonce"]
        object_reader.validate(expected)
        assert raw == encode(expected) + b"\n"
        # Run a fixed local argv only after matching every request field to this fixture.
        body = execute(command, raw)
        source = expected["source"]
        if outcome == "OBJECT_SOURCE_CHANGED":
            assert body == b'{"refused":"SOURCE_CHANGED"}\n'
        else:
            meta, _ = object_wire.response(expected, body)
            source = meta["source"]
            if outcome in ("OBJECT_LENGTH", DISCONNECTED):
                body = body[: body.index(b"\n") + 1 + 4096]
        replies.append((hashlib.sha256(raw).hexdigest(), hashlib.sha256(body).hexdigest()))
        if outcome == "VERIFIED":
            channel.sendall(body[:-1])
            incomplete(home, expected)
            assert not future.done()
            channel.sendall(body[-1:])
        else:
            channel.sendall(body)
        # Distinguish a truncated frame with exit 0 from SSH closing without a status.
        if outcome != DISCONNECTED:
            channel.send_exit_status(0)
        channel.shutdown_write()
        channel.close()
        session.join(timeout=1)
        return source


def change(path, source):
    from labmoor.research import object_reader

    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        assert before.st_uid == os.getuid() and before.st_nlink == 1
        assert before.st_size == SIZE and object_reader.stamp(before) == source
        assert os.pread(fd, 1, RANGE) == b"\x01"
        assert os.pwrite(fd, b"\xff", RANGE) == 1
        os.fsync(fd)
        after = os.fstat(fd)
        assert after.st_ino == before.st_ino and after.st_size == before.st_size
        assert object_reader.stamp(after) != source
    finally:
        os.close(fd)


def check(home, host, peer):
    from test_research_worker import local_boot

    from labmoor import state
    from labmoor.private import Problem, decode, digest
    from labmoor.research import (
        deployment,
        object_files,
        object_ledger,
        object_reader,
        object_transfer,
        object_wire,
        offline,
        physical,
        verification,
    )
    from labmoor.research import protocol as wire

    assert object_reader.RANGE == RANGE
    info, entry, output, fs = prepare(home, host)
    run = entry["submission"]["run"]
    replies = []

    def window(name, outcomes, prior=None):
        item = next(row for row in entry["status"]["files"] if row["name"] == name)
        assert item["kind"] == "checkpoint" and item["bytes"] == SIZE
        key = wire.h("object", [entry["submission_digest"], item["kind"], name])
        params = dict(run=run, key=key)
        offset, source = (prior.offset, prior.source) if prior else (0, None)
        with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
            job = pool.submit(client, home, host, fs, params, offset, outcomes)
            for outcome in outcomes:
                expected = object_wire.request(info, entry, item, offset, source)
                source = exchange(home, peer, job, expected, outcome, replies)
                if outcome in ("CONTINUE", "VERIFIED"):
                    offset += expected["length"]
            job.result(timeout=20)
        with offline.view(home) as db:
            trace = object_ledger.load(db, run, key)
            assert not db.execute("SELECT 1 FROM research_grants WHERE revoked IS NULL").fetchone()
        assert trace.offset == offset and trace.source == source
        if prior:
            assert trace.parts[: len(prior.parts)] == prior.parts
        result = object_transfer.local(home, run, key, finish=False)
        if outcomes[-1] == "VERIFIED":
            assert trace.action == "VERIFIED" and result["verified"] and result["metrics_matched"]
            assert result["bytes"] == SIZE and len(trace.parts) == 2
            with (
                (output / name).open("rb") as original,
                (home / result["location"]).open("rb") as copy,
            ):
                assert hashlib.file_digest(original, "sha256").hexdigest() == result["sha256"]
                assert hashlib.file_digest(copy, "sha256").hexdigest() == result["sha256"]
        else:
            assert not result["verified"] and not result["location"] and not trace.sealed
            assert not os.path.lexists(object_files.destination(home, key))
            assert trace.offset == RANGE and len(trace.parts) == 1
            if outcomes[-1] == "CONTINUE":
                assert trace.action == "PAUSED"
            else:
                assert trace.action == "FAILED" and trace.error == outcomes[-1]
        return trace

    partial = window("steady.pt", ["CONTINUE", "OBJECT_LENGTH"])
    window("steady.pt", ["VERIFIED"], partial)
    paused = window("drift.pt", ["CONTINUE"])
    change(output / "drift.pt", paused.source)
    window("drift.pt", ["OBJECT_SOURCE_CHANGED"], paused)
    assert not state.record_path(home, host, "unverified").exists()
    closed = window("closed.pt", ["CONTINUE", DISCONNECTED])
    assert state.record_path(home, host, "unverified").exists()
    with patch.object(deployment, "command", return_value=local_boot(fs)):
        try:
            object_transfer.review(home, dict(run=run, key=closed.key))
        except Problem as exc:
            assert exc.code == "IDENTITY_UNVERIFIED"
        else:
            raise AssertionError
        result = verification.verify(home)
    assert result["ok"] and result["downloads"] == dict(
        verified=1, partial=2, bytes=SIZE + 2 * RANGE
    )
    with offline.view(home) as db:
        assert db.execute("SELECT count(*) FROM research_runs").fetchone() == (1,)
    grants = set()
    statuses = []
    for file in (home / "transport" / "objects").glob("*.json"):
        row = decode(file.read_bytes())
        ctx = row["context"]
        assert ctx["attempt"] == entry["submission"]["attempt"] and digest(ctx) == file.stem
        statuses.append(row["exit_status"])
        assert row["outcome"] == ("OK" if row["exit_status"] == 0 else DISCONNECTED)
        assert row["stdin_complete"] and ctx["stdin"] == row["stdin_sha256"]
        stderr = base64.b64decode(row["stderr"]["base64"], validate=True)
        assert row["stderr"]["bytes"] == len(stderr)
        assert row["stderr"]["sha256"] == hashlib.sha256(stderr).hexdigest()
        body = file.with_suffix(".bin").read_bytes()
        assert row["stdout"]["bytes"] == len(body)
        assert row["stdout"]["sha256"] == hashlib.sha256(body).hexdigest()
        replies.remove((row["stdin_sha256"], row["stdout"]["sha256"]))
        grants.add(ctx["grant"])
    assert not replies and len(grants) == 5 and sorted(statuses) == [0] * 6 + [255]
    assert result["runner_sha256"] == info["target"]["runner"]
    print("research-3.4 CPU via pipes, local storage admission adapted", fs not in physical.LOCAL)
    print("Runner SHA-256", result["runner_sha256"])
    print("OpenSSH loopback, 5 fresh approvals, 7 object-1 replies, no live grants")
    print("OBJECT_LENGTH at 33554432, resumed 65537, verified 33619969 bytes with producer claim")
    print("OBJECT_SOURCE_CHANGED at 33554432, no publication")
    print("SSH exit 255 at 33554432, next review IDENTITY_UNVERIFIED, offline audit passed")


def main():
    assert sys.platform == "linux" and os.geteuid() == os.getuid() != 0 and len(sys.argv) == 1
    import pwd

    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root / "tests")]
    logging.getLogger("paramiko").addHandler(logging.NullHandler())
    logging.getLogger("paramiko").propagate = False
    routes = runpy.run_path(str(root / "tools" / "check-routes.py"))
    with tempfile.TemporaryDirectory(prefix="labmoor-transfer-", dir="/tmp") as tmp:
        base = Path(tmp).resolve()
        assert not base.stat().st_mode & 0o077 and shutil.disk_usage(base).free >= 2**30
        user = pwd.getpwuid(os.getuid()).pw_name
        client_key = base / "client"
        peer = routes["Peer"]("transfer", user, routes["client_public"](client_key))
        try:
            from labmoor import inventory

            known = base / "known"
            peer.trust(known)
            host = inventory.Host(
                "fixture",
                "fixture",
                "fixture",
                "127.0.0.1",
                peer.port,
                user,
                str(client_key),
                str(known),
                "native",
            )
            check(base / "controller", host, peer)
        finally:
            peer.stop()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without optimization")
    try:
        main()
    except Exception as exc:
        lines = [
            r.lineno
            for r in traceback.extract_tb(exc.__traceback__)
            if Path(r.filename).name == Path(__file__).name
        ]
        code = getattr(exc, "code", "")
        print(
            "Local transfer check failed",
            type(exc).__name__,
            lines,
            code if isinstance(code, str) and re.fullmatch("[A-Z_]{3,48}", code) else "",
        )
        raise SystemExit(1) from None
