"""Capacity is never inferred from an execution, an SSH exit or a failed refresh."""

from datetime import timedelta
from unittest.mock import patch

from test_research_control import peer as peer
from test_research_gpu_choices import GPU1, gpu, hardware
from test_research_reading import begin

from labmoor import state, transport
from labmoor.private import digest, encode, write
from labmoor.research import access, monitor, records, views
from labmoor.research.exposure import Catalog


def test_refresh_failure_keeps_same_binding_success_separate_and_audited(peer):
    hardware(peer, [gpu()])
    index = views.index(peer.home)
    node = index["nodes"][0]
    assert index["fleet"]["observed"] == 1 and node["last_success_at"] == node["observed_at"]
    assert node["cards"][0]["available_mib"] == 7168 and node["cards"][0]["reserved_mib"] == 0
    with patch.object(state, "now", return_value=state.now() + timedelta(seconds=140)):
        old = views.index(peer.home)["nodes"][0]
        assert old["state"] == "STALE" and old["cards"][0]["available_mib"] is None
    access.keep(peer.home, peer.host, "system", digest("moved"), dict(cpu=123456))
    access.keep(peer.home, peer.host, "system", peer.binding, {}, "SSH_TIMEOUT")
    failed = views.index(peer.home)["nodes"][0]
    historical = failed["previous"]
    assert failed["state"] == "UNREACHABLE" and failed["failed_at"] and not failed["cards"]
    assert not failed["cpu"] and failed["observed_at"] is None
    assert historical["at"] == node["observed_at"] and historical["cpu"] == node["cpu"]
    assert historical["devices"][0]["free_mib"] == 7168 and b"123456" not in encode(historical)
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM audit WHERE operation='research-system'")
    assert views.index(peer.home)["nodes"][0]["previous"] is None


def test_unverified_uses_only_admitted_history_and_audited_registration(peer):
    run = begin(peer)
    write(state.record_path(peer.home, peer.host, "unverified"), {"version": 1})
    with (
        patch.object(monitor, "history", side_effect=AssertionError),
        patch.object(access, "latest", side_effect=AssertionError),
        patch.object(transport, "_run", side_effect=AssertionError),
    ):
        data = views.index(peer.home)
        node = data["nodes"][0]
        assert data["fleet"]["registered"] == data["fleet"]["isolated"] == 1
        assert node["past_run"]["run"] == run
        assert not any(node[k] for k in ("cards", "previous", "observed_at", "last_success_at"))
        assert "free_mib" not in node["past_run"]


def test_unknown_reservations_or_vram_never_show_as_zero(peer):
    cat = Catalog(peer.home)
    facts = dict(gpus=[gpu(), gpu(free_mib=None)])
    card = monitor.screen(cat, facts, [dict(devices=[GPU1])], True)[0]
    assert card["reserved"] and card["reserved_mib"] == 8192
    assert card["available_mib"] is None and "GPU_RESERVED" in card["issues"]
    unknown = monitor.screen(cat, facts, None, True)
    assert all(c["reserved_mib"] is None and c["available_mib"] is None for c in unknown)
    assert unknown[1]["free_mib"] is None and "VRAM_UNKNOWN" in unknown[1]["issues"]
