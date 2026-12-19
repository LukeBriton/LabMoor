"""Same-record recovery over explicit synthetic alternatives. No real network."""

from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import inventory, state, transport
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import (
    access,
    actions,
    connections,
    control,
    deployment,
    offline,
    route_recovery,
    route_registry,
    verification,
    workspace,
)
from labmoor.scheduling import store
from labmoor.workbench.service import Service


def fields(peer, run, index=1, *, address=None, account=None, trust=None, extra=""):
    alias = f"second{index}"
    home = peer.home.parent
    dest = address or f"alternative-{index}.invalid"
    credential = home / ("测试-" + alias + ".pem")
    credential.write_text("synthetic identity", encoding="utf8")
    known = home / (alias + ".hosts")
    known.write_text(f"[{dest}]:2222 ssh-ed25519 " + "A" * 64 + "\n", encoding="ascii")
    config = home / (alias + ".conf")
    config.write_text(
        f"Host {alias}\nHostName {dest}\nUser {account or peer.host.user}\nPort 2222\n"
        f'IdentityFile "{credential.as_posix()}"\n'
        f'UserKnownHostsFile "{Path(trust or known).as_posix()}"\n' + extra,
        encoding="utf8",
    )
    return dict(
        home=peer.home,
        run=run,
        config=config,
        alias=alias,
        network="institution-vpn",
        priority=90 - index,
    )


def register(peer, run, index=1):
    spec = fields(peer, run, index)
    review = route_registry.register(**spec, confirm=None)
    result = route_registry.register(**spec, confirm=review["confirm"])
    assert result["saved"] and not result["verified"] and result["route"] == review["route"]
    return result["route"]


def review(peer, run, key):
    return actions.preview(peer.home, "route-status", dict(run=run, route=key))


def send(peer, item):
    return actions.perform(peer.home, item, actions.approved(item, "terminal"))


