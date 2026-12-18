"""Projections expose operation evidence, never a dump of the controller or transport."""

import json
from datetime import timedelta

import pytest
from test_research_control import capacity
from test_research_control import peer as peer

from labmoor import state
from labmoor.private import Problem, encode, write
from labmoor.research import access, control, exposure, records, telemetry, views, workspace


def test_public_catalog_and_detail(peer):
    cat = exposure.Catalog(peer.home)
    idx = views.index(peer.home)
    key = idx["nodes"][0]["key"]
    assert idx["nodes"][0]["runner"]["state"] == "VERIFIED"
    assert idx["projects"][0]["files"] == ["run.py"]
    assert cat.host(key) == peer.host.id
    plan, approval, grant = peer.prepare()
    proposal = views.preview(cat, plan)
    assert proposal["confirm"] == approval and proposal["settings"]["hosts"] == [key]
    with records.transaction(peer.home) as db:
        assert cat.private_settings(proposal["settings"], db) == plan["settings"]
        with pytest.raises(Problem, match="UNKNOWN_HOST"):
            cat.private_settings(dict(proposal["settings"], hosts=[peer.host.id]), db)
        with pytest.raises(Problem, match="PRIVATE_INPUT"):
            cat.private_settings(dict(proposal["settings"], argv=["--base=/private"]), db)
    assert views.index(peer.home)["counts"]["ready"] == 1
    control.apply(peer.home, plan["id"], approval, grant)
    peer.raw = b'{"step":4,"loss":1.2,"password":"omitted"}\nfixture\nloss 2.3\n'
    run = plan["run"]
    control.recover(peer.home, run, "read", peer.recovery(run))
    detail = views.detail(peer.home, run)
    idx = views.index(peer.home)
    assert idx["counts"]["running"] == 1 and idx["counts"]["ready"] == 0
    assert detail["can_cancel"] and detail["can_recover"]
    assert detail["runtime"]["python"] == "3.11.1" and len(detail["events"]) == 5
    assert detail["logs"]["stdout"]["samples"] == [{"step": 4, "loss": 1.2}]
    assert detail["logs"]["stderr"]["hidden"] == 1
    assert detail["logs"]["stdout"]["text"].endswith("loss 2.3")
    assert detail["metrics"] is None and not detail["files"][-1]["can_read"]
    for value in [
        str(peer.home),
        peer.host.user,
        peer.host.address,
        peer.host.name,
        peer.host.id,
        peer.host.identity_file,
        peer.host.known_hosts,
        "omitted",
        "password",
        '"pid":',
        '"uid":',
        "/fixture",
        plan["deployment"],
        peer.node["boot"],
    ]:
        assert value not in json.dumps([proposal, idx, detail], ensure_ascii=False)


def test_stale_unknown_error_and_no_auto_fallback(peer):
    home = peer.home
    now = state.now()
    access.keep(
        home,
        peer.host,
        "system",
        peer.binding,
        capacity(),
        at=(now - timedelta(seconds=126)).isoformat(),
    )
    plan = control.prepare(home, peer.input)
    assert not plan["ready"]
    idx = views.index(home)
    assert idx["nodes"][0]["state"] == "STALE" and idx["counts"]["waiting"] == 1
    access.keep(home, peer.host, "system", peer.binding, {}, "SSH_TIMEOUT")
    node = views.index(home)["nodes"][0]
    assert node["state"] == "UNREACHABLE" and node["error"] == "SSH_TIMEOUT" and not node["cards"]
    write(state.record_path(home, peer.host, "unverified"), {"version": 1})
    node = views.index(home)["nodes"][0]
    assert node["state"] == "UNKNOWN" and node["error"] == "IDENTITY_UNVERIFIED"


def test_device_selection_requires_observed_key(peer):
    cat = exposure.Catalog(peer.home)
    uuid = "GPU-11111111-2222-3333-4444-555555555555"
    card = dict(
        uuid=uuid, model="Test GPU", total_mib=8192, free_mib=7676, utilization=1, driver="550.1"
    )
    access.keep(peer.home, peer.host, "system", peer.binding, dict(capacity(), gpus=[card]))
    current = views.index(peer.home)["nodes"][0]["cards"][0]
    assert current["suffix"] == uuid[-8:] and uuid.encode() not in encode(current)
    data = dict(cat.settings(peer.input), gpu_uuid=current["key"])
    with records.transaction(peer.home) as db:
        assert cat.private_settings(data, db)["gpu_uuid"] == uuid.lower()
        with pytest.raises(Problem, match="UNKNOWN_DEVICE"):
            cat.private_settings(dict(data, gpu_uuid=uuid), db)
    assert cat.settings(dict(peer.input, argv=[peer.host.address])) is None
    assert cat.settings(dict(peer.input, argv=["--base", r"C:\private"])) is None
    workspace.register(peer.home, "fixture", peer.home.parent / "项目", ["run.py"])
    assert len(views.index(peer.home)["projects"]) == 1


def test_log_privacy_partial_frames_and_metric_limits():
    raw = b"\n".join(
        [
            b"UserWarning: /private/identity",
            b"token=test",
            b"<script>alert(1)</script>",
            b"-----BEGIN CERTIFICATE-----",
            b"127.0.0.1",
            b"\x1b[2Khello",
            b"pid 432",
            b"loss 0.152",
            b"hello world",
            b"49/50 epoch",
            b'{"step": 4,"device":"cuda","loss":0.01,"extra":"/path","stage":"unknown"}',
            b'{"step":6,"loss":0.43}',
        ]
    )
    item = telemetry.tail(raw, False, {"world"})
    assert item["hidden"] == 8 and item["pending"]
    assert item["text"] == 'loss 0.152\n49/50 epoch\n{"device":"cuda","loss":0.01,"step":4}'
    assert item["samples"] == [dict(step=4, device="cuda", loss=0.01)]
    assert len(telemetry.tail(raw, True, set())["samples"]) == 2
    assert telemetry.tail(b"x" * 70000 + b"hello\nloss 0.25\n", False, set())["text"] == "loss 0.25"
    assert telemetry.metric(b'{"loss":1e999,"step":true,"extra":"hidden"}') is None
    assert telemetry.metric(b'{"accuracy": 1.0, "accuracy":0.0}') is None
    assert telemetry.metric(b'{"loss":' + b"1" * 4096 + b"}") is None
    data = telemetry.metric(encode(dict(seed=7, history=[dict(step=i) for i in range(1030)])))
    assert data["limited"] and data["history"][0] == dict(step=6)
