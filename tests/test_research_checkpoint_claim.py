"""Local producer claims are separate from verified transport evidence."""

from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_download import Output
from test_research_reading import advance

from labmoor import transport
from labmoor.private import Problem, encode
from labmoor.research import checkpoint_claim, control, measurement, telemetry, verification
from labmoor.snapshot import policy


def test_head_report_and_summary_are_typed():
    report = dict(
        validation="synthetic-head-v1",
        checkpoint_bytes=33,
        checkpoint_sha256="a" * 64,
        loss_before=1.5,
        loss_after=1.45,
        updated_tensors=4,
        reload_max_error=0,
        extra="ignored",
    )
    raw = encode(report)
    assert checkpoint_claim.declared(raw, "head.pt", 33) == "a" * 64
    assert checkpoint_claim.declared(raw, "HEAD.pt", 33) is None
    assert checkpoint_claim.declared(raw + b" " * measurement.LIMIT, "head.pt", 33) is None
    assert telemetry.metric(raw)["values"] == {
        k: v for k, v in report.items() if type(v) in (int, float)
    }
    assert not telemetry.values({"updated_tensors": True, "loss_before": float("inf")})
    report[checkpoint_claim.FIELD] = {"head.pt": dict(bytes=33, sha256="b" * 64)}
    with pytest.raises(Problem, match="CHECKPOINT_MISMATCH"):
        checkpoint_claim.declared(encode(report), "head.pt", 33)


@pytest.mark.parametrize(
    "bad",
    [
        "not an entry",
        None,
        dict(bytes=True, sha256="0" * 64),
        dict(bytes=1, sha256=7),
        dict(bytes=1, sha256="0" * 63),
        dict(bytes=1, sha256="0" * 64, path="../another"),
    ],
)
def test_malformed_published_declaration_is_not_a_digest(bad):
    raw = encode({checkpoint_claim.FIELD: {"epoch.pt": bad}})
    assert checkpoint_claim.declared(raw, "other.pt", 1) is None
    with pytest.raises(Problem, match="CHECKPOINT_DECLARATION"):
        checkpoint_claim.declared(raw, "epoch.pt", 1)


def fixture(peer, *, checksum=None, size=8192):
    payload = bytes(range(256)) * 32
    value = dict(bytes=size, sha256=checksum or policy.hash_bytes(payload))
    peer.payloads["metrics.json"] = encode({checkpoint_claim.FIELD: {"epoch.pt": value}})
    return Output(peer, size=len(payload))


def metrics(x):
    control.recover(x.home, x.run, "read", x.peer.recovery(x.run), names=["metrics.json"])


def test_independent_copy_matches_the_exact_artifact(peer):
    x = fixture(peer)
    metrics(x)
    with patch.object(transport, "_run", side_effect=x.read):
        assert advance(x.app, x.open())["outcome"] == "VERIFIED"
        checked = x.app.handle("download-check", x.args)
        assert checked["metrics_matched"] and checked["verified"]
        assert verification.verify(x.home)["ok"] and len(x.calls) == 1


def test_wrong_size_prevents_any_transfer(peer):
    x = fixture(peer, size=8188)
    metrics(x)
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="CHECKPOINT_MISMATCH"):
            x.open()
    assert not x.target.exists()


def test_valid_range_but_wrong_file_never_publishes(peer):
    x = fixture(peer)
    metrics(x)
    x.mode = "same-size"
    with patch.object(transport, "_run", side_effect=x.read):
        with pytest.raises(Problem, match="CHECKPOINT_MISMATCH"):
            advance(x.app, x.open())
        assert not x.target.exists() and x.row()["can_finalize"]
        assert x.row()["download"]["error"] == "CHECKPOINT_MISMATCH"
        with pytest.raises(Problem, match="CHECKPOINT_MISMATCH"):
            x.app.handle("download-finalize", x.args)
        assert len(x.calls) == 1 and not x.target.exists()
        assert not list(x.target.parent.glob("*.partial"))


def test_late_artifact_revokes_no_history_but_surfaces_discrepancy(peer):
    x = fixture(peer, checksum="f" * 64)
    with patch.object(transport, "_run", side_effect=x.read):
        assert advance(x.app, x.open())["outcome"] == "VERIFIED"
        assert not x.app.handle("download-check", x.args)["metrics_matched"]
    metrics(x)
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="CHECKPOINT_MISMATCH"):
            x.app.handle("download-check", x.args)
        report = verification.verify(x.home, x.run)
        assert not report["ok"] and "CHECKPOINT_MISMATCH" in report["issues"]
    assert x.target.read_bytes() == x.payload and x.row()["verified"]
