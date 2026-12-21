"""Exclusive, explicit installation after an independent site review. Synthetic peers only."""

from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_reading import begin, finish
from test_research_readmission import diagnose, future, prepare, profile, survey
from test_research_readmission import old as old

from labmoor import transport
from labmoor.private import Problem, digest, encode
from labmoor.research import commands, control, deployment, offline, readmission, records, views
from labmoor.research import protocol as wire


def early_metadata(old):
    """Reproduce early 3.1's exact field set in this test-only database."""
    key = profile(old)["install"]
    with records.transaction(old.home) as db:
        item = deployment.load(db, key)
        item.pop("capacity_group")
        item.pop("state")
        db.execute(
            "UPDATE research_deployments SET body=?, digest=? WHERE id=?",
            (encode(item), digest(item), key),
        )
    return dict(item, state="VERIFIED")


def test_early_install_independent_review_and_explicit_cli_install(old, capsys):
    home = old.home
    run = begin(old)
    finish(old, run)
    historic = control.existing(home, run)
    original = early_metadata(old)
    survey(old)
    host = old.host.id
    with patch.object(transport, "_run", side_effect=AssertionError):
        public = call(capsys, home, "readmission", "--host", host)
        assert public["network"] is False
        summary = public["readmission"]
        assert summary["eligible"] and summary == diagnose(old)
        node = views.index(home)["nodes"][0]
        assert node["runner"]["state"] == "DRIFT" and node["readmission"] == summary
        assert "capacity_group" not in prepare(old, summary).previous
        for invalid in ("", summary["digest"][:12], "0" * 64):
            with pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"):
                commands.install(home, host, False, site_review=invalid)
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            commands.install(home, host, False, site_review=summary["digest"], upgrade_runner=True)
        args = ["install", "--host", host, "--site-review", summary["digest"]]
        assert call(capsys, home, *args, status=3)["error"]["code"] == "OPERATOR_REQUIRED"
    review = prepare(old, summary)
    new = future(old, review)
    with (
        patch.object(readmission, "token_hex", return_value=new.plan["target"]["folder"][4:]),
        patch.object(transport, "_run", side_effect=new.receive),
        patch("labmoor.operation.confirm") as confirm,
    ):
        result = call(capsys, home, *args)["deployment"]
    assert result["readmitted"] and result["version"] == wire.VERSION
    assert not result["inputs_registered"]
    confirm.assert_called_once()
    message, words = confirm.call_args.args
    assert summary["digest"] in message and words.startswith("readmit ")
    assert old.host.address not in message and original["target"]["root"] not in message
    assert new.commands == ["install", "hello"]
    assert profile(old)["install"] == new.plan["target"]["folder"]
    assert control.existing(home, run) == historic
    assert views.detail(home, run)["recovery_error"] == "DEPLOYMENT_DRIFT"
    with offline.view(home) as db:
        assert deployment.load(db, original["target"]["folder"]) == original
        assert db.execute(
            "SELECT g.revoked FROM audit a JOIN research_grants g ON a.subject=g.id "
            "WHERE a.operation='research-readmission'"
        ).fetchone()[0]


def test_review_replaced_while_operator_reads_prompt_prevents_grant(old):
    current = survey(old)
    summary = diagnose(old)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch("labmoor.operation.confirm", side_effect=lambda *_: survey(old, current)),
        pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"),
    ):
        commands.install(old.home, old.host.id, False, site_review=summary["digest"])
    assert profile(old)["install"] == old.plan["target"]["folder"]


def test_early_metadata_requires_bound_endpoint_and_matching_attempt_group(old):
    run = begin(old)
    finish(old, run)
    early_metadata(old)
    survey(old)
    with patch.object(readmission, "_group", return_value=digest("different")):
        assert diagnose(old)["error"] == "DEPLOYMENT_CHANGED"
    # Later versions are never silently interpreted as pre-capacity deployments.
    with pytest.raises(Problem, match="READMISSION_EVIDENCE"):
        readmission._group(old.home, dict(version=wire.SHARING))
