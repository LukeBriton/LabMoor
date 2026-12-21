"""Synthetic peer for check-coexistence. Run only in its disposable installed venv."""

import json
import sys
from pathlib import Path
from unittest.mock import patch


def main():
    import labmoor

    root = Path.cwd()
    prefix = Path(sys.prefix)
    assert sys.flags.isolated and prefix.parent == root and prefix.name in ("old", "new")
    assert Path(labmoor.__file__).is_relative_to(prefix)
    # Resolve the wheel before adding only the fixture modules and pytest support.
    sys.path.extend([str(Path(__file__).parent), sys.argv[1]])
    import pytest
    from test_agent_live import share
    from test_research_control import Local
    from test_research_download import Output, checkpoint_bytes
    from test_research_reading import advance, finish
    from test_workbench_http import action, auth, live

    from labmoor import inventory, transport
    from labmoor.agent import menus, study, study_tools, tools
    from labmoor.private import Problem, digest
    from labmoor.research import control, object_reader, offline, protocol, records, verification
    from labmoor.scheduling import store

    home = root / "控制器"
    request = json.load(sys.stdin)
    step, state = request["step"], request["state"]
    if step == "future":
        with pytest.raises(Problem, match="LEDGER_VERSION"), records.transaction(home):
            raise AssertionError("future ledger accepted downstream")
        return {"refused": True}
    if step == "legacy-writer":
        before = (home / "execution" / "ledger.sqlite3").read_bytes()
        with patch.object(transport, "_run", side_effect=AssertionError):
            with pytest.raises(Problem, match="INVALID_MESSAGE"):
                control.prepare(home, state["input"])
        assert (home / "execution" / "ledger.sqlite3").read_bytes() == before
        return {"refused": True}
    if step in ("launch", "multicore", "unlimited", "bounded", "dual"):
        # Exercise exactly the generation supported by both installations.
        peer = Local(root, version=state["version"])
    else:
        peer = object.__new__(Local)
        peer.home = home
        peer.host = inventory.inventory(home)[0]
        assert peer.host.address == "node.invalid"
        peer.mode = None
        peer.live = True
        peer.pending = False
        peer.commands = []
        for field in ("node", "plan", "proof", "ref", "events"):
            setattr(peer, field, state[field])
    peer.raw = b""
    size = object_reader.RANGE + 257
    peer.payloads = {
        "stdout": b"A" * protocol.CHUNK + b" tail\n",
        "metrics.json": b'{"loss":0.125}',
    }
    with patch.object(transport, "_run", side_effect=peer.receive):
        if step in ("multicore", "unlimited", "bounded", "dual"):
            peer.setup()
            if step == "multicore":
                peer.input["cpu"] = 4
            elif step == "dual":
                from test_research_dual import dual

                dual(peer)
            elif step == "unlimited":
                peer.input["seconds"] = 0
            plan, confirm, grant = peer.prepare()
            assert peer.plan["version"] == state["version"]
            assert control.apply(home, plan["id"], confirm, grant)["held"]
            assert verification.verify(home)["ok"]
            return dict(
                input=dict(
                    peer.input,
                    cpu=1,
                    seconds=30,
                    argv=["other"],
                    gpu_count=0,
                    min_free_mib=0,
                    environment=None,
                )
            )
        if step == "launch":
            assert peer.plan["version"] == state["version"]
            peer.setup()
            if state["version"] != "research-3.1":
                peer.input["cpu"] = 4
            if state["version"] in ("research-3.3", "research-3.4"):
                peer.input["seconds"] = 0
            plan, confirm, grant = peer.prepare()
            peer.mode = "lose-submit"
            with pytest.raises(Problem, match="SSH_TIMEOUT"):
                control.apply(home, plan["id"], confirm, grant)
            assert peer.commands.count("submit") == 1
            return dict(
                run=plan["run"],
                attempt=plan["attempt"],
                pid=plan["id"],
                confirm=confirm,
                grant=grant,
                **{k: getattr(peer, k) for k in ("node", "plan", "proof", "ref", "events")},
            )

        run = state["run"]
        if step == "recover":
            result = control.apply(home, state["pid"], state["confirm"], state["grant"])
            assert result["phase"] == "AMBIGUOUS" and result["held"] and not peer.commands
            with offline.view(home) as db:
                assert len(store.reservations(db, "p01-cache")) == 1
            current = control.recover(home, run, "status", peer.recovery(run))
            assert current["execution"] == "RUNNING" and current["attempt"] == state["attempt"]
            assert peer.commands == ["hello", "status"]
            peer.payloads["epoch.pt"] = checkpoint_bytes(size)
            finish(peer, run)
            control.recover(home, run, "read", peer.recovery(run), names=["stdout"])
            assert "submit" not in peer.commands
        elif step == "resume":
            peer.events = state["events"]
            peer.live = False
            control.recover(
                home, run, "read", peer.recovery(run), names=["stdout", "stderr", "metrics.json"]
            )
            assert peer.commands == ["hello", "read"]
        else:
            raise ValueError("unknown step")

    output = Output(peer, size=size, existing_run=run)
    with patch.object(transport, "_run", side_effect=output.read):
        partial = step == "recover"
        expected = 0 if partial else object_reader.RANGE
        ticket = output.open()
        assert ticket["offset"] == expected
        receipt = advance(output.app, ticket)
        assert [req["offset"] for req in output.calls] == [expected]
        if partial:
            assert receipt["offset"] == object_reader.RANGE
            output.app.handle("stop", dict(ticket=receipt["ticket"]))
            assert not output.target.exists()
        else:
            assert receipt["outcome"] == "VERIFIED" and receipt["bytes"] == 257
            assert output.target.read_bytes() == output.payload
        output.app.reader.close()

    with offline.view(home) as db:
        assert records.keys(db) == [run] and not store.reservations(db, "p01-cache")
        assert db.execute(
            "SELECT count(*) FROM audit WHERE operation='research-send-fence'"
        ).fetchone() == (1,)
        assert db.execute(
            "SELECT start FROM research_segments WHERE run=? AND name='stdout' ORDER BY start",
            (run,),
        ).fetchall() == ([(0,)] if partial else [(0,), (protocol.CHUNK,)])

    with live(home) as server:
        token = auth(server)
        assert action(server, token, "index")["controller_version"] == labmoor.__version__
        detail = action(server, token, "detail", run=run)
        assert detail["attempt"] == state["attempt"] and detail["execution"] == "SUCCEEDED"
    assert verification.verify(home)["ok"]
    state["events"] = peer.events
    if not partial:
        state["share"] = share(home, [run], prepare=True)
        state["monitor"] = share(home, [run])
    full = dict(
        hosts=True, projects=True, runs=True, logs=True, metrics=True, prepare=True, request=True
    )
    active = tools.definitions(True) + menus.definitions(full) + study_tools.menu(study.MAX_TRIALS)
    schemas = {item["name"]: [item["inputSchema"], item["outputSchema"]] for item in active}
    state["catalog"] = digest(schemas)
    state["schemas"] = schemas
    return state


if __name__ == "__main__":
    print(json.dumps(main()))
