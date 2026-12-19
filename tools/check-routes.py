"""Optional non-root Linux check. Only ephemeral loopback endpoints and synthetic data.

The local CPU fixture uses pipes for setup and submission. Two SSH routes then receive
the same fixed bootstrap, limited to hello and status for that original deployment.
Requires the development tests, OpenSSH client and a separate Paramiko development install.
"""

import base64
import hashlib
import json
import logging
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import traceback
from pathlib import Path
from unittest.mock import patch


def client_public(path):
    subprocess.run(
        ["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fixture", "-f", str(path)],
        capture_output=True,
        check=True,
        timeout=10,
    )
    return base64.b64decode(path.with_suffix(".pub").read_bytes().split()[1], validate=True)


class Peer:
    def __init__(self, label, user, public):
        import paramiko

        self.label = label
        self.key = paramiko.ECDSAKey.generate()
        self.public = public
        self.user = user
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.listener.listen(2)
        self.listener.settimeout(0.2)
        self.done = threading.Event()
        self.packets = []
        self.errors = []
        self.thread = None
        self.seen = 0

    def trust(self, path, *, key=None):
        key = key or self.key
        path.write_text(
            f"[127.0.0.1]:{self.port} {key.get_name()} {key.get_base64()}\n", encoding="ascii"
        )

    def start(self, command, header, ref):
        self.thread = threading.Thread(target=self.serve, args=(command, header, ref), daemon=True)
        self.thread.start()

    def serve(self, command, header, ref):
        import paramiko

        outer = self
        args = shlex.split(command)
        assert args[:6] == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c"] and len(args) == 7

        class Server(paramiko.ServerInterface):
            def __init__(self):
                self.ready = threading.Event()

            def get_allowed_auths(self, username):
                return "publickey"

            def check_auth_publickey(self, username, key):
                ok = username == outer.user and key.asbytes() == outer.public
                return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

            def check_channel_request(self, kind, chanid):
                if kind == "session" and chanid == 0:
                    return paramiko.OPEN_SUCCEEDED
                return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

            def check_channel_exec_request(self, channel, requested):
                if requested != command.encode():
                    return False
                self.ready.set()
                return True

        while not self.done.is_set():
            try:
                link, addr = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            assert addr[0] == "127.0.0.1"
            self.seen += 1
            request = Server()
            handler = paramiko.Transport(link)
            try:
                handler.add_server_key(self.key)
                handler.start_server(server=request)
                stream = handler.accept(6)
                if stream is None or not request.ready.wait(5):
                    continue
                stream.settimeout(6)
                payload = b""
                while len(payload) <= 65536:
                    piece = stream.recv(8192)
                    if not piece:
                        break
                    payload += piece
                assert payload.startswith(header) and len(payload) <= 65536
                message = json.loads(payload[len(header) :])
                op = message["op"]
                assert op == "hello" or (op == "status" and message["body"] == dict(ref=ref))
                self.packets.append(op)
                # Only the precomputed local argv is launched. There is no command interpreter.
                result = subprocess.run(
                    args[1:],
                    input=payload,
                    capture_output=True,
                    timeout=10,
                    env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"},
                )
                assert result.returncode == 0 and not result.stderr
                stream.sendall(result.stdout)
                stream.send_exit_status(0)
                stream.shutdown_write()
                stream.close()
                handler.join(timeout=1)
            except (EOFError, ConnectionError, paramiko.SSHException):
                if request.ready.is_set():
                    self.errors.append("closed channel")
            except Exception as exc:
                self.errors.append(type(exc).__name__)
            finally:
                handler.close()
                link.close()

    def stop(self):
        self.done.set()
        self.listener.close()
        if self.thread:
            self.thread.join(timeout=15)
            assert not self.thread.is_alive()
            self.thread = None
        assert not self.errors


