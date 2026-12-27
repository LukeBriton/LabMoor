"""Cross-check the same offline evidence through the CLI and a real local HTTP session."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_workbench_http import action, auth, call, live

from labmoor import state, transport
from labmoor.cli import main
from labmoor.private import digest
from labmoor.research import control, records, recovery


def inspect_cli(capsys, home, *args, expected=0):
    code = main(["--home", str(home), "research", "recovery", *args, "--json"])
    out, err = capsys.readouterr()
    assert code == expected and not err and str(home) not in out
    data = json.loads(out)
    assert data["ok"] is (not expected)
    assert "recovery" not in data if expected else "error" not in data
    return data.get("recovery") or data["error"]["code"]


def test_read_commands_do_not_initialize_or_invoke_any_transport(tmp_path, capsys):
    home = tmp_path / "new & 研究"
    with patch.object(transport, "_run", side_effect=AssertionError):
        assert inspect_cli(capsys, home, expected=3) == "LEDGER_MISSING"
        for args in (
            ["--limit", "0"],
            ["--limit", "26"],
            ["--before", "invalid"],
            ["--run", "invalid"],
            ["--limit", "1", "--run", "f" * 36],
            ["--before", "x", "--run", "y"],
            ["--host", "private"],
            ["--approve"],
        ):
            assert inspect_cli(capsys, home, *args, expected=2) in {
                "INVALID_REQUEST",
                "INVALID_ARGUMENTS",
            }
    assert not home.exists()


def test_single_snapshot_clock_and_original_history_across_clients(peer, capsys):
    key = begin(peer)
    path = peer.home / "execution" / "ledger.sqlite3"
    request = dict(action="recovery", args={"run": key})
    found = recovery.inspect(peer.home, {"run": key})["items"][0]
    threshold = datetime.fromisoformat(found["observed_at"]) + timedelta(seconds=records.STATUS_AGE)
    original = path.read_bytes()
    with (
        live(peer.home, authorize=lambda _: pytest.fail("unauthorized prompt")) as server,
        patch.object(transport, "_run", side_effect=AssertionError),
    ):
        assert call(server, body=request)[0] == 401
        bearer = auth(server)
        with patch.object(state, "now", return_value=threshold):
            report = inspect_cli(capsys, peer.home, "--run", key)
            assert report["at"] == threshold.isoformat()
            assert report["items"][0]["observation"] == "STALE"
            assert report["items"][0]["next_step"] == "RECONCILE_ORIGINAL"
            assert report == action(server, bearer, "recovery", run=key)
            assert report == recovery.inspect(peer.home, {"run": key})
            listed = inspect_cli(capsys, peer.home, "--limit", "1")
            assert action(server, bearer, "recovery", limit=1) == listed
            assert listed["held"] == 1 and listed["items"] == report["items"]
            older = inspect_cli(capsys, peer.home, "--before", key, "--limit", "1")
            assert older["held"] == 1 and not older["items"]
            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(lambda _: action(server, bearer, "recovery"), range(6)))
            assert results == [listed] * len(results)
        for args in (dict(run=key, limit=1), dict(before=None), dict(extra="secret")):
            status, data = call(server, body=dict(request, args=args), bearer=bearer)
            assert (status, data) == (400, {"error": "INVALID_REQUEST"})
    assert path.read_bytes() == original
    finish(peer, key)
    archived = inspect_cli(capsys, peer.home, "--run", key)
    assert archived["held"] == 0 and archived["items"][0]["proof"] == "TERMINAL"
    assert not inspect_cli(capsys, peer.home)["items"]


def test_authenticated_damage_returns_no_partial_totals_or_private_errors(peer, capsys):
    key = begin(peer)
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM audit WHERE subject=? AND operation='research-reserve'", (key,))
    body = dict(action="recovery", args={})
    with live(peer.home) as service:
        status, result = call(service, body=body, bearer=auth(service))
        assert (status, result) == (400, {"error": "RESERVATION_HISTORY"})
    assert inspect_cli(capsys, peer.home, expected=5) == "RESERVATION_HISTORY"


def test_unknown_attempt_retains_local_reservation_and_expiry_is_read_once(peer):
    plan, confirm, grant = peer.prepare()
    control.reservation(peer.home, plan["id"], confirm, grant)
    from labmoor.research import offline

    queries = []
    with offline.view(peer.home) as db:
        db.set_trace_callback(queries.append)
        result = recovery._read(peer.home, db, {})
        db.set_trace_callback(None)
    assert sum("FROM research_grants WHERE id=" in q for q in queries) == 1
    assert result["network"] is False
    assert result["items"][0]["next_step"] == "CHECK_SENDER"
    assert result["evidence"] == digest({k: v for k, v in result.items() if k != "evidence"})