def test_route_selection_preserves_deployment_attempt_and_reservations(peer, capsys):
    run = begin(peer)
    home = peer.home
    plan, entry = control.existing(home, run)
    before = list(peer.commands)
    with offline.view(home) as db:
        prior = connections.history(db, peer.host.id)
        outstanding = store.reservations(db, "p01-cache")
    with patch.object(transport, "_run", side_effect=AssertionError):
        a = register(peer, run)
        b = register(peer, run, 2)
        listed = call(capsys, home, "routes", "--run", run)["routes"]
        assert [x["key"] for x in listed["items"]] == [b, a]
        assert all(x["current"] == "UNKNOWN" and x["state"] == "UNTESTED" for x in listed["items"])
        app = Service(home)
        assert app.handle("routes", dict(run=run)) == listed
        item = app.handle("review", dict(operation="route-status", params=dict(run=run, route=a)))
        assert item["attempt"] == plan["attempt"] and item["actions"] == ["hello", "status"]
        assert item["route"]["key"] == a
        for word in (str(home), "alternative-", ".invalid", ".pem", peer.host.user, "second1"):
            assert word.encode() not in encode([listed, item])
    seen = []

    def receive(argv, *args, **options):
        seen.append(argv[-2])
        assert argv[-2] == "alternative-1.invalid" and argv[-1] == deployment.command()
        assert "StrictHostKeyChecking=yes" in argv and "ForwardAgent=no" in argv
        return peer.receive(argv, *args, **options)

    with patch.object(transport, "_run", side_effect=receive):
        result = app.handle("approve", dict(id=item["id"], digest=item["digest"]))
    assert result["attempt"] == plan["attempt"] and result["run"] == run
    assert len(seen) == 2 and peer.commands[len(before) :] == ["hello", "status"]
    assert peer.commands.count("submit") == 1 and inventory.inventory(home) == [peer.host]
    with offline.view(home) as db:
        assert connections.history(db, peer.host.id) == prior
        assert store.reservations(db, "p01-cache") == outstanding
        assert db.execute("SELECT count(*) FROM research_runs").fetchone() == (1,)
        grant = decode(
            db.execute("SELECT body FROM research_grants ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        )
        assert grant["policy"] == "route-status-1" and grant["via"]["key"] == a
        assert db.execute(
            "SELECT revoked FROM research_grants ORDER BY rowid DESC LIMIT 1"
        ).fetchone()[0]
    current = route_recovery.inspect(home, run)["items"]
    assert current[1]["state"] == "VERIFIED" and current[0]["state"] == "UNTESTED"
    assert current[1]["transport"] == "OK" and current[1]["current"] == "UNKNOWN"
    finish(peer, run, notify=False)
    with patch("labmoor.operation.confirm", return_value=None) as prompt:
        data = call(capsys, home, "route-status", "--run", run, "--route", b)
    assert prompt.call_count == 1 and data["experiment"]["run"] == run
    final, now = control.existing(home, run)
    assert (
        final == plan and now["submission"] == entry["submission"] and now["phase"] == "SUCCEEDED"
    )
    with offline.view(home) as db:
        assert not store.reservations(db, "p01-cache")
    assert verification.verify(home)["ok"]
    assert peer.commands.count("submit") == 1


@pytest.mark.parametrize(
    "issue", ["wrong-account", "proxy", "alias", "known", "wildcard", "replaced", "pin", "invalid"]
)
def test_reject_redirects_mixed_or_changed_trust_without_ssh(peer, issue):
    run = begin(peer)
    before = list(peer.commands)
    spec = fields(
        peer,
        run,
        account="other" if issue == "wrong-account" else None,
        extra="ProxyCommand echo unsafe\n" if issue == "proxy" else "",
        trust=peer.host.known_hosts if issue == "known" else None,
    )
    trust = peer.home.parent / "second1.hosts"
    if issue == "alias":
        spec["alias"] = peer.host.alias
    if issue == "wildcard":
        trust.write_text("* ssh-ed25519 " + "A" * 64)
    if issue == "invalid":
        spec["network"] = "ProxyJump"
    with pytest.raises(Problem):
        proposal = route_registry.register(**spec, confirm=None)
        if issue == "replaced":
            (peer.home.parent / "测试-second1.pem").write_text("different metadata")
        if issue == "pin":
            trust.write_text(trust.read_text().replace("A" * 64, "B" * 64))
        route_registry.register(**spec, confirm=proposal["confirm"])
    assert route_recovery.inspect(peer.home, run)["items"] == []
    assert peer.commands == before


@pytest.mark.parametrize("fault", ["wrong-node", "mismatch", "timeout", "auth", "lost-reply"])
def test_route_failure_is_quarantined_or_explicitly_recoverable_and_never_resubmits(peer, fault):
    run = begin(peer)
    home = peer.home
    key = register(peer, run)
    original = control.existing(home, run)
    before = list(peer.commands)
    observed = review(peer, run, key)
    seen = []

    def receive(argv, payload, *args, **kwargs):
        seen.append(argv[-2])
        if fault == "auth":
            return None, transport.Capture(
                b"", b"host key verification failed", 255, "SSH_TRUST_AUTH_OR_CONNECTION_FAILED"
            )
        if fault == "timeout":
            return None, transport.Capture(b"", b"", None, "SSH_TIMEOUT")
        if fault == "mismatch":
            peer.mode = "incompatible"
        if fault == "wrong-node":
            return None, transport.Capture(b'{"refused":"NODE_CHANGED"}\n', b"", 0, "OK", sent=True)
        if fault == "lost-reply":
            peer.mode = "lose-status"
        return peer.receive(argv, payload, *args, **kwargs)

    with patch.object(transport, "_run", side_effect=receive), pytest.raises(Problem):
        send(peer, observed)
    assert len(seen) == (2 if fault == "lost-reply" else 1) and set(seen) == {
        "alternative-1.invalid"
    }
    assert control.existing(home, run) == original
    assert peer.commands.count("submit") == before.count("submit") == 1
    assert not state.record_path(home, peer.host, "unverified").exists()
    item = route_recovery.inspect(home, run)["items"][0]
    assert item["state"] == ("TIMEOUT" if fault in ("timeout", "lost-reply") else "BLOCKED")
    if item["state"] == "BLOCKED":
        with pytest.raises(Problem, match="ROUTE_BLOCKED"):
            review(peer, run, key)
    peer.mode = None
    primary = actions.preview(home, "status", dict(run=run))
    assert send(peer, primary)["run"] == run
    assert peer.commands.count("submit") == 1


def test_approval_deadline_retirement_and_original_isolation(peer, capsys):
    run = begin(peer)
    home = peer.home
    spec = fields(peer, run)
    args = [
        "register-route",
        "--run",
        run,
        "--config",
        spec["config"],
        "--alias",
        spec["alias"],
        "--network",
        "native",
    ]
    preview = call(capsys, home, *args)["registration"]
    assert not preview["saved"]
    saved = call(capsys, home, *args, "--confirm", preview["confirm"])["registration"]
    key = saved["route"]
    before = list(peer.commands)
    item = review(peer, run, key)
    with (
        patch.object(state, "now", return_value=state.now() + timedelta(seconds=91)),
        pytest.raises(Problem, match="APPROVAL_EXPIRED"),
    ):
        send(peer, item)
    with pytest.raises(Problem):
        route_registry.register(**spec, confirm=None)
    mark = state.record_path(home, peer.host, "unverified")
    mark.parent.mkdir(exist_ok=True)
    mark.write_bytes(b"{}")
    with pytest.raises(Problem, match="IDENTITY_UNVERIFIED"):
        review(peer, run, key)
    mark.unlink()
    args = ["retire-route", "--route", key]
    proposal = call(capsys, home, *args)["registration"]
    assert call(capsys, home, *args, "--confirm", proposal["confirm"])["registration"]["retired"]
    with pytest.raises(Problem, match="ROUTE_UNAVAILABLE"):
        send(peer, item)
    assert route_recovery.inspect(home, run)["items"][0]["state"] == "RETIRED"
    assert peer.commands == before
    assert peer.home.parent / "测试-second1.pem" in workspace.protected_files(home)


def test_only_approved_session_may_send_exact_frames(peer):
    run = begin(peer)
    home = peer.home
    key = register(peer, run)
    item = review(peer, run, key)
    grant = actions.consume(home, item, actions.approved(item, "terminal"))
    args = item["request"]
    try:
        with pytest.raises(Problem, match="APPROVAL_CLOSED"):
            actions.consume(home, item, actions.approved(item, "terminal"))
        for op, command in (
            ("cancel", "untrusted"),
            ("hello", "untrusted"),
            ("status", deployment.command()),
        ):
            with pytest.raises(Problem):
                access.exchange(
                    home,
                    peer.host,
                    grant,
                    op,
                    args["scope"],
                    command,
                    b"untrusted",
                    attempt=args["recovery"],
                )
        with pytest.raises(Problem):
            control.recover(home, run, "status", grant)
        with pytest.raises(Problem):
            control.recover(home, run, "read", grant)
    finally:
        access.revoke(home, grant)
    assert peer.commands.count("submit") == 1
    assert digest(item["request"]["details"]["via"]) != args["scope"]


def test_independent_trust_cannot_change_between_hello_and_status(peer):
    run = begin(peer)
    home = peer.home
    key = register(peer, run)
    shown = review(peer, run, key)
    previous = control.existing(home, run)
    before = len(peer.commands)

    def swap(*args, **kwargs):
        output = peer.receive(*args, **kwargs)
        trust = home.parent / "second1.hosts"
        trust.write_text(trust.read_text().replace("A" * 64, "C" * 64))
        return output

    with (
        patch.object(transport, "_run", side_effect=swap),
        pytest.raises(Problem, match="ROUTE_CHANGED"),
    ):
        send(peer, shown)
    assert peer.commands[before:] == ["hello"]
    assert control.existing(home, run) == previous
    assert route_recovery.inspect(home, run)["items"][0]["state"] == "BLOCKED"


def test_route_history_binds_each_review_and_verified_transport(peer):
    run = begin(peer)
    home = peer.home
    first = register(peer, run)
    a = review(peer, run, first)
    stale = review(peer, run, first)
    send(peer, a)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        send(peer, stale)
    send(peer, review(peer, run, first))
    assert route_recovery.inspect(home, run)["items"][0]["same_attempt"]
    with access.transaction(home) as db:
        db.execute(
            "DELETE FROM research_calls WHERE host=? AND rowid="
            "(SELECT max(rowid) FROM research_calls)",
            (route_recovery.channel(first),),
        )
    with pytest.raises(Problem, match="ROUTE_HISTORY"):
        review(peer, run, first)
    original = Service(home).handle("detail", dict(run=run))
    assert original["routes"] is None and original["can_recover"]
    assert peer.commands.count("submit") == 1


def test_ambiguous_send_uses_one_receipt_and_the_original_run(peer):
    home = peer.home
    peer.mode = "lose-submit"
    plan, confirm, grant = peer.prepare()
    with pytest.raises(Problem):
        control.apply(home, plan["id"], confirm, grant)
    run = plan["run"]
    assert control.existing(home, run)[1]["phase"] == "AMBIGUOUS"
    key = register(peer, run)
    peer.mode = None
    result = send(peer, review(peer, run, key))
    assert result["execution"] == "RUNNING" and result["attempt"] == plan["attempt"]
    assert peer.commands.count("submit") == 1
    assert control.existing(home, run)[0]["deployment"] == plan["deployment"]


def test_lost_private_registry_stops_credential_selection_but_not_history(peer):
    run = begin(peer)
    home = peer.home
    register(peer, run)
    root = route_registry.folder(home)
    root.rename(root.with_name("unavailable"))
    with pytest.raises((Problem, FileNotFoundError)):
        workspace.protected_files(home)
    detail = Service(home).handle("detail", dict(run=run))
    assert detail["routes"] is None and detail["run"] == run


def test_explicit_pin_file_and_distinct_endpoint_required(peer):
    run = begin(peer)
    peer_args = fields(peer, run)
    source = peer_args["config"]
    initial = source.read_text(encoding="utf8")
    source.write_text(initial.split("UserKnownHostsFile")[0], encoding="utf8")
    with pytest.raises(Problem, match="ROUTE_TRUST"):
        route_registry.register(**peer_args, confirm=None)
    source.write_text(
        initial.replace("alternative-1.invalid", peer.host.address).replace("Port 2222", "Port 22"),
        encoding="utf8",
    )
    with pytest.raises(Problem, match="DUPLICATE_ROUTE"):
        route_registry.register(**peer_args, confirm=None)