def check(base):
    import pwd

    from test_research_control import authorize, capacity, register
    from test_research_worker import local_boot

    from labmoor import inventory, transport
    from labmoor.execution import codec
    from labmoor.private import Problem, decode, digest
    from labmoor.research import (
        access,
        actions,
        control,
        deployment,
        offline,
        physical,
        route_recovery,
        route_registry,
        survey,
        verification,
        workspace,
    )
    from labmoor.research import protocol as wire
    from labmoor.scheduling import store

    user = pwd.getpwuid(os.getuid()).pw_name
    client = base / "client"
    client_key = client_public(client)
    hosts = [Peer(label, user, client_key) for label in ("first", "second", "mismatch", "down")]
    first, second, mismatch, down = hosts
    ctrl = base / "controller"
    ctrl.mkdir(mode=0o700)
    root = base / "work"
    root.mkdir(mode=0o700)
    known = base / "first.known"
    first.trust(known)
    host = inventory.Host(
        "original",
        "fixture",
        "original",
        "127.0.0.1",
        first.port,
        user,
        str(client),
        str(known),
        "native",
    )
    inventory.save(ctrl, host, host.profile)
    config = dict(root=str(root), resources={}, aliases={}, catalog={}, environments={})
    query = dict(account=user, nonce=codec.identifier(), target=config)
    raw = subprocess.run(
        shlex.split(survey.command())[1:],
        input=wire.frame(query),
        capture_output=True,
        check=True,
        timeout=12,
    )
    report = survey.verify(raw.stdout, query)
    storage = report["storage"]["result"]
    fs = storage["path"]["chain"][-1]["mount"]["fs"]
    storage["local"] = True
    access.keep(
        ctrl,
        host,
        "survey",
        access.endpoint(ctrl, host),
        dict(scope=survey.validate(config), report=report),
    )
    access.keep(ctrl, host, "system", access.endpoint(ctrl, host), capacity())
    boot = local_boot(fs)
    original = transport._run
    steps = []

    def pipes(argv, payload, timeout, **options):
        assert argv[-1] == boot
        header, body = payload.split(b"\n", 1)
        kind = json.loads(header)["op"]
        steps.append(kind if kind == "install" else json.loads(body)["op"])
        return original(shlex.split(boot)[1:], payload, timeout, **options)

    def add(remote):
        alias = remote.label
        pin = base / (alias + ".known")
        remote.trust(pin, key=first.key if remote is mismatch else remote.key)
        path = base / (alias + ".conf")
        path.write_text(
            f"Host {alias}\nHostName 127.0.0.1\nUser {user}\nPort {remote.port}\n"
            f'IdentityFile "{client}"\nUserKnownHostsFile "{pin}"\n',
            encoding="utf8",
        )
        args = (ctrl, run, path, alias, "native", 10)
        stamp = route_registry.register(*args, None)["confirm"]
        return route_registry.register(*args, stamp)["route"]

    def recover(route=None):
        params = dict(run=run)
        if route:
            params["route"] = route
        review = actions.preview(ctrl, "route-status" if route else "status", params)
        return actions.perform(ctrl, review, actions.approved(review, "terminal"))

    try:
        with patch.object(deployment, "command", return_value=boot):
            with patch.object(transport, "_run", side_effect=pipes):
                candidate = deployment.preview(ctrl, host, cooperative=True)
                key = authorize(ctrl, host, ["install", "hello"], wire.h("install", candidate))
                try:
                    installed = deployment.deploy(ctrl, host, candidate, key)
                finally:
                    access.revoke(ctrl, key)
                workspace.associate(ctrl, host.id, config, install=installed["target"]["folder"])
                settings = register(ctrl, base / "project", host)
                plan = control.prepare(ctrl, settings)
                assert plan["ready"]
                review = actions.preview(
                    ctrl, "launch", dict(plan=plan["id"], confirm=control.records.plan_digest(plan))
                )
                actions.perform(ctrl, review, actions.approved(review, "terminal"))
            run = plan["run"]
            entry = control.existing(ctrl, run)[1]
            ref = wire.reference(entry["submission"])
            prefix = deployment.header("rpc", installed["target"], installed["proof"])
            for remote in hosts[:3]:
                remote.start(boot, prefix, ref)
            routes = [add(remote) for remote in hosts[1:]]
            assert all(remote.seen == 0 for remote in hosts)
            primary = recover()
            assert primary["attempt"] == plan["attempt"]
            first.stop()
            assert first.packets == ["hello", "status"]
            down.stop()
            for target in routes[1:]:
                try:
                    recover(target)
                except Problem as exc:
                    assert exc.code == "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
                else:
                    raise AssertionError("Unverified endpoint accepted")
            assert mismatch.seen == 1 and not mismatch.packets
            assert control.existing(ctrl, run)[1]["submission"] == entry["submission"]
            assert not second.packets
            status = recover(routes[0])
            assert status["execution"] == "SUCCEEDED" and status["attempt"] == plan["attempt"]
            assert second.packets == ["hello", "status"] and steps.count("submit") == 1
            audit = route_recovery.inspect(ctrl, run)
            assert sorted(r["state"] for r in audit["items"]) == ["BLOCKED", "BLOCKED", "VERIFIED"]
            assert inventory.inventory(ctrl) == [host]
            assert verification.verify(ctrl)["ok"]
            with offline.view(ctrl) as db:
                assert not store.reservations(db, "p01-cache")
                assert db.execute("SELECT count(*) FROM research_runs").fetchone() == (1,)
                assert not db.execute(
                    "SELECT 1 FROM research_grants WHERE revoked IS NULL"
                ).fetchone()
            captures = 0
            for f in (ctrl / "transport").glob("*.json"):
                row = decode(f.read_bytes())
                if row["context"].get("protocol") != "route-status-1":
                    continue
                assert digest(row["context"]) and row["context"]["attempt"] == plan["attempt"]
                for stream in ("stdout", "stderr"):
                    side = row[stream]
                    data = base64.b64decode(side["base64"], validate=True)
                    assert (
                        side["bytes"] == len(data)
                        and side["sha256"] == hashlib.sha256(data).hexdigest()
                    )
                captures += 1
            assert captures == 4
            print("Local CPU via pipes, storage admission adapted:", fs not in physical.LOCAL)
            print(
                "Loopback OpenSSH: original and alternate hello/status, rejected wrong key and "
                "offline route, four dual-stream alternate records, one submission, no live grants"
            )
    finally:
        for remote in hosts:
            remote.stop()


def main():
    assert sys.platform == "linux" and os.getuid() != 0
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root / "tests")]
    logging.getLogger("paramiko").addHandler(logging.NullHandler())
    with tempfile.TemporaryDirectory(prefix="labmoor-loopback-") as folder:
        check(Path(folder).resolve())


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without optimization")
    try:
        main()
    except Exception as error:
        lines = [
            r.lineno
            for r in traceback.extract_tb(error.__traceback__)
            if Path(r.filename).name == Path(__file__).name
        ]
        print("Loopback failed", type(error).__name__, lines)
        raise SystemExit(1) from None
