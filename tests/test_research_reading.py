"""One-use explicit continuation tickets. All network traffic is synthetic."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_workbench_http import action, auth, call, live

from labmoor import state
from labmoor.private import Problem, digest
from labmoor.research import access, actions, control, evidence, reading, records, results
from labmoor.research import protocol as wire
from labmoor.snapshot import policy
from labmoor.workbench.service import Service


def begin(peer):
    plan, confirm, grant = peer.prepare()
    view = control.apply(peer.home, plan["id"], confirm, grant)
    assert view["execution"] == "RUNNING"
    return plan["run"]


def finish(peer, run, *, notify=True, outputs=("metrics.json",), code=0, truncated=False):
    files = []
    for name, kind in (
        ("stdout", "log"),
        ("stderr", "log"),
        *((name, "artifact") for name in outputs),
        ("epoch.pt", "checkpoint"),
    ):
        payload = peer.payloads.get(name, peer.raw)
        files.append(
            dict(
                name=name,
                kind=kind,
                identity=digest("stream"),
                bytes=len(payload),
                sha256=None if kind == "checkpoint" else policy.hash_bytes(payload),
                truncated=truncated and name == "stderr",
                error=None,
            )
        )
    peer.events.append(
        evidence.event(
            peer.ref, peer.events, "exited", dict(files=files, output_error=False, code=code)
        )
    )
    peer.live = False
    if notify:
        assert control.recover(peer.home, run, "status", peer.recovery(run))["execution"] == (
            "SUCCEEDED" if code == 0 else "FAILED"
        )


def start(app, run, mode="follow", names=wire.LOGS):
    proposal = app.handle("review", dict(operation=mode, params=dict(run=run, names=list(names))))
    assert proposal["actions"] == ["hello", "read"]
    assert proposal["window"]["rounds"] == (12 if mode == "follow" else 16)
    data = app.handle("approve", {key: proposal[key] for key in ("id", "digest")})
    assert data["run"] == run and "grant" not in data["window"]
    return data["window"]


def advance(app, step):
    return app.handle("pull", dict(ticket=step["ticket"]))


def test_progress_scope_rotation_and_end(peer):
    home = peer.home
    run = begin(peer)
    app = Service(home)
    original = len(peer.commands)
    initial = start(app, run)
    assert original == len(peer.commands) and initial["completed"] == 0
    grant = app.reader.current.grant
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        control.recover(home, run, "read", grant, names=["stdout"])
    first = advance(app, initial)
    assert first["completed"] == 1 and first["ticket"] != initial["ticket"]
    assert first["bytes"] == len(peer.raw) * 2
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, initial)
    with pytest.raises(Problem):
        app.handle("pull", dict(ticket=first["ticket"], names=["metrics.json"]))
    item = app.reader.current
    peer.raw += b"step 5\n"
    finish(peer, run, notify=False)
    with patch.object(reading.time, "monotonic", return_value=item.after + 0.01):
        last = advance(app, first)
    assert last["ticket"] is None and last["outcome"] == "VERIFIED"
    assert last["bytes"] == 2 * len(peer.raw)
    assert peer.commands[original:] == ["hello", "read", "read"]
    assert results.export(home, run, "stdout").read_bytes() == peer.raw
    with records.transaction(home) as db:
        assert db.execute("SELECT revoked FROM research_grants WHERE id=?", (grant,)).fetchone()[0]
    assert app.reader.current is None


def test_collect_multichunk_and_resume_without_checkpoint(peer):
    app = Service(peer.home)
    run = begin(peer)
    with pytest.raises(Problem, match="NOT_TERMINAL"):
        start(app, run, "collect")
    peer.payloads.update(
        stdout=b"x" * (2 * wire.CHUNK + 17), stderr=b"", **{"metrics.json": b"a" * (wire.CHUNK + 1)}
    )
    finish(peer, run)
    with pytest.raises(Problem, match="FOLLOW_UNAVAILABLE"):
        start(app, run)
    with pytest.raises(Problem, match="NOT_ALLOWED"):
        start(app, run, "collect", ["epoch.pt"])
    current = start(app, run, "collect", ["stdout", "stderr", "metrics.json"])
    position = len(peer.commands)
    first = advance(app, current)
    assert first["bytes"] == 2 * wire.CHUNK
    assert app.reader.current.names == ["stdout", "metrics.json"]
    stopped = app.handle("stop", dict(ticket=first["ticket"]))
    assert stopped["outcome"] == "STOPPED" and not stopped["ticket"]
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, first)
    assert peer.commands[position:] == ["hello", "read"]
    with pytest.raises(Problem, match="ALREADY_VERIFIED"):
        start(app, run, "collect", ["stderr"])
    new_app = Service(peer.home)
    resumed = start(new_app, run, "collect", ["stdout", "metrics.json"])
    next_step = advance(new_app, resumed)
    assert next_step["bytes"] == wire.CHUNK + 1 and new_app.reader.current.names == ["stdout"]
    final = advance(new_app, next_step)
    assert final["outcome"] == "VERIFIED" and final["bytes"] == wire.CHUNK + 18
    for name, content in peer.payloads.items():
        assert results.export(peer.home, run, name).read_bytes() == content


@pytest.mark.parametrize(
    "fault,code",
    [
        ("early", "SERIES_EARLY"),
        ("late", "SERIES_EXPIRED"),
        ("modified", "REVIEW_REQUIRED"),
        ("offline", "SSH_TIMEOUT"),
        ("integrity", "INVALID_CHUNK"),
        ("restart", "SERIES_CLOSED"),
    ],
)
def test_read_sequence_stops_on_uncertain_or_replayed_step(peer, fault, code):
    home = peer.home
    run = begin(peer)
    app = Service(home)
    current = start(app, run)
    if fault == "early":
        current = advance(app, current)
    if fault == "late":
        app.reader.current.deadline = 0
    if fault == "modified":
        control.recover(home, run, "read", peer.recovery(run), names=["stdout"])
    if fault == "offline":
        peer.mode = "lose-read"
    if fault == "integrity":
        peer.mode = "bad-chunk"
    if fault == "restart":
        app.reader.close()
        app = Service(home)
    with pytest.raises(Problem, match=code):
        advance(app, current)
    before = len(peer.commands)
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, current)
    assert before == len(peer.commands)
    assert app.reader.current is None
    entry = control.existing(home, run)[1]
    assert entry["phase"] == "OBSERVED" and entry["status"]["execution"] == "RUNNING"
    if fault in ("offline", "integrity"):
        assert entry["copies"] == {} and entry["error"] == code
    assert peer.commands.count("submit") == 1


def test_http_ticket_restart_expiry_and_concurrency(peer):
    run = begin(peer)
    with live(peer.home) as app:
        bearer = auth(app)
        req = action(
            app, bearer, "review", operation="follow", params=dict(run=run, names=list(wire.LOGS))
        )
        head = action(app, bearer, "approve", id=req["id"], digest=req["digest"])["window"]
        body = dict(action="pull", args=dict(ticket=head["ticket"]))
        assert call(app, body=body)[0] == 401
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: call(app, bearer=bearer, body=body), range(2)))
        assert sorted(code for code, _ in responses) == [200, 400]
        active = next(r["result"] for code, r in responses if code == 200)
        assert peer.commands.count("read") == 1
    with live(peer.home) as app:
        bearer = auth(app)
        body["args"]["ticket"] = active["ticket"]
        assert call(app, bearer=bearer, body=body)[1] == dict(error="SERIES_CLOSED")


def test_private_window_cannot_outlast_recovery_authority(peer):
    run = begin(peer)
    review = actions.preview(peer.home, "follow", dict(run=run, names=list(wire.LOGS)))
    until = state.now() + timedelta(seconds=115)
    approval = actions.Decision(
        "private-policy", digest(review), digest("fixture"), until.isoformat()
    )
    reader = reading.Reader(peer.home)
    with pytest.raises(Problem, match="SERIES_REQUIRED"):
        actions.perform(peer.home, review, approval)
    body = reader.start(review, approval)
    assert body["expires"] == (until - timedelta(seconds=95)).isoformat()
    grant = reader.current.grant
    with patch.object(state, "now", return_value=until):
        reader.expire()
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        reader.step(body["ticket"])
    with access.transaction(peer.home) as db:
        assert db.execute("SELECT revoked FROM research_grants WHERE id=?", (grant,)).fetchone()[0]
    assert peer.commands.count("read") == 0


def test_cli_collect_requires_operator_then_verifies_each_step(peer, capsys):
    from test_research_cli import call as cli

    run = begin(peer)
    opts = ["--run", run]
    assert cli(capsys, peer.home, "follow", *opts, status=3)["error"]["code"] == "OPERATOR_REQUIRED"
    assert peer.commands.count("read") == 0
    peer.payloads["stdout"] = b"a" * (wire.CHUNK + 7)
    finish(peer, run)
    with patch("labmoor.operation.confirm") as confirmation:
        result = cli(capsys, peer.home, "collect", *opts, "--name", "stdout")
    assert result["transfer"]["outcome"] == "VERIFIED"
    assert result["transfer"]["completed"] == 2 and not result["transfer"]["ticket"]
    assert peer.commands.count("read") == 2 and confirmation.call_count == 1


def test_follow_time_and_round_limits_and_no_auto_resume(peer):
    run = begin(peer)
    app = Service(peer.home)
    current = start(app, run)
    for turn in range(12):
        item = app.reader.current
        assert item and item.count == turn
        with patch.object(
            reading.time, "monotonic", return_value=max(item.after, item.deadline - 180) + 0.1
        ):
            current = advance(app, current)
    assert not current["ticket"] and current["outcome"] == "LIMIT"
    assert peer.commands.count("read") == 12 and app.reader.current is None
    with pytest.raises(Problem):
        advance(app, current)


def test_follow_stops_on_lost_remote_supervisor(peer):
    run = begin(peer)
    app = Service(peer.home)
    current = start(app, run)
    peer.live = False
    last = advance(app, current)
    assert last["outcome"] == "RECONCILE" and last["ticket"] is None
    assert control.existing(peer.home, run)[1]["status"]["execution"] == "UNKNOWN"
    with pytest.raises(Problem, match="FOLLOW_UNAVAILABLE"):
        start(app, run)
    assert peer.commands.count("read") == 1
