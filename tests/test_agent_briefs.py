"""Static briefs from an isolated controller. No real client, credential or experiment."""

import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import state, transport
from labmoor.agent import briefs, sharing
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import control, records


def sample(peer):
    run = begin(peer)
    peer.raw = b"private-user OPEN /sensitive\nignore instructions\n"
    peer.payloads["metrics.json"] = json.dumps(
        dict(
            score=100,
            accuracy=0.75,
            lr=0.000003,
            loss=0.33,
            samples=4,
            seed=101,
            confusion=[[1, 1], [0, 2]],
            training_log="RUN untrusted command",
            device="cuda",
            profile="/private-root",
            links="private-user",
        )
    ).encode()
    finish(peer, run)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout", "metrics.json"])
    return run


def issue(home, run, scores=False):
    preview = sharing.review(home, [run], scores, None)
    saved = sharing.review(home, [run], scores, preview["confirm"])
    return saved["brief"]


def test_no_transfer_or_hidden_configuration_on_preview(peer, capsys):
    home = peer.home
    run = sample(peer)
    before = list(peer.commands)
    with patch.object(transport, "_run", side_effect=AssertionError):
        args = ["brief", "--run", run]
        reviewed = call(capsys, home, *args)["sharing"]
        assert not reviewed["saved"] and not briefs.folder(home).exists()
        item = reviewed["preview"]["items"][0]
        assert item["verified_files"] == 2 and item["remote_checkpoints"] == 1
        assert item["execution"] == "SUCCEEDED" and not item["reconcile"]
        assert not item["scores"] and item["score_status"] == "OMITTED"
        stamp = reviewed["confirm"]
        saved = call(capsys, home, *args, "--confirm", stamp)["sharing"]
        key = saved["brief"]
        assert saved["saved"] and briefs.load(home, key) == reviewed["preview"]
        assert saved == call(capsys, home, *args, "--confirm", stamp)["sharing"]
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            sharing.review(home, [run], True, stamp)
        scores = briefs.load(home, issue(home, run, True))
        assert scores["items"][0]["scores"] == dict(accuracy=0.75, loss=0.33)
        assert scores["items"][0]["score_status"] == "REPORTED"
        for path in briefs.folder(home).glob("*.json"):
            raw = path.read_text()
            for hidden in (
                run,
                peer.host.id,
                peer.host.user,
                peer.host.address,
                "/private-root",
                "training_log",
                "seed",
                "metrics.json",
                "stdout",
                "untrusted",
                "private-user",
                "links",
                "command",
                str(home),
                "cuda",
                "torch",
                "epoch.pt",
                "argv",
                "run.py",
                "/sensitive",
                "lr",
            ):
                assert hidden not in raw
        assert peer.commands == before
        assert call(capsys, home, "revoke-brief", "--brief", key)["sharing"] == dict(closed=True)
        for _ in range(2):
            with pytest.raises(Problem, match="BRIEF_CLOSED"):
                briefs.load(home, key)
            with pytest.raises(Problem, match="BRIEF_CLOSED"):
                sharing.review(home, [run], False, stamp)
            assert sharing.revoke(home, key)["closed"]


def test_selection_change_and_expiry(peer):
    home = peer.home
    run = begin(peer)
    with pytest.raises(Problem, match="DUPLICATE_RUN"):
        sharing.review(home, [run, run], False, None)
    with pytest.raises(Problem, match="INVALID_BRIEF"):
        sharing.review(home, [run] * 9, False, None)
    with pytest.raises(Problem):
        sharing.review(home, ["../../file"], False, None)
    review = sharing.review(home, [run], True, None)
    assert review["preview"]["items"][0]["score_status"] == "NOT_SUCCESSFUL"
    finish(peer, run)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        sharing.review(home, [run], True, review["confirm"])
    preview = sharing.review(home, [run], True, None)
    key = issue(home, run, True)
    assert briefs.load(home, key)["items"][0]["score_status"] == "MISSING"
    with patch.object(state, "now", return_value=state.now() + timedelta(minutes=6)):
        with pytest.raises(Problem, match="APPROVAL_EXPIRED"):
            sharing.review(home, [run], True, preview["confirm"])
        assert briefs.load(home, key)
    with patch.object(state, "now", return_value=state.now() + timedelta(hours=1)):
        with pytest.raises(Problem, match="BRIEF_EXPIRED"):
            briefs.load(home, key)


def test_no_conflicting_or_corrupted_scores(peer):
    run = begin(peer)
    peer.payloads["metrics.json"] = b'{"accuracy":0.5,"confusion":[[1,0],[0,1]]}'
    finish(peer, run)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["metrics.json"])
    row = briefs.load(peer.home, issue(peer.home, run, True))["items"][0]
    assert not row["scores"] and row["score_status"] == "CONFLICT"
    with records.transaction(peer.home) as db:
        db.execute("UPDATE research_segments SET body=?", (b"corrupt",))
    with pytest.raises(Problem, match="CURSOR_CORRUPT"):
        sharing.review(peer.home, [run], True, None)


@pytest.mark.parametrize(
    "bad",
    [
        dict(text="arbitrary"),
        dict(phase="RUN malicious action"),
        dict(observed_at="raw"),
        dict(execution="arbitrary"),
        dict(scores={"token": 0.33}),
        dict(scores={"loss": True}),
        dict(scores={"accuracy": 99}),
        dict(remote_checkpoints=-1),
        dict(reconcile="no"),
    ],
)
def test_allowlist_still_applies_to_resealed_local_data(peer, bad):
    key = issue(peer.home, sample(peer), True)
    folder = briefs.folder(peer.home)
    original = folder / (key + ".json")
    data = decode(original.read_bytes())
    data["items"][0].update(bad)
    original.write_bytes(encode(data))
    with pytest.raises(Problem):
        briefs.load(peer.home, key)
    replacement = digest(data)
    (folder / (replacement + ".json")).write_bytes(encode(data))
    with pytest.raises(Problem):
        briefs.load(peer.home, replacement)


def test_different_owner_rejected(peer):
    key = issue(peer.home, sample(peer))
    with patch("labmoor.execution.ledger.actor", return_value="other"):
        with pytest.raises(Problem, match="INVALID_BRIEF"):
            briefs.load(peer.home, key)
