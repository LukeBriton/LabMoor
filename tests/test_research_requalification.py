"""Independent, authenticated system inspections do not refresh scheduler hardware."""

from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_provenance import completed

from labmoor import state, transport
from labmoor.execution import codec, ledger
from labmoor.private import digest, encode, write
from labmoor.research import access, deployment, records, requalification, views, workspace
from labmoor.snapshot import policy


def issue(peer, **overrides):
    home, host = peer.home, peer.host
    profile = workspace.stored(home, "hosts", host.id)
    with records.transaction(home) as db:
        install = deployment.load(db, profile["install"])
        key = codec.identifier()
        now = state.now()
        check = dict(
            host=host.id,
            home=str(home),
            operator=ledger.actor(),
            channel="external",
            attempts=1,
            timeout=20,
            scope=requalification.SCOPE,
            stdin=policy.hash_bytes(encode(requalification.SCOPE)),
            binding=install["binding"],
            original=digest(install),
            argv=digest(transport.invocation(host)),
            preview=dict(profile=host.profile),
            cache=digest("old"),
        )
        check.update(overrides)
        request = dict(
            id=key,
            review=check,
            created=now.isoformat(),
            approved=now.isoformat(),
            expires=(now + timedelta(seconds=90)).isoformat(),
        )
        folder = policy.folder(home, "direct-reviews")
        policy.publish(folder / (key + ".json"), encode(request))
        ledger.audit(db, key, "direct-operator-request", digest(request))
        result = dict(
            id=key,
            review=digest(request),
            inspection="SYSTEM_OK",
            closed=state.now().isoformat(),
            permit=False,
        )
        path = folder / (key + ".result.json")
        policy.publish(path, encode(result))
        ledger.audit(db, key, "direct-operator-result", digest(result))
    return path


def test_inspection_across_second_boundary(peer):
    # A second elapses between the request document and its audit entry.
    first = state.now()
    second = first + timedelta(seconds=1)
    current = first

    def tick():
        nonlocal current
        current = second
        return current.isoformat()

    with patch.object(state, "now", lambda: current), patch.object(ledger, "now", tick):
        issue(peer)
        assert views.index(peer.home)["nodes"][0]["inspection"]["outcome"] == "SYSTEM_OK"


def test_later_ssh_success_does_not_promote_missing_observations(peer):
    original = completed(peer)
    failed = (state.now() - timedelta(minutes=4)).isoformat()
    access.keep(peer.home, peer.host, "system", peer.binding, {}, "SSH_TIMEOUT", at=failed)
    issue(peer)
    with patch.object(transport, "_run", side_effect=AssertionError):
        result = views.index(peer.home)
        node = result["nodes"][0]
        assert node["inspection"]["outcome"] == "SYSTEM_OK"
        assert node["transport_after_failure"] and node["state"] == "UNREACHABLE"
        assert not node["cards"] and node["cpu"] is None and not result["fleet"]["observed"]
        assert node["last_receipt"]["run"] == original["run"]
        assert result["runs"][0]["execution"] == "SUCCEEDED"
        assert all(
            x not in encode(node)
            for x in (str(peer.home).encode(), peer.host.address.encode(), b"/fixture")
        )
    now = node["connection"]["last_ok"]
    assert not requalification.newer_success(dict(node, failed_at=now), node["connection"])
    assert not requalification.newer_success(node, dict(node["connection"], state="FAILED"))


@pytest.mark.parametrize(
    "change",
    [
        dict(home="other"),
        dict(attempts=2),
        dict(binding=digest("new")),
        dict(original=digest("new")),
        dict(channel="other"),
        dict(scope=dict(system=True, gpu=True, envs=[])),
        dict(operator="other"),
        dict(argv=digest("changed")),
    ],
)
def test_receipt_scope_must_match_original(peer, change):
    issue(peer, **change)
    assert views.index(peer.home)["nodes"][0]["inspection"] is None


def test_tamper_pending_and_active_permit_hide_earlier_receipt(peer):
    issue(peer)
    latest = issue(peer)
    latest.write_bytes(b"{}")
    assert views.index(peer.home)["nodes"][0]["inspection"] is None
    issue(peer)
    assert views.index(peer.home)["nodes"][0]["inspection"]
    write(state.record_path(peer.home, peer.host, "permit"), {"test": True})
    assert views.index(peer.home)["nodes"][0]["inspection"] is None
    with records.transaction(peer.home) as db:
        ledger.audit(db, "../invalid", "direct-operator-request", digest("no"))
        assert requalification.recent(db, peer.home) == {}


def test_changed_boot_and_mount_preserve_original_run(peer):
    before = completed(peer)
    report = deepcopy(peer.report)
    report["node"]["boot"] = codec.identifier()
    report["storage"]["result"]["path"]["chain"][0]["identity"][1] += 1
    access.keep(
        peer.home,
        peer.host,
        "survey",
        peer.binding,
        dict(scope=digest(peer.profile), report=report),
    )
    result = views.index(peer.home)
    node = result["nodes"][0]
    assert node["identity_changes"] == ["BOOT_CHANGED", "STORAGE_CHANGED"]
    assert node["runner"]["state"] == "DRIFT"
    assert (
        result["runs"][0]["run"] == before["run"] and result["runs"][0]["execution"] == "SUCCEEDED"
    )
    assert report["node"]["boot"].encode() not in encode(result)
    report["node"] = dict(peer.node, system=[3, 13, 1])
    report["storage"] = dict(ok=False, error="EACCES")
    access.keep(
        peer.home,
        peer.host,
        "survey",
        peer.binding,
        dict(scope=digest(peer.profile), report=report),
    )
    assert views.index(peer.home)["nodes"][0]["identity_changes"] == [
        "NODE_CHANGED",
        "STORAGE_UNVERIFIED",
    ]
