"""Independent MCP sessions, shared synthetic ledger, no real SSH or credentials."""

import json
import multiprocessing
import os
from contextlib import contextmanager
from unittest.mock import patch

import pytest
from test_agent_study import open_study
from test_research_control import peer as peer

from labmoor import transport
from labmoor.agent import stdio, study
from labmoor.private import Problem, encode
from labmoor.research import offline, records


def child(pipe, peer, key, shared):
    """Exercise the same stdio dispatch, with a synchronizable synthetic transport."""
    peer.commands = []

    def exchange(*args, **kwargs):
        assert not shared
        result = peer.receive(*args, **kwargs)
        if peer.commands[-1] == "submit":
            pipe.send(("submit", peer.commands, peer.ref, peer.events))
            decision = pipe.recv()
            if decision == "exit":
                # Our own synthetic client disappears after the peer accepted.
                os._exit(17)
            assert decision == "return"
        return result

    class Input:
        def readline(self, limit):
            raw = pipe.recv()
            assert len(raw) <= limit
            return raw

    class Output:
        def write(self, line):
            reply = json.loads(line)
            pipe.send(("reply", reply["result"], peer.commands))

        def flush(self):
            pass

    with patch.object(transport, "_run", side_effect=exchange):
        pipe.send(("ready", os.getpid()))
        assert (
            stdio.run(peer.home, key, Input(), Output(), shared=shared, study_mode=not shared) == 0
        )


def receive(sock):
    assert sock.poll(25), "client timed out"
    return sock.recv()


@contextmanager
def session(peer, key, *, shared=False):
    ctx = multiprocessing.get_context("spawn")
    parent, connection = ctx.Pipe()
    worker = ctx.Process(target=child, args=(connection, peer, key, shared))
    worker.start()
    connection.close()
    try:
        assert receive(parent) == ("ready", worker.pid)
        yield parent, worker
    finally:
        try:
            if worker.is_alive():
                parent.send(b"")
        except (BrokenPipeError, OSError):
            pass
        parent.close()
        worker.join(8)
        if worker.is_alive():
            worker.terminate()
            worker.join(5)
            pytest.fail("synthetic client did not exit")
        assert worker.exitcode in (0, 17)


def send(sock, verb, **params):
    meta = {stdio.VERSION: stdio.MODERN, stdio.CAPS: {}}
    sock.send(
        encode(
            dict(
                jsonrpc="2.0",
                id=1,
                method="tools/call",
                params=dict(name="labmoor_" + verb, arguments=params, _meta=meta),
            )
        )
        + b"\n"
    )


def call(sock, verb, **params):
    send(sock, verb, **params)
    kind, reply, commands = receive(sock)
    assert kind == "reply" and commands.count("submit") <= 1
    return reply


@pytest.mark.parametrize("interrupt", [False, True])
def test_two_processes_one_submission_and_one_original_attempt(peer, interrupt):
    key = open_study(peer)
    slot = study.load(peer.home, key)["trials"][0]
    with session(peer, key) as (first, a), session(peer, key) as (second, b):
        assert a.pid != b.pid != os.getpid()
        send(first, "run_trial", trial=1)
        stage, commands, peer.ref, peer.events = receive(first)
        assert stage == "submit" and commands == ["hello", "preflight", "submit"]
        # While the response is deliberately held, reads see the durable submission fence.
        row = call(second, "get_study")["structuredContent"]["items"][0]
        assert row["phase"] == "IN_FLIGHT" and row["next"] == "CHECK"
        for i in (1, 2):
            blocked = call(second, "run_trial", trial=i)
            assert blocked["isError"] and "CONTROLLER_BUSY" in str(blocked)
        with pytest.raises(Problem, match="CONTROLLER_BUSY"):
            study.close(peer.home, key)
        if interrupt:
            first.send("exit")
            a.join(15)
            assert a.exitcode == 17
        else:
            first.send("return")
            kind, reply, commands = receive(first)
            assert kind == "reply" and not reply["isError"] and commands.count("submit") == 1
        repeat = call(second, "run_trial", trial=1)
        assert repeat["isError"] and "TRIAL_CONSUMED" in str(repeat)
        assert "RECONCILE_FIRST" in str(call(second, "run_trial", trial=2))
        study.close(peer.home, key)
        assert "STUDY_CLOSED" in str(call(second, "get_study"))
    with offline.view(peer.home) as db:
        assert list(db.execute("SELECT id FROM research_runs")) == [(slot["run"],)]
        plan, entry = records.load(db, slot["run"])
        assert plan["attempt"] == slot["attempt"] == peer.ref["attempt"]
        assert entry["phase"] == ("IN_FLIGHT" if interrupt else "OBSERVED")
        assert db.execute(
            "SELECT count(*) FROM research_calls WHERE finished IS NULL"
        ).fetchone() == (int(interrupt),)
    if interrupt:
        # After restart the OS locks are released. Only an original-Attempt read can settle it.
        assert peer.commands.count("submit") == 0
        from labmoor.research import control

        view = control.recover(peer.home, plan["run"], "status", peer.recovery(plan["run"]))
        assert view["execution"] == "RUNNING" and peer.commands[-2:] == ["hello", "status"]


def test_independent_read_scope_and_shared_draft_budget(peer):
    from test_agent_briefs import sample
    from test_agent_live import share

    from labmoor.agent import grants
    from labmoor.research import access

    run = sample(peer)
    grant = share(peer.home, [run], prepare=True)
    viewer = share(peer.home, [run])
    with (
        session(peer, grant, shared=True) as (first, _),
        session(peer, grant, shared=True) as (second, _),
        session(peer, viewer, shared=True) as (third, _),
    ):
        assert call(third, "create_draft", run=1)["isError"]
        for client, start in ((first, 1), (second, 4)):
            result = call(
                client,
                "create_variants",
                run=1,
                budgets=[dict(seconds=start + i) for i in range(3)],
            )
            assert result["structuredContent"]["remaining"] == 8 - (start + 2)
        with access.writer(peer.home):
            assert "CONTROLLER_BUSY" in str(call(second, "create_draft", run=1))
            assert call(third, "scope")["structuredContent"]["runs"] == 1
        denied = call(
            first, "create_variants", run=1, budgets=[dict(seconds=i) for i in range(7, 10)]
        )
        assert "SHARE_LIMIT" in str(denied)
        assert call(second, "list_drafts")["structuredContent"]["remaining"] == 2
        grants.revoke(peer.home, grant)
        for client in (first, second):
            assert "SHARE_CLOSED" in str(call(client, "scope"))
        assert not call(third, "scope")["isError"]
    with offline.view(peer.home) as db:
        assert db.execute("SELECT count(*) FROM research_plans").fetchone() == (7,)
        assert db.execute("SELECT count(*) FROM research_runs").fetchone() == (1,)
