"""P01 direct identity recovery and v3 original-attempt reconciliation. No SSH."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_actions import approved
from test_research_control import peer as peer
from test_workbench_http import action, auth, call, live

from labmoor import state, transport
from labmoor.cli import main
from labmoor.private import Problem, encode
from labmoor.research import actions, control, deployment, records, views

DENIED = "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
SAMPLE = dict(version=1, os="Linux", arch="x86_64", environments=[], cpu=4, memory_mib=8192)


def test_submit_255_p01_inspection_then_original_http_attempt(peer, capsys):
    home = peer.home
    plan, confirm, _ = peer.prepare()
    run = plan["run"]
    mark = state.record_path(home, peer.host, "unverified")

    def lost(*args, **kwargs):
        result = peer.receive(*args, **kwargs)
        if peer.commands[-1] == "submit":
            return None, transport.Capture(b"", b"private failure", 255, DENIED, sent=True)
        return result

    with patch.object(transport, "_run", side_effect=lost), pytest.raises(Problem, match=DENIED):
        approved(home, "launch", dict(plan=plan["id"], confirm=confirm))

    assert mark.exists()
    assert not state.record_path(home, peer.host, "permit").exists()
    before = list(peer.commands)
    with live(home) as app:
        bearer = auth(app)
        index = action(app, bearer, "index")
        assert index["counts"]["uncertain"] == 1
        node = index["nodes"][0]
        assert node["state"] == "UNKNOWN" and node["error"] == "IDENTITY_UNVERIFIED"
        detail = action(app, bearer, "detail", run=run)
        assert detail["phase"] == "AMBIGUOUS" and detail["held"] and detail["needs_check"]
        assert not detail["can_cancel"] and not detail["can_recover"]
        assert detail["recovery_error"] == "IDENTITY_UNVERIFIED"
        assert "private failure" not in json.dumps(detail)
        for op, params in [("refresh", dict(host=node["key"])), ("status", dict(run=run))]:
            args = dict(operation=op, params=params)
            assert call(app, body=dict(action="review", args=args), bearer=bearer)[1] == dict(
                error="IDENTITY_UNVERIFIED"
            )
    assert peer.commands == before

    def cli(*args, status=0):
        result = main(["--home", str(home), *args, "--json"])
        out = capsys.readouterr()
        assert result == status and not out.err
        return json.loads(out.out)

    host = peer.host.id
    grant = (
        "hosts",
        "authorize",
        "--host",
        host,
        "--known-hosts",
        peer.host.known_hosts,
        "--system",
    )
    key = cli(*grant)["binding"]
    assert cli(*grant, "--confirm", key)["authorized"]
    assert mark.exists()
    doctor = ("doctor", "--host", host, "--refresh", "--record-transport")
    timeout = transport.Capture(b"", b"", None, "SSH_TIMEOUT", sent=True)
    with patch.object(transport, "_run", return_value=(None, timeout)):
        cli(*doctor, status=3)
    assert mark.exists()

    def permitted(argv, payload, timeout, **kwargs):
        assert argv == transport.invocation(peer.host)
        assert json.loads(payload) == dict(system=True, gpu=False, envs=[])
        assert "StrictHostKeyChecking=yes" in argv
        return None, transport.Capture(encode(SAMPLE), b"", 0, "OK", sent=True)

    with patch.object(transport, "_run", side_effect=permitted) as inspect:
        cli(*doctor)
        assert inspect.call_count == 1
    assert not mark.exists()
    assert not cli("hosts", "revoke", "--host", host)["authorized"]
    assert not state.record_path(home, peer.host, "permit").exists()
    assert peer.commands == before
    with live(home) as app:
        bearer = auth(app)
        detail = action(app, bearer, "detail", run=run)
        assert detail["recovery_error"] is None and detail["can_recover"]
        assert detail["error"] == DENIED and detail["held"] and detail["needs_check"]
        for op in ("status", "sync"):
            args = dict(run=run)
            if op == "sync":
                args.update(names=["stdout", "stderr"])
            proposal = action(app, bearer, "review", operation=op, params=args)
            assert proposal["attempt"] == plan["attempt"]
            action(app, bearer, "approve", id=proposal["id"], digest=proposal["digest"])
        recovered = action(app, bearer, "detail", run=run)
        assert recovered["execution"] == "RUNNING" and not recovered["needs_check"]
        assert recovered["error"] is None
        assert recovered["logs"]["stdout"]["text"] == "hello"
    assert peer.commands == [*before, "hello", "status", "hello", "read"]
    assert peer.commands.count("submit") == 1
    with records.transaction(home) as db:
        assert records.keys(db) == [run]
        assert records.reservations(db)[0]["run_id"] == run


@pytest.mark.parametrize("case", ["trust", "credential", "managed", "bootstrap", "installation"])
def test_changed_binding_does_not_create_cancel_intent_or_hide_local_result(peer, case):
    plan, confirm, grant = peer.prepare()
    home = peer.home
    run = plan["run"]
    control.apply(home, plan["id"], confirm, grant)
    approved(home, "sync", dict(run=run, names=["stdout"]))
    rec = peer.recovery(run)
    pending = actions.preview(home, "cancel", dict(run=run))
    before = list(peer.commands)
    code = "IDENTITY_INVALIDATED"
    if case == "trust":
        Path(peer.host.known_hosts).write_text("new public reference")
    elif case == "credential":
        Path(peer.host.identity_file).write_text("new synthetic key metadata")
    elif case == "managed":
        (home / "managed").mkdir()
        (home / "managed" / "unverified-worker.json").touch()
        code = "IDENTITY_UNVERIFIED"
    elif case == "installation":
        with records.transaction(home) as db:
            db.execute("update research_deployments set state='INSTALLED'")
        code = "DEPLOYMENT_CHANGED"
    else:
        code = "RUNNER_CHANGED"

    command = "different" if case == "bootstrap" else deployment.command()
    with patch.object(deployment, "command", return_value=command):
        detail = views.detail(home, run)
        assert detail["recovery_error"] == code
        assert detail["needs_check"] and detail["execution"] == "RUNNING"
        assert detail["logs"]["stdout"]["text"] == "hello"
        assert not any(detail[k] for k in ("can_cancel", "can_recover", "can_follow"))
        assert all(not row["can_read"] and not row["can_collect"] for row in detail["files"])
        assert views.index(home)["counts"]["uncertain"] == 1
        with pytest.raises(Problem, match=code):
            actions.preview(home, "status", dict(run=run))
        with pytest.raises(Problem, match=code):
            actions.perform(home, pending, actions.approved(pending, "workbench"))
        with pytest.raises(Problem, match=code):
            control.recover(home, run, "cancel", rec)
    assert control.existing(home, run)[1]["cancel"] is None
    assert before == peer.commands
